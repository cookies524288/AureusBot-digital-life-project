"""Resolve profile edit targets, preview local changes and apply or undo them."""

import json
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from uuid import uuid4

from pydantic import JsonValue

from aureus.people import profile_aliases, profile_maintenance, profile_refresh
from aureus.people.history import (
    _EDITABLE_PROFILE,
    HistoricalKind,
    _base_profile,
    _evidence_choices,
    _latest_profiles,
)
from aureus.people.profile_maintenance import ProfileChangedError, ProfileEdit, ProfileSource
from aureus.people.profile_refresh import RefreshVisible


@dataclass(frozen=True)
class ProfileTarget:
    """Current authorized profile source and its effective values."""

    key: tuple[str, str]
    version: str
    edit: ProfileEdit
    summary: str | None
    aliases: list[str]
    evidence: list[JsonValue]
    anchor: int | None


def _profile_target(
    conn: sqlite3.Connection,
    source: ProfileSource,
    now: datetime,
) -> ProfileTarget | None:
    row = conn.execute(
        f"""SELECT history.person_id, json_extract(record, '$.subject_key') AS person_key
            FROM people_history history WHERE instance=? AND kind=? AND source_key=?
            AND {_EDITABLE_PROFILE} AND kind IN ('person_profile_snapshots',
                'person_profile_overrides', 'person_profile_alias_overrides')""",
        (source.instance, source.kind, source.source_key),
    ).fetchone()
    if row is None:
        return None
    person_id = row["person_id"]
    key = source.instance, row["person_key"]
    group = _latest_profiles(conn, person_id)[key]
    primary, _, original_aliases = _base_profile(group, now.timestamp())
    original = primary.record if primary is not None else None
    evidence = original.evidence if original is not None else None
    choices = _evidence_choices(evidence)
    summary, positions, anchor = profile_maintenance.content(conn, key)
    current_anchor = primary.id if primary is not None else None
    aliases = profile_aliases.for_person(conn, person_id).get(key)
    edit = ProfileEdit(summary=summary, aliases=aliases, evidence=positions, anchor=anchor)
    # Exclude plan rows so undo can restore the previous effective version.
    version = sha256(
        json.dumps(
            [person_id, [item.id for item in group.values()], current_anchor, edit.model_dump()],
            sort_keys=True,
        ).encode()
    ).hexdigest()
    return ProfileTarget(
        key,
        version,
        edit,
        original.summary if original else None,
        original_aliases,
        choices,
        current_anchor,
    )


def _profile_view(target: ProfileTarget, edit: ProfileEdit) -> dict[str, object]:
    anchored = edit.anchor == target.anchor
    return {
        "summary": edit.summary if anchored and edit.summary is not None else target.summary,
        "aliases": edit.aliases if edit.aliases is not None else target.aliases,
        "evidence": (
            list(range(len(target.evidence)))
            if edit.evidence is None
            else edit.evidence
            if anchored
            else []
        ),
    }


def visible_profile_sections(
    conn: sqlite3.Connection,
    person_id: int,
    now: datetime,
    refresh_visible: RefreshVisible | None = None,
) -> list[str]:
    """Read effective summaries using the same source checks as profile edits."""
    return visible_profile_sections_many(conn, (person_id,), now, refresh_visible)[person_id]


def visible_profile_sections_many(
    conn: sqlite3.Connection,
    person_ids: Sequence[int],
    now: datetime,
    refresh_visible: RefreshVisible | None = None,
    *,
    use_local_content: bool = True,
) -> dict[int, list[str]]:
    """Read all requested summaries in one snapshot (D359)."""
    if not person_ids:
        return {}
    conn.execute("BEGIN")
    return {
        person_id: _visible_profile_sections(
            conn, person_id, now, refresh_visible, use_local_content
        )
        for person_id in person_ids
    }


def _visible_profile_sections(
    conn: sqlite3.Connection,
    person_id: int,
    now: datetime,
    refresh_visible: RefreshVisible | None,
    use_local_content: bool,
) -> list[str]:
    result: list[str] = []
    manual: list[str] = []
    for group in _latest_profiles(conn, person_id).values():
        record = next(iter(group.values())).record
        source = ProfileSource(record.instance, record.kind, record.source_key)
        target = _profile_target(conn, source, now)
        if target:
            summary = (
                _profile_view(target, target.edit)["summary"]
                if use_local_content
                else target.summary
            )
            if isinstance(summary, str) and summary:
                result.append(summary)
                primary, _, _ = _base_profile(group, now.timestamp())
                if primary and (
                    primary.record.kind is HistoricalKind.PROFILE_OVERRIDE
                    or (
                        use_local_content
                        and target.edit.anchor == primary.id
                        and target.edit.summary is not None
                    )
                ):
                    manual.append(summary)
    refresh = profile_refresh.active_profile(conn, person_id, visible=refresh_visible)
    return (manual or [refresh.summary]) if refresh else result


def profile_details(
    conn: sqlite3.Connection,
    source: ProfileSource,
    now: datetime,
    active: Callable[[], bool],
) -> dict[str, object] | None:
    """Return the effective profile and identify the latest reversible edit."""
    with conn:
        conn.execute("BEGIN")
        target = _profile_target(conn, source, now)
        if target is None or not active():
            return None
        latest = profile_maintenance.latest_applied(conn, target.key)
        rows = conn.execute(
            """SELECT id, applied_at, undone_at, applied_version FROM people_profile_plans
               WHERE instance=? AND person_key=? AND applied_at IS NOT NULL
               ORDER BY applied_at DESC, rowid DESC LIMIT 20""",
            target.key,
        )
        return {
            "choices": target.evidence,
            "effective": _profile_view(target, target.edit),
            # Omit stale edits so a client cannot attach them to a newer snapshot.
            "edit": (
                target.edit
                if target.edit.anchor == target.anchor
                else target.edit.model_copy(update={"summary": None, "evidence": None})
            ).model_dump(exclude={"anchor"}),
            "history": [
                dict(
                    id=row["id"],
                    applied_at=row["applied_at"],
                    undone_at=row["undone_at"],
                    can_undo=row["id"] == latest and row["applied_version"] == target.version,
                )
                for row in rows
            ],
        }


def preview_profile(
    conn: sqlite3.Connection,
    source: ProfileSource,
    edit: ProfileEdit,
    now: datetime,
    active: Callable[[], bool],
) -> dict[str, object] | None:
    """Preview a change against one authorized source and its evidence positions."""
    with conn:
        target = _profile_target(conn, source, now)
        if target is None or not active():
            return None
        if edit.evidence is not None and (
            len(set(edit.evidence)) != len(edit.evidence)
            or any(not 0 <= point < len(target.evidence) for point in edit.evidence)
        ):
            raise ValueError("只能选择本组当前已有的证据位置。")
        summary = edit.summary.strip() if edit.summary is not None else None
        if summary == "":
            raise ValueError("画像正文不能只包含空白。")
        if (summary is not None or edit.evidence is not None) and target.anchor is None:
            raise ProfileChangedError("原画像已失效，不能检修正文或证据。")
        aliases = (
            profile_aliases.normalize_aliases(edit.aliases) if edit.aliases is not None else None
        )
        proposed = ProfileEdit(
            summary=summary,
            aliases=aliases,
            evidence=edit.evidence,
            anchor=target.anchor if summary is not None or edit.evidence is not None else None,
        )
        if proposed == target.edit:
            raise ProfileChangedError("没有需要保存的画像变化。")
        plan_id = uuid4().hex
        conn.execute(
            "DELETE FROM people_profile_plans WHERE applied_at IS NULL AND created_at < ?",
            (profile_maintenance.expired_before(now).isoformat(),),
        )
        conn.execute(
            """INSERT INTO people_profile_plans
               (id, instance, kind, source_key, person_key, created_at, expected, previous,
                proposed)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                plan_id,
                source.instance,
                source.kind,
                source.source_key,
                target.key[1],
                now.isoformat(),
                target.version,
                target.edit.model_dump_json(),
                proposed.model_dump_json(),
            ),
        )
        return {
            "plan_id": plan_id,
            "version": target.version,
            "choices": target.evidence,
            "before": _profile_view(target, target.edit),
            "after": _profile_view(target, proposed),
        }


def change_profile(
    conn: sqlite3.Connection,
    identifier: str,
    now: datetime,
    active: Callable[[], bool],
    *,
    undo: bool,
) -> bool:
    """Recheck account binding, source and version in the apply or undo transaction."""
    with conn:
        row = conn.execute(
            "SELECT * FROM people_profile_plans WHERE id=?", (identifier,)
        ).fetchone()
        if row is None or not active():
            return False
        source = ProfileSource(row["instance"], row["kind"], row["source_key"])
        target = _profile_target(conn, source, now)
        if target is None:
            return False
        latest = profile_maintenance.latest_applied(conn, target.key) if undo else None
        expected = profile_maintenance.expected_version(row, now, undo=undo, latest=latest)
        if expected != target.version:
            raise ProfileChangedError("原件或版本已变化，请重新预览。")
        edit = ProfileEdit.model_validate_json(row["previous" if undo else "proposed"])
        profile_maintenance.write_content(conn, target.key, edit)
        profile_aliases.write(conn, target.key, edit.aliases)
        stamp = "undone_at" if undo else "applied_at"
        conn.execute(
            f"UPDATE people_profile_plans SET {stamp}=? WHERE id=?", (now.isoformat(), identifier)
        )
        current = _profile_target(conn, source, now)
        if current is None or not active():
            raise ProfileChangedError("当前权限已变化，未保存更改。")
        if not undo:
            conn.execute(
                "UPDATE people_profile_plans SET applied_version=? WHERE id=?",
                (current.version, identifier),
            )
        profile_maintenance.invalidate_plans(conn, target.key)
        return True
