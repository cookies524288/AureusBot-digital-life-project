"""公共地基 common：数据根目录与各类路径。

用户数据（数据库、配置、密钥、日志……）在项目检出的 aureus_home/ 或指定的“数据根目录”里。
项目检出时默认使用这个被 Git 忽略的目录（D31）；别处需要路径时，一律从 AureusPaths 取。
设计见 docs/14-user-data.md（D28、D31）。
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from platformdirs import user_data_path

# 源码检出默认放在项目目录；安装版找不到项目根目录时回退到系统用户数据目录。
APP_NAME = "Aureus"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
PROJECT_HOME = PROJECT_ROOT / "aureus_home"

# 指定数据根目录位置的环境变量；未指定时，源码检出默认用项目根目录下的 aureus_home/。
HOME_ENV_VAR = "AUREUS_HOME"
_HOME_POINTER = "aureus-home.txt"


class HomePathError(ValueError):
    """数据根目录的位置不合法：不是绝对路径，或者那里已经有一个文件。"""


def _require_absolute(home: Path, origin: str) -> None:
    # 为什么不接受相对路径：它的含义随运行时所在的目录变化，
    # 换个地方启动就会悄悄新建一份空数据，看起来像“失忆”。
    if not home.is_absolute():
        raise HomePathError(f"数据根目录必须是绝对路径，但{origin}给的是 {str(home)!r}。")


def resolve_home(
    explicit: str | Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> Path:
    """确定数据根目录的位置。

    优先级：显式参数（比如命令行的 --home） > 环境变量 AUREUS_HOME > 源码检出的 aureus_home/。
    未运行于源码检出时，用系统用户数据目录作为最后回退。

    Args:
        explicit: 显式指定的位置；为 None 或空白时忽略。
        environ: 环境变量表，默认读真实的环境变量；测试时可以传入假的。

    Returns:
        数据根目录的绝对路径。这里只确定位置，不创建文件夹。

    Raises:
        HomePathError: 指定的位置不是绝对路径。
    """
    environment = os.environ if environ is None else environ
    if explicit is not None and str(explicit).strip():
        raw, origin = str(explicit), "命令行参数"
    elif environment.get(HOME_ENV_VAR, "").strip():
        raw, origin = environment[HOME_ENV_VAR], f"环境变量 {HOME_ENV_VAR}"
    else:
        if (PROJECT_ROOT / "pyproject.toml").is_file():
            return PROJECT_HOME
        return user_data_path(APP_NAME, appauthor=False)
    home = Path(raw.strip()).expanduser()
    _require_absolute(home, origin)
    return home


def home_is_default(
    explicit: str | Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> bool:
    """数据根目录是不是落在默认位置（既没指定，也没设环境变量）。

    初始化命令靠它决定要不要提示用户选位置（D46）。参数含义同 resolve_home。
    """
    environment = os.environ if environ is None else environ
    if explicit is not None and str(explicit).strip():
        return False
    return not environment.get(HOME_ENV_VAR, "").strip()


def resolve_startup_home() -> Path:
    """按环境变量、项目迁移指针、默认数据根的优先级找到启动目录。"""
    if not home_is_default():
        return resolve_home()
    pointer = PROJECT_ROOT / _HOME_POINTER
    try:
        home = Path(pointer.read_text(encoding="utf-8-sig").strip())
    except FileNotFoundError:
        return resolve_home()
    except UnicodeDecodeError as error:
        raise HomePathError(f"请将 {pointer} 保存为 UTF-8 文本。") from error
    if not home.is_absolute() or not home.is_dir():
        raise HomePathError(f"请在 {pointer} 中填写现有数据根目录的绝对路径。")
    return home


@dataclass(frozen=True)
class AureusPaths:
    """数据根目录，以及它下面所有约定好的位置。布局见 docs/14-user-data.md 第 2 节。

    只要给出 home，其余路径都由它推出来；别处不要自己拼路径。
    """

    home: Path
    config_dir: Path = field(init=False)  # 配置文件夹
    runtime_config_file: Path = field(init=False)  # 运行配置 aureus.toml（不含密钥）
    models_config_file: Path = field(init=False)  # 模型配置 models.toml（不含密钥）
    identity_file: Path = field(init=False)  # 身份事实与四层人设 identity.toml
    web_password_file: Path = field(init=False)  # 网页密码哈希；没有它就是默认密码（D63）
    env_file: Path = field(init=False)  # 旧的明文密钥 .env，最低优先级的回退（D36）
    vault_file: Path = field(init=False)  # 加密的密钥库 secrets.vault（D36）
    master_key_file: Path = field(init=False)  # 主密钥 secrets.key，解开密钥库用（D36）
    data_dir: Path = field(init=False)  # 它的“家”：运行产生的数据
    database_file: Path = field(init=False)  # 核心数据库 aureus.db
    experiments_dir: Path = field(init=False)  # 实验台每个实验的有限运行结果（D82）
    halt_file: Path = field(init=False)  # 急停标记 halt.json，文件在就是急停中（D54）
    log_dir: Path = field(init=False)  # 日志
    diary_dir: Path = field(init=False)  # 每日日记
    memory_dir: Path = field(init=False)  # 记忆
    skills_dir: Path = field(init=False)  # 技能
    chat_assets_dir: Path = field(init=False)
    inbox_media_dir: Path = field(init=False)
    avatar_dir: Path = field(init=False)
    snapshots_dir: Path = field(init=False)  # 定期快照
    transfers_dir: Path = field(init=False)
    pending_import_dir: Path = field(init=False)
    snowluma_enabled_file: Path = field(init=False)
    applying_import_dir: Path = field(init=False)
    plugins_dir: Path = field(init=False)  # 本地 UI 插件目录（D229）
    themes_dir: Path = field(init=False)  # 用户材质包（D310）
    plugin_data_dir: Path = field(init=False)  # 插件后端数据，按插件 ID 隔离

    def __post_init__(self) -> None:
        _require_absolute(self.home, "调用方")
        config_dir = self.home / "config"
        data_dir = self.home / "data"
        derived = {
            "config_dir": config_dir,
            "runtime_config_file": config_dir / "aureus.toml",
            "models_config_file": config_dir / "models.toml",
            "identity_file": config_dir / "identity.toml",
            "web_password_file": config_dir / "web_password.argon2",
            "env_file": self.home / ".env",
            "vault_file": self.home / "secrets.vault",
            "master_key_file": self.home / "secrets.key",
            "data_dir": data_dir,
            "database_file": data_dir / "aureus.db",
            "experiments_dir": data_dir / "experiments",
            "halt_file": data_dir / "halt.json",
            "log_dir": data_dir / "logs",
            "diary_dir": data_dir / "diary",
            "memory_dir": data_dir / "memory",
            "skills_dir": data_dir / "skills",
            "chat_assets_dir": data_dir / "chat_assets",
            "inbox_media_dir": data_dir / "media" / "inbox",
            "avatar_dir": data_dir / "avatar",
            "snapshots_dir": data_dir / "snapshots",
            "transfers_dir": data_dir / "transfers",
            "pending_import_dir": data_dir / ".pending-import",
            "snowluma_enabled_file": self.home / "snowluma.enabled",
            "applying_import_dir": data_dir / ".applying-import",
            "plugins_dir": self.home / "plugins",
            "themes_dir": self.home / "themes",
            "plugin_data_dir": self.home / "plugin-data",
        }
        # 语法：frozen=True 的类不能直接给属性赋值，这里用 object.__setattr__ 填一次，
        # 填完之后就再也改不了。
        for name, value in derived.items():
            object.__setattr__(self, name, value)

    def ensure_directories(self) -> None:
        """创建所有约定好的文件夹（已存在的跳过）。只建文件夹，不创建任何文件。

        Raises:
            HomePathError: 数据根目录的位置上已经有一个文件。
        """
        if self.home.exists() and not self.home.is_dir():
            raise HomePathError(f"数据根目录 {self.home} 已经存在，但它是一个文件，不是文件夹。")
        folders = (
            self.config_dir,
            self.log_dir,
            self.diary_dir,
            self.memory_dir,
            self.skills_dir,
            self.inbox_media_dir,
            self.avatar_dir,
            self.snapshots_dir,
            self.themes_dir,
        )
        for folder in folders:
            folder.mkdir(parents=True, exist_ok=True)
