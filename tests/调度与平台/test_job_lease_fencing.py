"""队列范围、执行令牌和写事务栅栏；可在显式隔离 PostgreSQL 上复用。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from sqlalchemy import JSON, DateTime, Integer, String, create_engine, event, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from strategy_studio.persistence.repositories import job_leases as leases
from strategy_studio.runtime import work_pool as pools
from strategy_studio.runtime.work_process import TaskEnvelope, TaskResult
from tests.runtime_config import REPO_ROOT, section


class _Base(DeclarativeBase):
    pass


class _JobColumns:
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String, default="queued")
    lease_owner: Mapped[str] = mapped_column(String(64), default="")
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class _Market(_JobColumns, _Base):
    __tablename__ = "test_runtime_lease_market"
    priority: Mapped[int] = mapped_column(Integer, default=0)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    requested_via: Mapped[str] = mapped_column(String, default="api")
    options_json: Mapped[dict] = mapped_column(JSON, default=dict)


class _Backtest(_JobColumns, _Base):
    __tablename__ = "test_runtime_lease_backtest"
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    request_payload_json: Mapped[dict] = mapped_column(JSON, default=dict)


class _Result(_Base):
    __tablename__ = "test_runtime_lease_result"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    value: Mapped[str] = mapped_column(String)


@pytest.fixture
def lease_db(tmp_path, monkeypatch):
    config = section("database_concurrency")
    if config.get("enabled") and config.get("config"):
        from strategy_studio.core.runtime_config import load_runtime_config
        runtime_config = load_runtime_config(REPO_ROOT / str(config["config"]))
        engine = create_engine(runtime_config.database.url)
        if engine.dialect.name != "postgresql" or not any(
            word in str(engine.url.database).lower() for word in ("test", "refactor")
        ):
            engine.dispose()
            raise ValueError("并发回归只允许名称包含 test/refactor 的隔离 PostgreSQL 数据库。")
    else:
        engine = create_engine("sqlite:///" + (tmp_path / "leases.sqlite").as_posix())
    _Base.metadata.create_all(engine)
    monkeypatch.setattr(leases, "DataIngestionJob", _Market)
    monkeypatch.setattr(leases, "BacktestJob", _Backtest)
    monkeypatch.setattr(pools, "DataIngestionJob", _Market)
    monkeypatch.setattr(pools, "BacktestJob", _Backtest)

    @contextmanager
    def session_scope():
        with Session(engine, autoflush=False) as session:
            try:
                yield session
                session.commit()
            except BaseException:
                session.rollback()
                raise
    monkeypatch.setattr(pools, "managed_session", session_scope)
    yield engine, session_scope
    _Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def pool():
    value = pools.WorkPool(max_processes=1)
    yield value
    value._close_queue_resource(value._result_queue)
    value._close_queue_resource(value._log_queue)


def _own_job(session_scope, *, token="current", expired=False, kind="market_data"):
    model = _Market if kind == "market_data" else _Backtest
    with session_scope() as session:
        session.add(model(id=1, status="running", lease_owner=token,
            lease_expires_at=datetime.now(UTC) + timedelta(seconds=-60 if expired else 300)))
    return leases.TaskLease(kind, 1, token)


@pytest.mark.parametrize("write_kind", ["orm", "bulk", "text"])
@pytest.mark.parametrize("invalid", ["token", "expired", "terminal", "deleted"])
@pytest.mark.parametrize("kind", ["market_data", "backtest"])
def test_lost_lease_rejects_every_write_without_persisting(lease_db, write_kind, invalid, kind):
    _, sessions = lease_db
    model = _Market if kind == "market_data" else _Backtest
    expected = _own_job(sessions, expired=invalid == "expired", kind=kind)
    with sessions() as session:
        if invalid == "token":
            session.get(model, 1).lease_owner = "replacement"
        elif invalid == "terminal":
            session.get(model, 1).status = "cancelled"
        elif invalid == "deleted":
            session.delete(session.get(model, 1))
    with leases.task_lease_scope(expected), pytest.raises(leases.LeaseLostError):
        with sessions() as session:
            if write_kind == "orm":
                session.add(_Result(id=1, value="stale"))
            elif write_kind == "bulk":
                session.execute(_Result.__table__.insert().values(id=1, value="stale"))
            else:
                session.execute(text("INSERT INTO test_runtime_lease_result (id, value) VALUES (1, 'stale')"))
    with sessions() as session:
        assert session.scalar(select(_Result.id)) is None


@pytest.mark.parametrize("boundary", ["commit", "rollback"])
def test_each_transaction_rechecks_lease_and_plain_reads_do_not_lock(lease_db, boundary):
    engine, sessions = lease_db
    expected = _own_job(sessions)
    statements = []
    def record(_conn, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)
    event.listen(engine, "before_cursor_execute", record)
    try:
        with leases.task_lease_scope(expected), Session(engine) as session:
            session.execute(select(_Result.id)).all()
            assert not any("test_runtime_lease_market" in sql for sql in statements)
            session.add(_Result(id=1, value="first"))
            session.flush()
            getattr(session, boundary)()
            with leases.task_lease_scope(None), sessions() as other:
                other.get(_Market, 1).lease_owner = "replacement"
            session.add(_Result(id=2, value="stale"))
            with pytest.raises(leases.LeaseLostError):
                session.commit()
            session.rollback()
        with sessions() as session:
            assert list(session.scalars(select(_Result.id))) == ([1] if boundary == "commit" else [])
    finally:
        event.remove(engine, "before_cursor_execute", record)


def test_scope_is_restored_and_thread_submission_carries_lease(lease_db):
    _, sessions = lease_db
    expected = _own_job(sessions)
    with leases.task_lease_scope(expected), ThreadPoolExecutor(max_workers=1) as executor:
        assert leases.submit_with_lease(executor, leases.current_task_lease).result() == expected
        assert executor.submit(leases.current_task_lease).result() is None
    assert leases.current_task_lease() is None
    with sessions() as session:
        session.get(_Market, 1).lease_owner = "replacement"
        session.add(_Result(id=1, value="ordinary request"))


@pytest.mark.parametrize("repository", ["indicators", "signal_read_models"])
def test_native_copy_entry_checks_lease_before_accessing_driver(lease_db, repository):
    from strategy_studio.persistence.repositories import indicators, signal_read_models
    _, sessions = lease_db
    expected = _own_job(sessions, expired=True)
    with leases.task_lease_scope(expected), sessions() as session:
        with pytest.raises(leases.LeaseLostError):
            if repository == "indicators":
                indicators._upsert_indicator_rows(session, rows=[{}], updated_column_names={"wma20"})
            else:
                signal_read_models._copy_daily_pnl_rows(session, [{}])


def test_shared_and_cli_scopes_claim_only_their_jobs_with_unique_tokens(lease_db, pool):
    _, sessions = lease_db
    with sessions() as session:
        session.add_all([
            _Market(id=1, requested_via="cli-task", options_json={"task_run_key": "run-a"}),
            _Market(id=2, requested_via="cli-direct", options_json={}),
            _Market(id=3, requested_via="api", options_json={}),
            _Market(id=4, requested_via="cli-task", options_json={"task_run_key": "run-b"}),
            _Backtest(id=1, request_payload_json={"task_run_key": "run-a"}),
            _Backtest(id=2, request_payload_json={}),
        ])
    shared = pool._claim_next_task_for_owner("market_data", "work-child-0")
    assert shared.task_id == 3
    assert pool._claim_next_task_for_owner("market_data", "work-child-0") is None
    assert pool._claim_next_task_for_owner("backtest", "work-child-0").task_id == 2
    pool.task_run_key = "run-a"
    cli = pool._claim_next_task_for_owner("market_data", "work-child-0")
    assert cli.task_id == 1 and cli.lease_token != shared.lease_token
    assert len(cli.lease_token) == 32
    assert pool._claim_next_task_for_owner("backtest", "work-child-0").task_id == 1
    with sessions() as session:
        assert session.get(_Market, 2).status == "queued"
        assert session.get(_Market, 4).status == "queued"


def test_crashed_child_recovery_does_not_touch_another_attempt(lease_db, pool):
    _, sessions = lease_db
    with sessions() as session:
        session.add_all([_Market(id=1, status="running", lease_owner="api-token"),
                         _Market(id=2, status="running", lease_owner="cli-token", options_json={"task_run_key": "run-a"})])
    pool._release_lease_for_record(SimpleNamespace(worker_name="work-child-0", busy_with_task=1,
        busy_with_kind="market_data", busy_lease_token="api-token"))
    with sessions() as session:
        assert session.get(_Market, 1).status == "queued"
        assert session.get(_Market, 2).status == "running"


@pytest.mark.parametrize("kind", ["market_data", "backtest"])
@pytest.mark.parametrize("operation", ["renew", "crash", "dispatch_release"])
def test_previous_attempt_cannot_renew_or_release_reassigned_job(lease_db, pool, kind, operation):
    _, sessions = lease_db
    model = _Market if kind == "market_data" else _Backtest
    _own_job(sessions, token="new-attempt", kind=kind)
    record = SimpleNamespace(worker_name="work-child-0", busy_with_task=1,
        busy_with_kind=kind, busy_lease_token="old-attempt")
    with sessions() as session:
        original_expiry = session.get(model, 1).lease_expires_at
    if operation == "renew":
        pool._children[100] = record
        pool._renew_active_leases()
    elif operation == "crash":
        pool._release_lease_for_record(record)
    else:
        pool._release_lease(kind, 1, "old-attempt")
    with sessions() as session:
        job = session.get(model, 1)
        assert (job.status, job.lease_owner, job.lease_expires_at) == ("running", "new-attempt", original_expiry)


@pytest.mark.parametrize("kind", ["market_data", "backtest"])
def test_same_job_reclaimed_by_same_worker_name_gets_new_write_identity(lease_db, pool, kind):
    _, sessions = lease_db
    model = _Market if kind == "market_data" else _Backtest
    with sessions() as session:
        session.add(model(id=1))
    first = pool._claim_next_task_for_owner(kind, "work-child-0")
    pool._release_lease(kind, first.task_id, first.lease_token)
    second = pool._claim_next_task_for_owner(kind, "work-child-0")
    assert first.task_id == second.task_id and first.worker_name == second.worker_name
    assert first.lease_token != second.lease_token
    with leases.task_lease_scope(leases.TaskLease(kind, 1, first.lease_token)), pytest.raises(leases.LeaseLostError):
        with sessions() as session:
            session.add(_Result(id=1, value="old result"))
    with leases.task_lease_scope(leases.TaskLease(kind, 1, second.lease_token)), sessions() as session:
        session.add(_Result(id=2, value="current result"))
    with sessions() as session:
        assert list(session.scalars(select(_Result.value))) == ["current result"]


def test_reclaim_respects_scope_and_renew_does_not_revive_expired_token(lease_db, pool):
    _, sessions = lease_db
    expired = datetime.now(UTC) - timedelta(minutes=1)
    with sessions() as session:
        session.add_all([
            _Market(id=1, status="running", lease_owner="shared", lease_expires_at=expired),
            _Market(id=2, status="running", lease_owner="private", lease_expires_at=expired,
                options_json={"task_run_key": "run-a"}),
            _Market(id=3, status="running", lease_owner="direct", lease_expires_at=expired,
                requested_via="cli-direct"),
        ])
    pool._children[100] = SimpleNamespace(busy_with_task=1, busy_with_kind="market_data", busy_lease_token="shared")
    pool._renew_active_leases()
    pool._release_expired_leases()
    with sessions() as session:
        assert session.get(_Market, 1).status == "queued"
        assert session.get(_Market, 2).status == "running"
        assert session.get(_Market, 3).status == "running"


def test_terminal_cleanup_rejects_previous_attempt_token(lease_db, pool):
    _, sessions = lease_db
    with sessions() as session:
        session.add(_Market(id=1, status="succeeded", lease_owner="new", lease_expires_at=datetime.now(UTC)))
    pool._clear_terminal_lease("market_data", 1, "old")
    with sessions() as session:
        assert session.get(_Market, 1).lease_owner == "new"
    pool._clear_terminal_lease("market_data", 1, "new")
    with sessions() as session:
        assert session.get(_Market, 1).lease_owner == ""


def test_stale_and_duplicate_results_never_release_current_child(pool):
    record = SimpleNamespace(busy_with_task=7, busy_with_kind="market_data", busy_lease_token="new",
        process=SimpleNamespace(pid=100), worker_name="work-child-0")
    pool._children_by_worker_name[record.worker_name] = record
    result = TaskResult("market_data", 7, "succeeded", record.worker_name, "old")
    pool._handle_result(result)
    assert record.busy_lease_token == "new" and pool._free_child_pids == []
    with patch.object(pool, "_clear_terminal_lease") as cleanup:
        current = TaskResult("market_data", 7, "succeeded", record.worker_name, "new")
        pool._handle_result(current)
        pool._handle_result(current)
    cleanup.assert_called_once_with("market_data", 7, "new")
    assert pool._free_child_pids == [100] and pool._tasks_completed == 1


def test_transient_database_failure_retries_without_tearing_down_pool(pool):
    waits = []
    pool._stop_event.wait = waits.append
    pool._reap_dead_children = Mock()
    pool._drain_results = Mock()
    pool._renew_active_leases = Mock()
    pool._release_expired_leases = Mock()
    pool._spawn_children_for_pending_tasks = Mock()
    pool._maybe_heartbeat = Mock()
    pool._maybe_log_queue_summary = Mock()
    pool._shutdown_children = Mock()
    failure = OperationalError("SELECT", {}, RuntimeError("connection unavailable"))
    def dispatch():
        if pool._dispatch_pending_tasks.call_count < 3:
            raise failure
        pool.request_stop()
    pool._dispatch_pending_tasks = Mock(side_effect=dispatch)
    with patch.object(pools, "start_log_listener", return_value=Mock()):
        pool.run(install_signal_handlers=False, configure_logs=False)
    assert waits[:2] == [pool.poll_interval_seconds, pool.poll_interval_seconds * 2]
    assert pool._dispatch_pending_tasks.call_count == 3
    pool._shutdown_children.assert_called_once_with()


def _stub_work_loop_dependencies(pool):
    for method in ("_reap_dead_children", "_drain_results", "_renew_active_leases", "_release_expired_leases",
                   "_spawn_children_for_pending_tasks", "_maybe_heartbeat", "_maybe_log_queue_summary", "_shutdown_children"):
        setattr(pool, method, Mock())


def test_stop_request_interrupts_real_database_retry_wait(pool):
    _stub_work_loop_dependencies(pool)
    pool.poll_interval_seconds = 30
    entered_wait = Event()
    original_wait = pool._stop_event.wait

    def wait_for_stop(timeout):
        entered_wait.set()
        return original_wait(timeout)

    pool._stop_event.wait = wait_for_stop
    pool._dispatch_pending_tasks = Mock(side_effect=OperationalError("SELECT", {}, RuntimeError("connection lost")))
    with patch.object(pools, "start_log_listener", return_value=Mock()), ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(pool.run, install_signal_handlers=False, configure_logs=False)
        try:
            assert entered_wait.wait(2)
            pool.request_stop()
            future.result(timeout=2)
        finally:
            pool.request_stop()
    pool._dispatch_pending_tasks.assert_called_once()
    pool._shutdown_children.assert_called_once()


def test_nonretryable_database_error_propagates_and_shuts_down(pool):
    _stub_work_loop_dependencies(pool)
    original = RuntimeError("invalid object state")
    original.sqlstate = "55000"
    failure = OperationalError("SELECT", {}, original)
    pool._dispatch_pending_tasks = Mock(side_effect=failure)
    pool._stop_event.wait = Mock()
    with patch.object(pools, "start_log_listener", return_value=Mock()), pytest.raises(OperationalError) as captured:
        pool.run(install_signal_handlers=False, configure_logs=False)
    assert captured.value is failure
    pool._stop_event.wait.assert_not_called()
    pool._shutdown_children.assert_called_once()


@pytest.mark.parametrize("sqlstate,retryable", [("08006", True), ("57P01", True), ("40P01", True), ("55000", False)])
def test_only_transient_operational_sqlstates_are_retried(sqlstate, retryable):
    original = RuntimeError("database error")
    original.sqlstate = sqlstate
    assert pools._is_transient_database_error(OperationalError("SELECT", {}, original)) is retryable


def test_postgresql_write_lock_fences_reassignment_until_commit(lease_db):
    engine, sessions = lease_db
    if engine.dialect.name != "postgresql":
        pytest.skip("行锁验证需要显式隔离 PostgreSQL 配置")
    expected = _own_job(sessions)
    started, completed = Event(), Event()
    def replace_owner():
        with sessions() as session:
            started.set()
            session.execute(update(_Market).where(_Market.id == 1).values(lease_owner="replacement"))
        completed.set()
    with ThreadPoolExecutor(max_workers=1) as executor, leases.task_lease_scope(expected), Session(engine) as session:
        session.add(_Result(id=1, value="owned"))
        session.flush()
        future = executor.submit(replace_owner)
        assert started.wait(2)
        assert not completed.wait(0.1)
        session.commit()
        future.result(timeout=5)
        session.add(_Result(id=2, value="stale"))
        with pytest.raises(leases.LeaseLostError):
            session.commit()


@pytest.mark.parametrize("kind", ["market_data", "backtest"])
def test_postgresql_concurrent_claim_skips_locked_job(lease_db, pool, kind):
    engine, sessions = lease_db
    if engine.dialect.name != "postgresql":
        pytest.skip("SKIP LOCKED 验证需要显式隔离 PostgreSQL 配置")
    model = _Market if kind == "market_data" else _Backtest
    claim = pool._claim_ingestion_job_on_session if kind == "market_data" else pool._claim_backtest_job_on_session
    with sessions() as session:
        session.add_all([model(id=1), model(id=2)])
    with sessions() as first, ThreadPoolExecutor(max_workers=1) as executor:
        claimed = claim(first, "first-token", datetime.now(UTC) + timedelta(minutes=5))
        assert claimed == 1
        second = executor.submit(pool._claim_next_task_for_owner, kind, "work-child-0").result(timeout=5)
        assert second.task_id == 2
    with sessions() as session:
        assert session.get(model, 1).lease_owner == "first-token"
        assert session.get(model, 2).lease_owner == second.lease_token


def test_market_universe_direct_enqueue_persists_owner_before_commit(monkeypatch):
    from strategy_studio.domains.market_data import sync
    session = Mock()
    job = SimpleNamespace(id=10)
    captured = {}
    @contextmanager
    def session_scope():
        yield session
    def create(_session, **kwargs):
        captured.update(kwargs)
        return job
    def commit():
        assert captured["options_json"]["task_run_key"] == "direct-run"
        assert job.summary_json["task_run_key"] == "direct-run"
        assert captured["initial_status"] == "waiting"
    session.commit.side_effect = commit
    monkeypatch.setattr(sync, "managed_session", session_scope)
    monkeypatch.setattr(sync, "ensure_data_provider", Mock())
    monkeypatch.setattr(sync, "create_data_ingestion_job", create)
    with patch("strategy_studio.domains.market_data.service.invalidate_market_data_page_summary_cache"):
        payload = sync.enqueue_market_universe_refresh(market="US", requested_via="cli-direct", task_run_key="direct-run")
    assert payload["status"] == "waiting"
    session.commit.assert_called_once_with()


@pytest.mark.parametrize("kind", ["market_data", "backtest"])
def test_worker_returns_lost_lease_without_marking_business_failure(kind):
    from strategy_studio.runtime import work_process
    entry = "_run_market_data_job" if kind == "market_data" else "_run_backtest_job"
    envelope = TaskEnvelope(kind, 1, "work-child-0", "expired")
    with patch.object(work_process, entry, side_effect=leases.LeaseLostError("expired")):
        result = work_process._run_one_task(envelope)
    assert result.status == "lease_lost" and result.lease_token == "expired"
