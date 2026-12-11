"""FastAPI 应用入口。

``create_app`` 仅负责：

- 装载 CORS / 慢请求中间件；
- 暴露 ``/health``；
- ``include_router`` 注册业务路由；后台组件只由显式注入的运行时宿主管理。

业务端点请直接到 ``strategy_studio/api/routes/`` 下对应文件查阅；任何
共享依赖放 ``deps.py``，共享 schema 放 ``schemas.py``。
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from time import perf_counter

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from strategy_studio.modules import ResolvedModuleGraph, get_active_module_graph, override_module_graph
from strategy_studio.persistence.settings import load_platform_settings
from strategy_studio.api.deps import WorkerDisabledError
from strategy_studio.api.compression import NegotiatedGZipMiddleware
from strategy_studio.domains.platform_ops.metrics import record_request

from strategy_studio.api.routes.runtime import router as runtime_router
from strategy_studio.modules.loader import DisabledModuleMiddleware, load_routers_for_graph


SLOW_REQUEST_THRESHOLD_MS = 1000.0


def create_app(runtime=None, *, module_graph: ResolvedModuleGraph | None = None) -> FastAPI:
    """创建 API 应用；``serve`` 会传入统一运行时，测试默认只构造 HTTP 层。"""

    graph = module_graph or get_active_module_graph()
    settings = load_platform_settings()
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if runtime is not None:
            runtime.start()
        try:
            yield
        finally:
            if runtime is not None:
                runtime.stop()

    app = FastAPI(title="Strategy Studio Platform", version="1.0.0", lifespan=lifespan)
    app.state.module_graph = graph
    app.add_middleware(DisabledModuleMiddleware, graph=graph)
    app.add_middleware(NegotiatedGZipMiddleware, minimum_size=1024, compresslevel=3)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_allowed_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def log_http_request(request: Request, call_next) -> Response:
        started_at = perf_counter()
        method = request.method
        path = request.url.path
        try:
            response = await call_next(request)
        except Exception as exc:
            duration_ms = (perf_counter() - started_at) * 1000
            # 异常路径也记一笔 status=500 的指标，让运维页错误率反映真实失败。
            record_request(duration_ms=duration_ms, status_code=500)
            logger.bind(
                method=method,
                path=path,
                status_code=500,
                duration_ms=round(duration_ms, 2),
            ).exception("HTTP 请求异常: {}", exc)
            raise

        duration_ms = (perf_counter() - started_at) * 1000
        record_request(duration_ms=duration_ms, status_code=response.status_code)
        bound_logger = logger.bind(
            method=method,
            path=path,
            status_code=response.status_code,
            duration_ms=round(duration_ms, 2),
        )
        if duration_ms >= SLOW_REQUEST_THRESHOLD_MS or response.status_code >= 500:
            bound_logger.warning("[HTTP] 慢请求: {} {} status={} duration={:.1f}ms", method, path, response.status_code, duration_ms)
        else:
            bound_logger.debug("[HTTP] 请求完成: {} {} status={} duration={:.1f}ms", method, path, response.status_code, duration_ms)
        return response

    @app.exception_handler(WorkerDisabledError)
    async def worker_disabled(_: Request, exc: WorkerDisabledError) -> JSONResponse:
        return JSONResponse({
            "detail": f"当前未启动 {exc.queue} 队列。请在启动配置中显式启用 {exc.module} 或启用依赖队列后重启。",
            "code": "WORKER_DISABLED",
            "queue": exc.queue,
        }, status_code=503, headers={"Cache-Control": "no-store"})

    app.include_router(runtime_router)
    with override_module_graph(graph):
        for router in load_routers_for_graph(graph):
            app.include_router(router)
    return app
