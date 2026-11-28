"""cli/_registry 单测。"""

from __future__ import annotations

import unittest


def _fake_handler(args):
    return 0


class CliRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        from strategy_studio.cli._registry import reset_handlers

        reset_handlers()

    def test_register_and_get(self) -> None:
        from strategy_studio.cli._registry import get_handler, register_handler

        register_handler("foo", _fake_handler)
        self.assertIs(get_handler("foo"), _fake_handler)

    def test_get_unregistered_raises_keyerror(self) -> None:
        from strategy_studio.cli._registry import get_handler

        with self.assertRaises(KeyError):
            get_handler("missing")

    def test_list_returns_sorted(self) -> None:
        from strategy_studio.cli._registry import list_handlers, register_handler

        register_handler("zeta", _fake_handler)
        register_handler("alpha", _fake_handler)
        names = [name for name, _ in list_handlers()]
        self.assertEqual(names, ["alpha", "zeta"])

    def test_register_overwrites_same_name(self) -> None:
        from strategy_studio.cli._registry import get_handler, register_handler

        def handler_a(args):
            return 1

        def handler_b(args):
            return 2

        register_handler("dup", handler_a)
        register_handler("dup", handler_b)
        self.assertIs(get_handler("dup"), handler_b)

    def test_reset_clears_all(self) -> None:
        from strategy_studio.cli._registry import (
            list_handlers,
            register_handler,
            reset_handlers,
        )

        register_handler("foo", _fake_handler)
        register_handler("bar", _fake_handler)
        reset_handlers()
        self.assertEqual(list_handlers(), [])