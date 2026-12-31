"""Public local plugin manifests, activation receipts and marketplace projections."""

from typing import Literal, NotRequired

from typing_extensions import TypedDict

from aureus.common.plugin_description import PluginDescription
from aureus.plugins.marketplace import InstalledPluginStatus


class PluginCompatibility(TypedDict):
    """SemVer range checked against the installed Aureus version."""

    aureus: str


class PluginInterface(TypedDict):
    """Validated UI entry and its declared console access."""

    entry: str
    host: Literal["declarative", "react", "iframe"]
    permissions: list[Literal["console.read"]]


class PublicPluginManifest(TypedDict):
    """The local list omits the backend entry and preserves the manifest alias."""

    id: str
    name: str
    version: str
    apiVersion: Literal["1"]
    compatibility: PluginCompatibility
    ui: PluginInterface
    category: NotRequired[str]
    summary: NotRequired[str]
    author: NotRequired[str]
    license: NotRequired[str]
    repository: NotRequired[str]


class PluginTrust(TypedDict):
    """Trust and enablement are bound to an exact package digest."""

    manifest_version: str
    package_sha256: str
    trusted: bool
    enabled: bool
    package_changed: bool


class ListedPlugin(PluginTrust):
    """Installed package as inspected for this listing."""

    manifest: PublicPluginManifest
    source: Literal["builtin", "user"]
    compatible: bool
    compatibility_error: str | None
    ui_compatible: bool
    ui_error: str | None
    backend_permissions: list[str]
    backend_state: Literal[
        "none", "unknown", "starting", "running", "stopping", "stopped", "restarting", "failed"
    ]
    readme: str | None
    readme_error: str | None


class PluginListingError(TypedDict):
    """One inaccessible package, state file or user directory."""

    id: str
    reason: str


class PluginListResponse(TypedDict):
    """All readable packages and any independent listing failures."""

    plugins: list[ListedPlugin]
    errors: list[PluginListingError]


class PluginStateResponse(PluginTrust):
    """Trust receipt after confirmation or an enablement change."""

    plugin_id: str
    confirmed_at: str


class PluginActivationResponse(TypedDict):
    """Host-rendered description from the verified package."""

    description: PluginDescription
    package_sha256: str


class MarketplaceScopes(TypedDict):
    """The market previews both UI and backend permissions before installation."""

    ui: list[str]
    backend: list[str]


class MarketplaceRelease(TypedDict):
    """Public version with its compatibility result and download metadata."""

    version: str
    compatibility: PluginCompatibility
    permissions: MarketplaceScopes
    package_sha256: str
    download_url: str
    size: int | None
    compatible: bool


class MarketplacePackage(TypedDict):
    """Available versions and the local installation, when present."""

    id: str
    name: str
    summary: str
    source: Literal["official"]
    versions: list[MarketplaceRelease]
    latest_version: str | None
    latest_package_sha256: str | None
    installed: InstalledPluginStatus | None
    update_available: bool


class MarketplaceResponse(TypedDict):
    """The unconfigured marketplace supplies an empty plugin list."""

    configured: bool
    plugins: list[MarketplacePackage]


class MarketplaceUninstallResponse(TypedDict):
    """Acknowledgement of package removal."""

    plugin_id: str
    uninstalled: bool
