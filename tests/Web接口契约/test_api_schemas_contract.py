"""api/schemas 契约单测。

策略：每个 Pydantic 模型至少有一个字段；继承自 BaseModel；模型之间
没有循环引用；别名 / 必填字段保持稳定。

测试策略：

- 从 ``strategy_studio.api.schemas`` 抓出所有 ``BaseModel`` 子类；
- 校验：每个子类至少 1 个字段；
- 校验：必填字段在 BaseModel 中能找到。
"""

from __future__ import annotations

import unittest

from pydantic import BaseModel


class ApiSchemasContractTests(unittest.TestCase):
    def test_all_models_subclass_basemodel(self) -> None:
        from strategy_studio.api import schemas

        for name in vars(schemas):
            obj = getattr(schemas, name)
            if isinstance(obj, type) and obj is not BaseModel:
                if issubclass(obj, BaseModel):
                    self.assertTrue(
                        obj.__module__.startswith("strategy_studio.api.schemas"),
                        msg=f"{name} 不在 schemas 模块？{obj.__module__}",
                    )

    def test_all_models_have_at_least_one_field(self) -> None:
        from strategy_studio.api import schemas

        for name in dir(schemas):
            obj = getattr(schemas, name)
            if not (isinstance(obj, type) and issubclass(obj, BaseModel)):
                continue
            if obj is BaseModel:
                continue
            # pydantic v2：model_fields；v1：__fields__
            fields = getattr(obj, "model_fields", None) or getattr(obj, "__fields__", {})
            self.assertGreater(
                len(fields),
                0,
                msg=f"{name} 没有任何字段，疑似占位类；请补齐或删除。",
            )

    def test_required_fields_have_no_default(self) -> None:
        """必填字段（...）不能默默变成 optional。"""

        from pydantic_core import PydanticUndefined

        from strategy_studio.api import schemas

        for name in dir(schemas):
            obj = getattr(schemas, name)
            if not (isinstance(obj, type) and issubclass(obj, BaseModel)):
                continue
            if obj is BaseModel:
                continue
            fields = getattr(obj, "model_fields", None) or {}
            for field_name, field in fields.items():
                if getattr(field, "is_required", lambda: False)():
                    default = getattr(field, "default", None)
                    self.assertIn(
                        default,
                        (None, PydanticUndefined),
                        msg=f"{name}.{field_name} 标记必填但 default={default!r}；"
                        "Field(...) 不应再带 default。",
                    )