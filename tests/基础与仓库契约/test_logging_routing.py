"""日志路由规则的回归测试。

把 ``strategy_studio.core.logging._resolve_route`` 的关键分类判定
固化为测试，防止后续修改路由表时把业务事件错误归类到 worker.log
或把 HTTP 请求归类到 business.log，导致运维读盘时被无关噪音淹没。
"""

from __future__ import annotations

import unittest

from strategy_studio.core.logging import _resolve_route


class LoggingRouteTests(unittest.TestCase):
    """确保 5 类日志 sink 互不串味。"""

    # ---- HTTP ----
    def test_http_request_completion_routes_to_http(self) -> None:
        self.assertEqual(
            _resolve_route("[HTTP] 请求完成: GET /api/x status=200", "main"),
            "http",
        )

    def test_http_slow_request_routes_to_http(self) -> None:
        self.assertEqual(
            _resolve_route("[HTTP] 慢请求: GET /api/x status=200 duration=1500ms", "main"),
            "http",
        )

    def test_http_exception_routes_to_http(self) -> None:
        self.assertEqual(
            _resolve_route("HTTP 请求异常: foo", "main"),
            "http",
        )

    # ---- Worker ----
    def test_work_pool_lifecycle_routes_to_worker(self) -> None:
        """WorkPool / 子进程生命周期属于 worker.log，即使消息触发业务 worker。"""

        for message in (
            "WorkPool 启动: pid=1234 max_processes=8",
            "WorkPool spawn 子进程: pid=5678 worker=work-child-0",
            "WorkPool 收到信号 15，准备优雅退出",
            "WorkPool 收尾统计: dispatched=10 completed=8",
            "子进程启动: worker=work-child-0 pid=5678",
            "子进程退出: pid=12345 worker=work-child-0",
            "子进程领取任务: kind=market_data task_id=3",
            "子进程完成任务: kind=market_data task_id=3",
            "任务执行失败: kind=backtest task_id=5",
            "回收崩溃子进程的租约失败: worker=work-child-0",
            "续租在途任务失败: ...",
            "WorkPool 回收过期租约: kind=data_ingestion_jobs count=2",
            "worker 心跳写入失败: Object of type datetime is not JSON serializable",
            "WorkPool 任务 lease_lost: kind=market_data task_id=3",
        ):
            with self.subTest(message=message):
                self.assertEqual(
                    _resolve_route(message, "work-main"),
                    "worker",
                    f"{message!r} 应当归 worker.log",
                )

    # ---- Business ----
    def test_business_events_from_workers_route_to_business(self) -> None:
        """发生在子进程里的业务事件必须归 business.log，避免被生命周期噪音淹没。"""

        for message in (
            "Worker 领取行情任务：job_id=3 job_type=yahoo_pipeline_request",
            "Worker 领取行情任务: queue_job=10997 parent_job=10996 job_type=yahoo_pipeline_request workflow=pipeline",
            "Pipeline 开始步骤 1/1：Yahoo 日线同步",
            "Pipeline 步骤开始: run_job=11059 parent_job=10996 step=1/3 label=Yahoo 日线同步 interval=1d",
            "Pipeline 步骤完成: run_job=11059 parent_job=10996 step=1/3 label=Yahoo 日线同步 interval=1d status=succeeded",
            "Pipeline 步骤取消: run_job=11059 parent_job=10996 step=2/3 label=Yahoo 15 分钟同步 interval=15m",
            "Yahoo 同步进度：interval=1d 1/1 symbol=1810.HK",
            "Yahoo 同步收尾: run_job=11060 parent_job=10996 interval=1d status=succeeded symbols_total=1 processed=1",
            "行情子任务收尾: run_job=11060 parent_job=10996 symbol=SPY interval=1d status=succeeded stage=completed",
            "行情队列任务收尾: queue_job=10997 parent_job=10996 worker=work-child-2 requested_via=api workflow=pipeline status=cancelled",
            "批量父任务进度: parent_job=10996 workflow=pipeline status=running completed=776/3105 queued=2329 running=0",
            "进度回调已写入：parent_job=3 step=Yahoo 1/1 symbol=1810.HK",
            "[YAHOO] 开始下载: symbol=1810.HK interval=1d",
            "[YAHOO] 下载完成: symbol=1810.HK rows=1960",
            "行情 pipeline 进度: step=Yahoo 日线同步 50/200 (25%) elapsed=12.0s eta=36s",
            "行情 pipeline 收尾: status=succeeded symbols_total=200",
            "WorkPool 派发任务: kind=market_data task_id=3",
            "WorkPool 任务成功: kind=market_data task_id=3",
            "WorkPool 任务失败: kind=backtest task_id=5 error=...",
            "回测任务已领取",
            "回测任务执行完成",
            "回测参数寻优完成: best_score=1.5 best_params={...}",
            "macro_sync 系列开始: series_key=USTREASURY_YIELD_10Y",
            "macro_sync 系列完成: series_key=USTREASURY_YIELD_10Y",
            "读取待办任务数量失败，本轮不扩容: ...",
        ):
            with self.subTest(message=message):
                self.assertEqual(
                    _resolve_route(message, "work-child-0"),
                    "business",
                    f"{message!r} 应当归 business.log",
                )

    # ---- Main ----
    def test_main_worker_name_routes_to_main(self) -> None:
        self.assertEqual(_resolve_route("统一后端运行时已启动", "backend"), "main")

    def test_cli_default_worker_routes_to_main(self) -> None:
        self.assertEqual(_resolve_route("收到 run 命令: symbol=SPY", "main"), "main")

    # ---- 不变量：路由目标只能是 4 个分类之一 ----
    def test_route_result_is_one_of_four_categories(self) -> None:
        for message, worker_name in [
            ("unknown message", "main"),
            ("[HTTP] request", "main"),
            ("WorkPool foo", "work-main"),
            ("Pipeline foo", "work-child-0"),
        ]:
            with self.subTest(message=message, worker_name=worker_name):
                result = _resolve_route(message, worker_name)
                self.assertIn(result, {"http", "business", "worker", "main"})


if __name__ == "__main__":
    unittest.main()
