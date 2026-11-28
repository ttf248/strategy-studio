from __future__ import annotations

"""飞书开放平台群消息通知。"""

import json
import time
from dataclasses import dataclass
from typing import Any

import requests
from loguru import logger

from strategy_studio.core.runtime_config import get_runtime_config


TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
MESSAGE_URL = "https://open.feishu.cn/open-apis/im/v1/messages"


@dataclass(frozen=True, slots=True)
class FeishuSettings:
    enabled: bool
    app_id: str
    app_secret: str
    chat_id: str
    message_style: str = "text"
    timeout_seconds: float = 10.0

    @classmethod
    def from_config(cls) -> "FeishuSettings":
        config = get_runtime_config().feishu
        return cls(
            enabled=config.enabled,
            app_id=config.app_id.strip(),
            app_secret=config.app_secret.strip(),
            chat_id=config.chat_id.strip(),
            message_style=config.message_style.strip().lower() or "text",
            timeout_seconds=config.timeout_seconds,
        )

    @property
    def configured(self) -> bool:
        return bool(self.app_id and self.app_secret and self.chat_id)


class FeishuNotifier:
    """使用自建应用凭证发送飞书群消息。

    只依赖开放平台 HTTP API：先换取 tenant_access_token，再按 chat_id 发送。
    """

    def __init__(self, settings: FeishuSettings | None = None, *, session: requests.Session | None = None) -> None:
        self.settings = settings or FeishuSettings.from_config()
        self._session = session or requests.Session()
        self._token = ""
        self._token_expires_at = 0.0

    def enabled(self) -> bool:
        return self.settings.enabled and self.settings.configured

    def send_text(self, text: str) -> bool:
        if not self.enabled():
            logger.info("飞书通知未启用或配置不完整，跳过发送。")
            return False
        token = self._tenant_access_token()
        payload = {
            "receive_id": self.settings.chat_id,
            "msg_type": "text",
            "content": json.dumps({"text": text}, ensure_ascii=False),
        }
        response = self._session.post(
            f"{MESSAGE_URL}?receive_id_type=chat_id",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json=payload,
            timeout=self.settings.timeout_seconds,
        )
        data = _read_json_response(response)
        if int(data.get("code") or 0) != 0:
            raise RuntimeError(f"飞书消息发送失败: code={data.get('code')} msg={data.get('msg')}")
        logger.info("飞书任务通知已发送: chat_id={}", self.settings.chat_id)
        return True

    def _tenant_access_token(self) -> str:
        now = time.time()
        if self._token and now < self._token_expires_at - 60:
            return self._token
        response = self._session.post(
            TOKEN_URL,
            json={"app_id": self.settings.app_id, "app_secret": self.settings.app_secret},
            timeout=self.settings.timeout_seconds,
        )
        data = _read_json_response(response)
        if int(data.get("code") or 0) != 0:
            raise RuntimeError(f"飞书 tenant_access_token 获取失败: code={data.get('code')} msg={data.get('msg')}")
        token = str(data.get("tenant_access_token") or "")
        if not token:
            raise RuntimeError("飞书 tenant_access_token 获取失败: 响应缺少 token")
        expire_seconds = int(data.get("expire") or 7200)
        self._token = token
        self._token_expires_at = now + max(60, expire_seconds)
        return token


def _read_json_response(response: requests.Response) -> dict[str, Any]:
    try:
        response.raise_for_status()
        data = response.json()
    except Exception as exc:
        raise RuntimeError(f"飞书 HTTP 请求失败: {exc}") from exc
    if not isinstance(data, dict):
        raise RuntimeError("飞书 HTTP 响应不是 JSON 对象")
    return data
