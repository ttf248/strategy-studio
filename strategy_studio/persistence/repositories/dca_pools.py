"""任务队列：领取、续租和结果写入均受 owner 栅栏保护。"""
from time import time
from uuid import uuid4
from sqlalchemy import delete, select, update, or_, func
from sqlalchemy.orm import defer
from strategy_studio.persistence.dca_pool_models import DcaPoolJob as Job, DcaPoolItem as Item
from strategy_studio.persistence.session import managed_session
from strategy_studio.domains.dca.errors import JobActiveError

TERMINAL = {"succeeded", "partial", "cancelled"}


def create_job(pool, mode, parameters):
    members = {m["symbol"].strip().upper(): m for m in pool["members"]}
    if not members:
        raise ValueError("股票池没有成员。")
    job_id = str(uuid4())
    with managed_session() as s:
        s.add(Job(id=job_id, mode=mode, pool_key=pool["pool_key"], pool_name=pool.get("name") or pool["pool_key"],
                  parameters=parameters, status="queued", created_at=time(), updated_at=time(), lease_until=0))
        s.flush()
        s.add_all([Item(job_id=job_id, symbol=symbol, name=m.get("name") or symbol,
                        status="pending", progress=0) for symbol, m in members.items()])
    return job_id


def require_job(s, job_id):
    job = s.get(Job, job_id)
    if job is None:
        raise LookupError("定投任务不存在。")
    return job


def job_payload(s, job):
    counts = dict(s.execute(select(Item.status, func.count()).where(Item.job_id == job.id).group_by(Item.status)).all())
    total = sum(counts.values())
    complete = sum(counts.get(key, 0) for key in ("succeeded", "failed", "insufficient", "cancelled"))
    progress = s.scalar(select(func.sum(Item.progress)).where(Item.job_id == job.id)) or 0
    return {"id": job.id, "mode": job.mode, "pool_key": job.pool_key, "pool_name": job.pool_name,
            "parameters": job.parameters, "status": job.status, "created_at": job.created_at,
            "updated_at": job.updated_at, "total": total, "completed": complete, "counts": counts,
            "progress_pct": progress / total if total else 0}


def get_job(job_id):
    with managed_session() as s:
        return job_payload(s, require_job(s, job_id))


def list_jobs(mode, limit=100):
    with managed_session() as s:
        jobs = s.scalars(select(Job).where(Job.mode == mode).order_by(Job.created_at.desc()).limit(limit)).all()
        return [job_payload(s, job) for job in jobs]


def delete_job(job_id):
    with managed_session() as s:
        # 带终态条件的写锁串行化删除与重试，也适用于不支持 FOR UPDATE 的 SQLite。
        locked = s.execute(update(Job).where(Job.id == job_id, Job.status.in_(TERMINAL)).values(updated_at=Job.updated_at))
        if not locked.rowcount:
            require_job(s, job_id)
            raise JobActiveError("任务尚未结束，请先取消并等待结束后再删除。")
        # 显式清理逐股结果和输入快照，不依赖数据库是否开启外键级联。
        deleted_items = s.execute(delete(Item).where(Item.job_id == job_id)).rowcount
        s.execute(delete(Job).where(Job.id == job_id))
        return {"id": job_id, "deleted": True, "deleted_items": deleted_items}


def claim(owner, lease_seconds=30):
    now = time()
    eligible = or_(Job.status == "queued", (Job.status.in_(["running", "cancelling"])) & (Job.lease_until < now))
    with managed_session() as s:
        candidate = s.scalar(select(Job.id).where(eligible).order_by(Job.created_at).limit(1))
        if not candidate:
            return None
        changed = s.execute(update(Job).where(Job.id == candidate, eligible).values(owner=owner, lease_until=now + lease_seconds, updated_at=now))
        if not changed.rowcount:
            return None
        job = s.get(Job, candidate)
        if job.status == "cancelling":
            job.status = "cancelled"
            job.owner = None
            job.lease_until = 0
            s.execute(update(Item).where(Item.job_id == candidate, Item.status.in_(["running", "pending"])).values(status="cancelled", progress=100))
            return None
        job.status = "running"
        s.execute(update(Item).where(Item.job_id == candidate, Item.status == "running").values(status="pending", progress=0))
        return candidate


def heartbeat(job_id, owner):
    with managed_session() as s:
        return bool(s.execute(update(Job).where(Job.id == job_id, Job.owner == owner, Job.status == "running",
            Job.lease_until > time()).values(lease_until=time() + 30, updated_at=time())).rowcount)


def next_item(job_id, owner):
    with managed_session() as s:
        job = s.scalar(select(Job).where(Job.id == job_id).with_for_update())
        if job is None or job.owner != owner or job.status != "running" or job.lease_until <= time():
            return None
        item = s.scalar(select(Item).where(Item.job_id == job_id, Item.status == "pending").order_by(Item.id).limit(1))
        if item is None:
            failed = s.scalar(select(func.count()).select_from(Item).where(Item.job_id == job_id, Item.status.in_(["failed", "cancelled"])))
            job.status = "partial" if failed else "succeeded"
            job.owner = None
            job.lease_until = 0
            job.updated_at = time()
            return None
        item.status = "running"
        return {"id": item.id, "symbol": item.symbol, "mode": job.mode, "parameters": job.parameters}


def save_item(job_id, owner, item_id, **values):
    with managed_session() as s:
        job = s.scalar(select(Job).where(Job.id == job_id).with_for_update())
        if job is None or job.owner != owner or job.status != "running" or job.lease_until <= time():
            return False
        s.execute(update(Item).where(Item.id == item_id, Item.job_id == job_id).values(**values))
        job.updated_at = time()
        return True


def stop_job(job_id, owner):
    with managed_session() as s:
        job = s.scalar(select(Job).where(Job.id == job_id).with_for_update())
        if job is not None and job.owner == owner:
            cancelled = job.status == "cancelling"
            job.status = "cancelled" if cancelled else "queued"
            job.owner = None
            job.lease_until = 0
            s.execute(update(Item).where(Item.job_id == job_id, Item.status.in_(["running", "pending"])).values(
                status="cancelled" if cancelled else "pending", progress=100 if cancelled else 0))


def cancel_job(job_id):
    with managed_session() as s:
        job = s.scalar(select(Job).where(Job.id == job_id).with_for_update())
        if job is None:
            raise LookupError("定投任务不存在。")
        if job.status == "queued":
            job.status = "cancelled"
            s.execute(update(Item).where(Item.job_id == job_id, Item.status == "pending").values(status="cancelled", progress=100))
        elif job.status == "running":
            job.status = "cancelling"


def retry_job(job_id):
    with managed_session() as s:
        job = s.scalar(select(Job).where(Job.id == job_id).with_for_update())
        if job is None:
            raise LookupError("定投任务不存在。")
        if job.status not in TERMINAL:
            raise ValueError("任务结束后才能重试。")
        changed = s.execute(update(Item).where(Item.job_id == job_id, Item.status == "failed").values(status="pending", progress=0, reason=None))
        if not changed.rowcount:
            raise ValueError("没有失败项可重试。")
        job.status = "queued"
        job.owner = None
        job.lease_until = 0


def read_items(job_id):
    with managed_session() as s:
        require_job(s, job_id)
        items = s.scalars(select(Item).options(defer(Item.snapshot)).where(Item.job_id == job_id)).all()
        return [{"symbol": i.symbol, "name": i.name, "status": i.status, "reason": i.reason,
                 "progress": i.progress, "result": i.result} for i in items]


def read_detail(job_id, symbol):
    with managed_session() as s:
        job = require_job(s, job_id)
        item = s.scalar(select(Item).where(Item.job_id == job_id, Item.symbol == symbol))
        if item is None:
            raise LookupError("股票不在此任务中。")
        return job.mode, job.parameters, item.result, item.snapshot
