from __future__ import annotations

import unittest
from types import SimpleNamespace

from strategy_studio.persistence.repositories.sequence_guard import rewind_exhausted_integer_sequence


class _ScalarResult:
    def __init__(self, value: int) -> None:
        self._value = value

    def scalar_one(self) -> int:
        return self._value


class _MappingResult:
    def __init__(self, payload: dict[str, int] | None) -> None:
        self._payload = payload

    def mappings(self) -> "_MappingResult":
        return self

    def one_or_none(self) -> dict[str, int] | None:
        return self._payload


class _FakeSession:
    def __init__(self, *, last_value: int, max_value: int, table_max_id: int) -> None:
        self.last_value = last_value
        self.max_value = max_value
        self.table_max_id = table_max_id
        self.calls: list[tuple[str, dict[str, object] | None]] = []

    def execute(self, statement: object, params: dict[str, object] | None = None) -> object:
        sql_text = str(statement)
        self.calls.append((sql_text, params))
        if "FROM pg_sequences" in sql_text:
            return _MappingResult({"last_value": self.last_value, "max_value": self.max_value})
        if "MAX(\"id\")" in sql_text:
            return _ScalarResult(self.table_max_id)
        if "setval" in sql_text:
            return SimpleNamespace()
        raise AssertionError(f"unexpected sql: {sql_text}")


class SequenceGuardTests(unittest.TestCase):
    def test_rewinds_sequence_when_last_value_hit_integer_ceiling_but_table_has_room(self) -> None:
        session = _FakeSession(last_value=2147483647, max_value=2147483647, table_max_id=2044991051)

        changed = rewind_exhausted_integer_sequence(
            session,  # type: ignore[arg-type]
            table_name="market_data_indicators",
            sequence_name="market_data_indicators_id_seq",
        )

        self.assertTrue(changed)
        self.assertIn("setval", session.calls[-1][0])
        self.assertEqual(session.calls[-1][1], {"sequence_name": "market_data_indicators_id_seq", "seed": 2044991051})

    def test_skips_when_sequence_still_has_headroom(self) -> None:
        session = _FakeSession(last_value=100, max_value=2147483647, table_max_id=90)

        changed = rewind_exhausted_integer_sequence(
            session,  # type: ignore[arg-type]
            table_name="market_data_indicators",
            sequence_name="market_data_indicators_id_seq",
        )

        self.assertFalse(changed)
        self.assertEqual(len(session.calls), 1)


if __name__ == "__main__":
    unittest.main()
