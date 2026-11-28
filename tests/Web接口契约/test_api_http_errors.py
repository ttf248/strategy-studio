"""api/_http_errors 单测。

把 api/routes/*.py 里反复出现的 ``try/except ValueError -> HTTPException
(400) / RuntimeError -> 502`` 模式收敛到 ``api._http_errors``。
"""

from __future__ import annotations

import unittest

from fastapi import HTTPException


class HttpErrorsTests(unittest.TestCase):
    def test_value_error_to_400(self) -> None:
        from strategy_studio.api._http_errors import raise_http_from_exception

        with self.assertRaises(HTTPException) as ctx:
            try:
                raise ValueError("bad payload")
            except ValueError as exc:
                raise_http_from_exception(exc)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.detail, "bad payload")

    def test_runtime_error_maps_to_502_by_default(self) -> None:
        from strategy_studio.api._http_errors import raise_http_from_exception

        with self.assertRaises(HTTPException) as ctx:
            try:
                raise RuntimeError("upstream failed")
            except RuntimeError as exc:
                raise_http_from_exception(exc)
        self.assertEqual(ctx.exception.status_code, 502)
        self.assertEqual(ctx.exception.detail, "upstream failed")

    def test_permission_error_maps_to_403(self) -> None:
        from strategy_studio.api._http_errors import raise_http_from_exception

        with self.assertRaises(HTTPException) as ctx:
            try:
                raise PermissionError("not allowed")
            except PermissionError as exc:
                raise_http_from_exception(exc)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.detail, "not allowed")

    def test_not_implemented_error_maps_to_501(self) -> None:
        from strategy_studio.api._http_errors import raise_http_from_exception

        with self.assertRaises(HTTPException) as ctx:
            try:
                raise NotImplementedError("todo")
            except NotImplementedError as exc:
                raise_http_from_exception(exc)
        self.assertEqual(ctx.exception.status_code, 501)
        self.assertEqual(ctx.exception.detail, "todo")

    def test_unknown_exception_passes_through_500(self) -> None:
        from strategy_studio.api._http_errors import raise_http_from_exception

        class CustomError(Exception):
            pass

        with self.assertRaises(HTTPException) as ctx:
            try:
                raise CustomError("custom")
            except CustomError as exc:
                raise_http_from_exception(exc)
        self.assertEqual(ctx.exception.status_code, 500)
        self.assertEqual(ctx.exception.detail, "custom")

    def test_value_error_overridable_to_400_status(self) -> None:
        from strategy_studio.api._http_errors import raise_http_from_exception

        with self.assertRaises(HTTPException) as ctx:
            try:
                raise ValueError("conflict")
            except ValueError as exc:
                raise_http_from_exception(exc, status_code=409)
        self.assertEqual(ctx.exception.status_code, 409)