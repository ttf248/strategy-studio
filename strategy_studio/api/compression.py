"""在 Starlette 压缩前处理编码权重，尊重客户端显式禁用 gzip 的请求。"""
from math import isfinite

from starlette.datastructures import Headers
from starlette.middleware.gzip import GZipMiddleware
from starlette.types import Receive, Scope, Send


class NegotiatedGZipMiddleware(GZipMiddleware):
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # 路径进度需要逐块送达；gzip 会缓存小块，直连接口也必须保留即时进度。
        if scope["type"] == "http" and scope.get("path") == "/api/market-data/dca-scenarios":
            await self.app(scope, receive, send)
            return
        if scope["type"] == "http":
            encodings: dict[str, float] = {}
            for part in Headers(scope=scope).get("accept-encoding", "").lower().split(","):
                name, *parameters = part.strip().split(";")
                quality = next((value.strip()[2:] for value in parameters if value.strip().startswith("q=")), "1")
                try:
                    weight = float(quality)
                except ValueError:
                    weight = 0
                encodings[name] = weight if isfinite(weight) and 0 <= weight <= 1 else 0
            accepted = encodings.get("gzip", encodings.get("*", 0)) > 0
            headers = [(key, value) for key, value in scope["headers"] if key.lower() != b"accept-encoding"]
            headers.append((b"accept-encoding", b"gzip" if accepted else b"identity"))
            scope = {**scope, "headers": headers}
        await super().__call__(scope, receive, send)
