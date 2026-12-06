"""运行记录：把每次工具调用留在内存里，供「运行记录」页展示。

只存调用方、工具名、参数与结果的摘要，不存原始订单。进程重启即清空，
演示时刷新页面不会丢，重启服务会重新累积。
"""

from threading import Lock

_LOCK = Lock()
_LOG = []
LIMIT = 60


def add(caller, tool, arguments=None, returns=None):
    with _LOCK:
        _LOG.append({"caller": caller, "tool": tool,
                     "arguments": arguments or {}, "returns": returns})
        del _LOG[:-LIMIT]
        return _LOG[-1]


def all():
    with _LOCK:
        return list(_LOG)


def clear():
    with _LOCK:
        _LOG.clear()
