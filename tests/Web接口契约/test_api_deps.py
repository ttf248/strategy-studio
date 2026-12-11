"""api/deps 契约单测。

- ``principal_key_or_default()``：默认取 ``resolve_principal_key(None)``；
- 行为与 ``strategy_studio.persistence.principal`` 完全一致，不做额外缓存。
"""

from __future__ import annotations

import unittest
from unittest.mock import patch


class PrincipalKeyOrDefaultTests(unittest.TestCase):
    def test_default_delegates_to_resolve_principal_key_with_none(self) -> None:
        from strategy_studio.api import deps

        with patch.object(
            deps,
            "resolve_principal_key",
            return_value="alice@example.com",
        ) as mock_resolve:
            result = deps.principal_key_or_default()

        mock_resolve.assert_called_once_with(None)
        self.assertEqual(result, "alice@example.com")

    def test_returns_default_when_resolver_returns_local(self) -> None:
        from strategy_studio.api import deps

        with patch.object(
            deps,
            "resolve_principal_key",
            return_value="local",
        ):
            self.assertEqual(deps.principal_key_or_default(), "local")


class ResolvePrincipalKeyOrTests(unittest.TestCase):
    def test_returns_explicit_value_when_provided(self) -> None:
        from strategy_studio.api.deps import resolve_principal_key_or

        with patch(
            "strategy_studio.persistence.principal.resolve_principal_key"
        ) as mock_resolve:
            self.assertEqual(
                resolve_principal_key_or("alice@example.com"),
                "alice@example.com",
            )
        mock_resolve.assert_not_called()

    def test_falls_back_to_resolver_for_empty_value(self) -> None:
        from strategy_studio.api import deps

        with patch.object(
            deps,
            "resolve_principal_key",
            return_value="local",
        ) as mock_resolve:
            self.assertEqual(deps.resolve_principal_key_or(None), "local")
            self.assertEqual(deps.resolve_principal_key_or(""), "local")
        self.assertEqual(mock_resolve.call_count, 2)