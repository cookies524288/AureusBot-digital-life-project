"""身份子系统：用户在网页上改设定，写回 identity.toml（路线图 1.10，D63 第 1、2 条）。

D455 stages grants and versions before replacing the file. A failed database commit
restores the original bytes. The runtime adopts the new identity only after commit.
"""

import sqlite3
from collections.abc import Mapping, MutableMapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import tomlkit
from pydantic import ValidationError
from tomlkit.exceptions import TOMLKitError
from tomlkit.toml_document import TOMLDocument

from aureus.common import apply_toml_edit
from aureus.common.toml_edit import replace_bytes

from .history import IdentityHistory, IdentityLayer
from .models import Facts, Identity, PersonaLocks, User
from .service import IdentityError, IdentityValidationError

# 用文字存放的四层人设；身份事实另有 facts 和 user 两张表。
TEXT_LAYERS = (
    IdentityLayer.IMMUTABLE,
    IdentityLayer.MUTABLE,
    IdentityLayer.BEHAVIOR_STYLE,
    IdentityLayer.EXPRESSION_STYLE,
)
_LOCKABLE_LAYERS = ("mutable", "behavior_style", "expression_style")


class OwnerDirectory(Protocol):
    """Directory-owned operations used by the profile editor."""

    def sync_user(
        self,
        conn: sqlite3.Connection,
        name: str,
        accounts: Sequence[tuple[str, str]],
        *,
        revoke: Sequence[tuple[str, str]],
    ) -> object:
        """Check ownership and update the directory on this connection."""
        ...

    def owner_grants(self) -> list[dict[str, str]]:
        """Return all grants for the owner's settings view."""
        ...


class IdentityEditError(IdentityError):
    """这次修改没有做成。消息是中文，不回显填进去的内容。"""


@dataclass(frozen=True)
class IdentityEdit:
    """一次修改请求：哪些层要改成什么。没写的部分保持原样。"""

    text: Mapping[IdentityLayer, str] = field(default_factory=dict)  # 四层文字人设
    facts: Facts | None = None  # 身份事实：名字、昵称、性别、生日
    user: User | None = None  # 用户的称呼和账号，和身份事实记在同一层
    locks: PersonaLocks | None = None  # 三层的锁定开关
    expected_locks: PersonaLocks | None = None
    restore_lock: IdentityLayer | None = None
    revoke_accounts: tuple[tuple[str, str], ...] = ()
    expected_accounts: tuple[tuple[str, str], ...] | None = None

    def requires_password(self) -> bool:
        """改的是底线（身份事实、不变人格）吗？是的话，调用方要先让用户再输一次密码。"""
        return (
            self.facts is not None
            or self.user is not None
            or IdentityLayer.IMMUTABLE in self.text
            or bool(self.revoke_accounts)
        )


@dataclass(frozen=True)
class IdentityEditResult:
    """一次修改的结果。"""

    identity: Identity  # 此刻生效的身份
    changed_layers: tuple[IdentityLayer, ...]  # 内容真的变了的层；锁定开关不记版本，不在其中
    up_to_version_id: int  # 记到了哪个版本；时间线记录里写它，醒来时就不会重复通知
    locks_changed: bool = False


class IdentityEditor:
    """把用户的修改写回 identity.toml，并记进版本历史。"""

    def __init__(
        self, path: Path, history: IdentityHistory, *, people: OwnerDirectory | None = None
    ) -> None:
        self.people = people
        self._path = path
        self._history = history

    def apply(self, edit: IdentityEdit) -> IdentityEditResult:
        """Publish an edit only after validating ownership and staging its versions."""
        if edit.revoke_accounts and (self.people is None or edit.user is None):
            raise IdentityEditError("撤销账号授权需要同时提交手动账号列表。")

        previous_locks = None

        def update(document: TOMLDocument) -> None:
            nonlocal previous_locks
            if edit.locks is not None or edit.restore_lock is not None:
                try:
                    previous_locks = PersonaLocks.model_validate(
                        _table(document, "persona").get("locks", {})
                    )
                except ValidationError as error:
                    raise IdentityValidationError(error) from error
                if (
                    edit.restore_lock is not None
                    and edit.restore_lock.value in _LOCKABLE_LAYERS
                    and edit.expected_locks is not None
                    and getattr(previous_locks, edit.restore_lock.value)
                    != getattr(edit.expected_locks, edit.restore_lock.value)
                ):
                    raise IdentityEditError("锁定状态已经变更，请刷新人设后重新核对。")
            if edit.expected_accounts is not None:
                current = _table(document, "user").get("accounts", [])
                if (
                    tuple((item["platform"], item["id"]) for item in current)
                    != edit.expected_accounts
                ):
                    raise IdentityEditError("手动账号列表已经变更，请刷新人设后重新核对。")
            try:
                _apply_to_document(document, edit)
            except (TOMLKitError, TypeError, ValueError) as error:
                raise IdentityEditError("这次修改里有写不进 TOML 的内容，没有改动。") from error

        def validate(raw: dict[str, Any]) -> IdentityEditResult:
            try:
                identity = Identity.model_validate(raw)
            except ValidationError as error:
                raise IdentityValidationError(error) from error
            if not identity.persona.immutable.strip():
                raise IdentityEditError("不变人格不能是空的。")
            if self.people is not None:
                user = identity.user
                self.people.sync_user(
                    conn,
                    user.name,
                    [(a.platform, a.id) for a in user.accounts],
                    revoke=edit.revoke_accounts,
                )
            effective = self._history.stage_file(conn, identity, edited=edit.text.keys())
            changes = self._history.user_changes_after(before, connection=conn)
            layers = tuple(dict.fromkeys(change.layer for change in changes))
            up_to = changes[-1].id if changes else before
            return IdentityEditResult(
                effective,
                layers,
                up_to,
                locks_changed=previous_locks is not None
                and previous_locks != effective.persona.locks,
            )

        rollback: bytes | None = None
        try:
            with self._history.edit_transaction() as conn:
                try:
                    original = self._path.read_bytes()
                    before = self._latest_version_id()
                    result = apply_toml_edit(self._path, update, validate)
                except OSError as error:
                    raise IdentityEditError(f"读不了或写不进 {self._path}：{error}") from error
                except (UnicodeDecodeError, TOMLKitError) as error:
                    raise IdentityEditError(f"{self._path} 不是合法的 TOML，没有改动。") from error
                rollback = original
            return result
        except BaseException:
            if rollback is not None:
                replace_bytes(self._path, rollback)
            raise

    def _latest_version_id(self) -> int:
        latest = self._history.versions(None, limit=1)
        return latest[0].id if latest else 0


def _table(document: Any, name: str) -> Any:
    table = document.get(name)
    if table is None:
        raise IdentityEditError(f"identity.toml 里没有 [{name}] 一节，没有改动。")
    return table


def _apply_to_document(document: Any, edit: IdentityEdit) -> None:
    """把修改请求落到 TOML 文档上；只动涉及的键。"""
    if edit.text or edit.locks is not None or edit.restore_lock is not None:
        persona = _table(document, "persona")
        for layer, content in edit.text.items():
            if layer not in TEXT_LAYERS:
                raise IdentityEditError(f"{layer.describe()}不是文字人设，不能这样改。")
            # 和模板一样写成三引号多行字符串；首尾空白不算内容（见 history.file_contents）。
            persona[layer.value] = tomlkit.string(content.strip() + "\n", multiline=True)
        if edit.locks is not None:
            _apply_locks(persona, edit.locks, edit.expected_locks)
        if edit.restore_lock is not None:
            name = edit.restore_lock.value
            if name not in _LOCKABLE_LAYERS:
                raise IdentityEditError("这一层没有可恢复的锁定开关。")
            table = persona.get("locks")
            if isinstance(table, MutableMapping):
                table.pop(name, None)
    if edit.facts is not None:
        facts = _table(document, "facts")
        facts["name"] = edit.facts.name
        facts["alias_names"] = list(edit.facts.alias_names)
        if "gender" in edit.facts.model_fields_set:
            facts["gender"] = edit.facts.gender
        facts["birthday"] = edit.facts.birthday
    if edit.user is not None:
        user = _table(document, "user")
        user["name"] = edit.user.name
        user["accounts"] = _accounts_array(edit.user)


def _apply_locks(persona: Any, locks: PersonaLocks, expected: PersonaLocks | None) -> None:
    table = persona.get("locks")
    try:
        current = PersonaLocks.model_validate(table if table is not None else {})
    except ValidationError as error:
        raise IdentityValidationError(error) from error
    for name in _LOCKABLE_LAYERS:
        value = getattr(locks, name)
        if expected is not None and value == getattr(expected, name):
            continue
        if value != getattr(current, name):
            if table is None:
                table = tomlkit.table()
                persona["locks"] = table
            table[name] = value


def _accounts_array(user: User) -> Any:
    """账号写成一行一个的内联表，和模板里的写法一致。"""
    accounts = tomlkit.array()
    accounts.multiline(True)
    for account in user.accounts:
        entry = tomlkit.inline_table()
        entry["platform"] = account.platform
        entry["id"] = account.id
        accounts.append(entry)
    return accounts
