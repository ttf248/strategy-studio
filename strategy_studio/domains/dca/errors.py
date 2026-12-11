"""定投任务的业务异常。"""


class JobActiveError(ValueError):
    """任务未结束，不能删除持久化结果。"""
