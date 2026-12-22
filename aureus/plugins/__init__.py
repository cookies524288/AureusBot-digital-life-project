"""插件后端宿主：进程模型、权限 scope 与宿主能力（D275–D277）。"""

from aureus.plugins.errors import (
    PluginBackendCrashed,
    PluginBackendError,
    PluginBackendTimeout,
    PluginCapabilityError,
    PluginPermissionDenied,
    PluginResourceLimitError,
)
from aureus.plugins.host import (
    PluginBackendHost,
    PluginBackendStatus,
    PluginRestartPolicy,
    PluginTimeouts,
)

__all__ = [
    "PluginBackendCrashed",
    "PluginBackendError",
    "PluginBackendHost",
    "PluginBackendStatus",
    "PluginBackendTimeout",
    "PluginCapabilityError",
    "PluginPermissionDenied",
    "PluginResourceLimitError",
    "PluginRestartPolicy",
    "PluginTimeouts",
]
