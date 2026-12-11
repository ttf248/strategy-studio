from __future__ import annotations

import unittest
from contextlib import AbstractContextManager
from unittest.mock import patch
from types import SimpleNamespace

from strategy_studio.domains.symbols import pool_updaters
from strategy_studio.persistence.repositories.symbol_pools import (
    _canonical_payload_members,
    _canonical_pool_members,
    replace_symbol_pool_from_payload,
)


class _ResponseDouble:
    def __init__(self, payload: dict[str, object] | None = None, *, text: str = "") -> None:
        self._payload = payload
        self.text = text
        self.encoding = "utf-8"
        self.apparent_encoding = "utf-8"

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, object]:
        return self._payload or {}


class _SessionDouble:
    def __init__(self) -> None:
        self.commits = 0

    def commit(self) -> None:
        self.commits += 1


class _SessionContext(AbstractContextManager):
    def __init__(self) -> None:
        self.session = _SessionDouble()

    def __enter__(self):
        return self.session

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class SymbolPoolUpdaterTests(unittest.TestCase):
    def test_unchanged_members_are_canonicalized_without_creating_a_new_version(self) -> None:
        pool = SimpleNamespace(
            market_code="CN",
            members=[
                SimpleNamespace(
                    symbol="600000.SS",
                    source_symbol="600000.SH",
                    name="浦发银行",
                    market_code="CN",
                    exchange="SH",
                    rank=1,
                )
            ],
        )
        payload = {
            "market_code": "CN",
            "members": [
                {
                    "symbol": "600000.SS",
                    "source_symbol": "600000.SH",
                    "name": "浦发银行",
                    "market_code": "CN",
                    "exchange": "SH",
                    "rank": 1,
                }
            ],
        }

        self.assertEqual(_canonical_pool_members(pool), _canonical_payload_members(payload))

    def test_unchanged_pool_reuses_latest_version(self) -> None:
        latest = SimpleNamespace(
            pool_key="sse_50",
            version_date=pool_updaters.date(2026, 6, 30),
            market_code="CN",
            members=[
                SimpleNamespace(
                    symbol="600000.SS", source_symbol="600000.SH", name="浦发银行",
                    market_code="CN", exchange="SH", rank=1,
                )
            ],
        )
        session = SimpleNamespace(
            execute=lambda _statement: SimpleNamespace(
                scalars=lambda: SimpleNamespace(first=lambda: latest)
            )
        )

        result = replace_symbol_pool_from_payload(
            session,
            {
                "pool_key": "sse_50",
                "market_code": "CN",
                "source_date": "2026-07-22",
                "members": [
                    {
                        "symbol": "600000.SS", "source_symbol": "600000.SH", "name": "浦发银行",
                        "market_code": "CN", "exchange": "SH", "rank": 1,
                    }
                ],
            },
        )

        self.assertTrue(result["unchanged"])
        self.assertEqual(result["version_date"], "2026-06-30")
        self.assertEqual(result["inserted_pool_count"], 0)

    def test_fetch_sse_50_from_eastmoney_builds_yahoo_symbols(self) -> None:
        rows = [
            {
                "SECUCODE": "600000.SH",
                "SECURITY_NAME_ABBR": "浦发银行",
                "MAXTRADEDATE": "2026-06-30 00:00:00",
            }
            for _ in range(45)
        ]
        rows[1]["SECUCODE"] = "000001.SZ"

        with patch(
            "strategy_studio.domains.symbols.pool_updaters.requests.get",
            return_value=_ResponseDouble({"success": True, "result": {"data": rows}}),
        ):
            payload = pool_updaters._fetch_eastmoney_index_pool("sse_50")

        self.assertEqual(payload["pool_key"], "sse_50")
        self.assertEqual(payload["source_date"], "2026-06-30")
        members = payload["members"]
        self.assertEqual(len(members), 45)
        self.assertEqual(members[0]["symbol"], "600000.SS")
        self.assertEqual(members[0]["source_symbol"], "600000.SH")
        self.assertEqual(members[1]["exchange"], "SZ")

    def test_fetch_a500_from_eastmoney_uses_type_6(self) -> None:
        rows = [
            {
                "SECUCODE": "000001.SZ",
                "SECURITY_NAME_ABBR": "平安银行",
                "MAXTRADEDATE": "2026-07-01 00:00:00",
            }
            for _ in range(450)
        ]
        captured_params = {}

        def fake_get(url, *, params, headers, timeout):
            captured_params.update(params)
            return _ResponseDouble({"success": True, "result": {"data": rows}})

        with patch("strategy_studio.domains.symbols.pool_updaters.requests.get", side_effect=fake_get):
            payload = pool_updaters._fetch_eastmoney_index_pool("csi_a500")

        self.assertEqual(payload["pool_key"], "csi_a500")
        self.assertEqual(captured_params["filter"], '(TYPE="6")')
        self.assertEqual(len(payload["members"]), 450)

    def test_fetch_chi_next_50_from_sina_builds_yahoo_symbols(self) -> None:
        body_rows = "\n".join(
            f"<tr><td>300{i:03d}</td><td>创业样本{i}</td><td>2026-06-15</td></tr>"
            for i in range(50)
        )
        html = f"<html><body><table><tr><th>品种代码</th><th>品种名称</th><th>纳入日期</th></tr>{body_rows}</table></body></html>"

        with patch(
            "strategy_studio.domains.symbols.pool_updaters.requests.get",
            return_value=_ResponseDouble(text=html),
        ):
            payload = pool_updaters._fetch_sina_index_pool("chi_next_50")

        self.assertEqual(payload["pool_key"], "chi_next_50")
        self.assertEqual(payload["source_date"], "2026-06-15")
        members = payload["members"]
        self.assertEqual(len(members), 50)
        self.assertEqual(members[0]["symbol"], "300000.SZ")
        self.assertEqual(members[0]["source_symbol"], "300000.SZ")
        self.assertEqual(members[0]["exchange"], "SZ")

    def test_update_symbol_pool_replaces_payload(self) -> None:
        with (
            patch(
                "strategy_studio.domains.symbols.pool_updaters._fetch_eastmoney_index_pool",
                return_value={
                    "pool_key": "sse_50",
                    "name": "上证 50 指数成分股",
                    "source_date": "2026-06-30",
                    "source_url": "https://example.test",
                    "members": [{"symbol": "600000.SS", "source_symbol": "600000.SH"}],
                },
            ),
            patch("strategy_studio.domains.symbols.pool_updaters.managed_session", return_value=_SessionContext()),
            patch(
                "strategy_studio.domains.symbols.pool_updaters.replace_symbol_pool_from_payload",
                return_value={"pool_key": "sse_50", "inserted_member_count": 1},
            ) as mock_replace,
        ):
            result = pool_updaters.update_symbol_pool("sse_50")

        self.assertEqual(result["pool_key"], "sse_50")
        self.assertEqual(result["source_mode"], "online")
        self.assertEqual(mock_replace.call_count, 1)


if __name__ == "__main__":
    unittest.main()
