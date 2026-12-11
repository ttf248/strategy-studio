"""仓库层：按业务域拆分的数据访问对象（DAO）。

每个仓库文件对应一个或一组紧密相关的业务表，提供面向业务的查询 /
写入方法，避免业务代码直接拼 SQL。

仓库文件依赖 :mod:`strategy_studio.persistence.models` 与
:mod:`strategy_studio.persistence.session`，不允许反向依赖业务域（位于
:mod:`strategy_studio.domains`）。例外：仓库内可能 ``import`` 跨域同名
常量（如枚举值），但不应 import 服务层逻辑。
"""