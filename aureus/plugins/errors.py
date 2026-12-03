"""插件后端错误：消息面向用户，不含提示词、密钥或私人数据。"""


class PluginBackendError(RuntimeError):
    """插件后端生命周期或能力调用失败。"""


class PluginPermissionDenied(PluginBackendError):  # noqa: N818
    """插件没有声明或没有被允许使用这项能力。"""


class PluginCapabilityError(PluginBackendError):
    """能力调用本身失败，例如 HTTP 目标被拒绝或参数无效。"""


class PluginBackendTimeout(PluginBackendError):  # noqa: N818
    """插件启动、回调或能力调用超时。"""


class PluginResourceLimitError(PluginBackendError):
    """插件超出存储、请求或响应大小限制。"""


class PluginBackendCrashed(PluginBackendError):  # noqa: N818
    """插件进程意外退出。"""
