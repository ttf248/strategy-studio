from __future__ import annotations

from contextlib import AbstractContextManager
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from strategy_studio.domains.symbols import service as symbol_pools
from strategy_studio.api.app import create_app


class _SessionContext(AbstractContextManager):
    def __init__(self, session: object) -> None:
        self.session = session

    def __enter__(self) -> object:
        return self.session

    def __exit__(self, exc_type, exc, traceback) -> bool:
        return False


class SymbolPoolServiceTests(unittest.TestCase):
    def test_create_pool_normalizes_metadata_and_initial_members(self) -> None:
        session = object()
        pool = SimpleNamespace(pool_key="ai_focus", members=[])
        detail = {"pool_key": "ai_focus", "name": "AI 主题池", "members": [{"symbol": "NVDA"}]}
        with (
            patch("strategy_studio.domains.symbols.service.default_symbol_pool_key", return_value="nasdaq_100"),
            patch("strategy_studio.domains.symbols.service.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.symbols.service.create_symbol_pool", return_value=pool) as mock_create,
            patch("strategy_studio.domains.symbols.service.add_symbol_pool_member") as mock_add,
            patch("strategy_studio.domains.symbols.service.get_symbol_pool_detail", return_value=detail),
        ):
            result = symbol_pools.create_symbol_pool_definition(
                {
                    "pool_key": " AI_Focus ",
                    "name": " AI 主题池 ",
                    "market_code": "us",
                    "members": [{"symbol": " nvda ", "name": "NVIDIA", "rank": 1}],
                }
            )

        self.assertEqual(result, detail)
        self.assertEqual(mock_create.call_args.args[1]["pool_key"], "ai_focus")
        self.assertEqual(mock_create.call_args.args[1]["market_code"], "US")
        self.assertEqual(mock_add.call_args.args[2]["symbol"], "NVDA")

    def test_create_pool_rejects_invalid_key_and_market(self) -> None:
        with self.assertRaisesRegex(ValueError, "合约池 key"):
            symbol_pools.create_symbol_pool_definition({"pool_key": "中文池", "name": "测试"})
        with self.assertRaisesRegex(ValueError, "market_code"):
            symbol_pools.create_symbol_pool_definition(
                {"pool_key": "bad_market", "name": "测试", "market_code": "EU"}
            )

    def test_update_pool_keeps_key_immutable(self) -> None:
        session = object()
        pool = SimpleNamespace(pool_key="ai_focus")
        with (
            patch("strategy_studio.domains.symbols.service.default_symbol_pool_key", return_value="nasdaq_100"),
            patch("strategy_studio.domains.symbols.service.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.symbols.service.get_symbol_pool", return_value=pool),
            patch("strategy_studio.domains.symbols.service.update_symbol_pool") as mock_update,
            patch(
                "strategy_studio.domains.symbols.service.get_symbol_pool_detail",
                return_value={"pool_key": "ai_focus", "name": "新版名称"},
            ),
        ):
            result = symbol_pools.update_symbol_pool_definition(
                "AI_FOCUS",
                {"pool_key": "other", "name": " 新版名称 ", "is_active": False},
            )

        self.assertEqual(result["name"], "新版名称")
        update_payload = mock_update.call_args.args[2]
        self.assertNotIn("pool_key", update_payload)
        self.assertEqual(update_payload["name"], "新版名称")
        self.assertFalse(update_payload["is_active"])

    def test_delete_default_pool_is_blocked(self) -> None:
        with patch("strategy_studio.domains.symbols.service.default_symbol_pool_key", return_value="nasdaq_100"):
            with self.assertRaisesRegex(ValueError, "默认合约池不能删除"):
                symbol_pools.delete_symbol_pool_definition("nasdaq_100")

    def test_member_crud_normalizes_symbol_and_preserves_pool(self) -> None:
        session = object()
        member = SimpleNamespace(symbol="NVDA")
        pool = SimpleNamespace(pool_key="ai_focus", members=[member])
        with (
            patch("strategy_studio.domains.symbols.service.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.symbols.service.get_symbol_pool", return_value=pool),
            patch("strategy_studio.domains.symbols.service.add_symbol_pool_member", return_value=member) as mock_add,
        ):
            added = symbol_pools.add_symbol_pool_member_definition(
                "ai_focus", {"symbol": " nvda ", "market_code": "us"}
            )
        self.assertEqual(added["member"]["symbol"], "NVDA")
        self.assertEqual(mock_add.call_args.args[2]["market_code"], "US")

        with (
            patch("strategy_studio.domains.symbols.service.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.symbols.service.get_symbol_pool", return_value=pool),
            patch("strategy_studio.domains.symbols.service.get_symbol_pool_member", return_value=member),
            patch("strategy_studio.domains.symbols.service.delete_symbol_pool_member") as mock_delete,
        ):
            deleted = symbol_pools.delete_symbol_pool_member_definition("ai_focus", "nvda")
        self.assertEqual(deleted, {"pool_key": "ai_focus", "symbol": "NVDA"})
        mock_delete.assert_called_once_with(session, member)


class SymbolPoolApiTests(unittest.TestCase):
    def test_detail_endpoint_passes_optional_version_date(self) -> None:
        client = TestClient(create_app())
        expected = {"pool_key": "ai_focus", "version_date": "2026-07-21", "members": []}
        with patch(
            "strategy_studio.api.routes.market_data.symbols_use_cases.fetch_symbol_pool_detail",
            return_value=expected,
        ) as mock_fetch:
            response = client.get("/api/symbol-pools/ai_focus?version_date=2026-07-21")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected)
        self.assertEqual(mock_fetch.call_args.args, ("ai_focus",))
        self.assertEqual(mock_fetch.call_args.kwargs["version_date"], "2026-07-21")

    def test_create_endpoint_maps_request_model_to_service(self) -> None:
        client = TestClient(create_app())
        expected = {"pool_key": "ai_focus", "name": "AI 主题池", "members": []}
        with patch("strategy_studio.api.routes.market_data.symbols_use_cases.create_symbol_pool", return_value=expected) as mock_create:
            response = client.post(
                "/api/symbol-pools",
                json={
                    "pool_key": "ai_focus",
                    "name": "AI 主题池",
                    "market_code": "US",
                    "members": [],
                },
            )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json(), expected)
        self.assertEqual(mock_create.call_args.kwargs["payload"]["pool_key"], "ai_focus")

    def test_member_update_endpoint_excludes_unset_fields(self) -> None:
        client = TestClient(create_app())
        expected = {"pool_key": "ai_focus", "member": {"symbol": "NVDA"}}
        with patch(
            "strategy_studio.api.routes.market_data.symbols_use_cases.update_symbol_pool_member",
            return_value=expected,
        ) as mock_update:
            response = client.put(
                "/api/symbol-pools/ai_focus/members/NVDA",
                json={"rank": 3},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_update.call_args.kwargs["payload"], {"rank": 3})


if __name__ == "__main__":
    unittest.main()
