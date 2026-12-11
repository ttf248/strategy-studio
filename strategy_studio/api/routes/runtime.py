"""平台内核健康与运行能力接口。"""

from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/api/runtime/capabilities")
def runtime_capabilities(request: Request) -> dict[str, object]:
    return request.app.state.module_graph.to_capabilities_payload()


def get_routers() -> tuple[APIRouter, ...]:
    return (router,)
