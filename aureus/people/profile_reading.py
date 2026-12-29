"""Read platform profiles and linked recall groups from one directory snapshot."""

import json
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import datetime

from pydantic import JsonValue

from aureus.people import profile_refresh
from aureus.people.history import (
    _EDITABLE_PROFILE,
    HistoricalEntry,
    HistoricalKind,
    PersonPlatformProfile,
    PersonRecallGroup,
    _entry,
    _profile_candidates,
    _profile_revision,
    _ProfileCandidate,
    _unique_platform,
    profile_platform,
)
from aureus.people.profile_refresh import RefreshVisible


def platform_profiles(
    conn: sqlite3.Connection,
    person_ids: Sequence[int],
    now: float,
    *,
    use_local_aliases: bool,
    use_local_content: bool,
    refresh_visible: RefreshVisible | None = None,
) -> tuple[PersonPlatformProfile, ...]:
    """Project authorized profiles by platform without exposing evidence."""
    groups: dict[str, list[_ProfileCandidate]] = {}
    result: list[_ProfileCandidate] = []
    for person_id in person_ids:
        for candidate in _profile_candidates(
            conn,
            person_id,
            now,
            use_local_aliases=use_local_aliases,
            use_local_content=use_local_content,
        ):
            platform = candidate.view.platform
            if platform is None:
                result.append(candidate)
            else:
                groups.setdefault(platform, []).append(candidate)
    for candidates in groups.values():
        body = max(
            candidates,
            key=lambda item: (
                item.view.summary is not None,
                item.manual_summary,
                _profile_revision(item.revision),
            ),
        )
        names = max(
            candidates, key=lambda item: (item.manual_aliases, _profile_revision(item.revision))
        )
        result.append(replace(body, view=replace(body.view, aliases=names.view.aliases)))
    result.sort(key=lambda item: _profile_revision(item.revision), reverse=True)
    active = profile_refresh.active_summaries(conn, person_ids, visible=refresh_visible)
    # active_summaries orders versions by newest timestamp then highest version id.
    # Resolve at the platform boundary before building either cards or conversation history.
    platforms = {pid: _unique_platform(conn, pid) for pid in active}
    chosen = {}
    for pid, platform in platforms.items():
        if platform:
            chosen.setdefault(platform, pid)
    views: list[PersonPlatformProfile] = []
    handled: set[str] = set()
    for item in result:
        view = item.view
        platform = view.platform
        if platform is not None:
            handled.add(platform)
        owner = chosen.get(platform, view.owner_person_id) if platform else view.owner_person_id
        refresh = active.get(owner)
        if (
            refresh is not None
            and not item.manual_summary
            and (platforms[owner] is None or platforms[owner] == platform)
        ):
            view = replace(view, summary=refresh.summary, owner_person_id=owner)
            if platforms[owner] is None:
                active.pop(owner)
        if view.summary or view.aliases:
            views.append(view)
    for pid, refresh in active.items():
        platform = platforms[pid]
        if platform and (platform in handled or chosen[platform] != pid):
            continue
        views.append(
            PersonPlatformProfile(
                platform,
                refresh.summary,
                (),
                -refresh.version_id,
                pid,
                refresh.version_id,
                datetime.fromisoformat(refresh.recorded_at).timestamp(),
            )
        )
    return tuple(views)


def _profile_text(value: JsonValue) -> str:
    if value is None:
        return ""
    return (
        value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    )


def _join_profile_values(values: Iterable[str]) -> str:
    return "／".join(dict.fromkeys(value.strip() for value in values if value.strip()))


def _linked_profile_info(
    conn: sqlite3.Connection, person_id: int, person_ids: tuple[int, ...]
) -> list[tuple[str | None, HistoricalEntry]]:
    placeholders = ",".join("?" for _ in person_ids)
    rows = conn.execute(
        f"""SELECT history.* FROM people_history history
            WHERE history.person_id IN ({placeholders}) AND {_EDITABLE_PROFILE}
                AND history.kind IN ('person_info', 'person_state')""",
        person_ids,
    )
    owner_platforms = {owner: _unique_platform(conn, owner) for owner in person_ids}
    latest: dict[tuple[int, str, HistoricalKind], HistoricalEntry] = {}
    unknown: list[tuple[str | None, HistoricalEntry]] = []
    for entry in map(_entry, rows):
        owner = entry.person_id
        if owner is None:
            continue
        platform = profile_platform(entry, owner_platforms[owner])
        if platform is None:
            unknown.append((None, entry))
            continue
        key = (owner, platform, entry.record.kind)
        previous = latest.get(key)
        if previous is None or _profile_revision(entry) > _profile_revision(previous):
            latest[key] = entry
    return sorted(
        [*unknown, *((platform, entry) for (_, platform, _), entry in latest.items())],
        key=lambda item: (item[1].person_id == person_id, _profile_revision(item[1])),
        reverse=True,
    )


def _recall_profiles(
    profiles: tuple[PersonPlatformProfile, ...],
    info: Sequence[tuple[str | None, HistoricalEntry]],
) -> tuple[PersonPlatformProfile, ...]:
    known = {profile.platform: profile for profile in profiles if profile.platform is not None}
    unknown = [profile for profile in profiles if profile.platform is None]
    details: dict[str, list[PersonPlatformProfile]] = {}
    for platform, entry in info:
        impression, points = (
            entry.record.impression or "",
            _profile_text(entry.record.memory_points),
        )
        if not (impression or points) or entry.person_id is None:
            continue
        material = PersonPlatformProfile(
            platform,
            None,
            (),
            entry.id,
            entry.person_id,
            entry.record.profile_version,
            None,
            impression,
            points,
        )
        if platform is None:
            unknown.append(material)
        else:
            details.setdefault(platform, []).append(material)
    for platform, entries in details.items():
        original = known.get(platform, entries[0])
        known[platform] = replace(
            original,
            impression=_join_profile_values(item.impression for item in entries),
            memory_points=_join_profile_values(item.memory_points for item in entries),
        )
    return (*known.values(), *unknown)


def recall_group(
    conn: sqlite3.Connection,
    person_id: int,
    person_ids: tuple[int, ...],
    limit: int,
    now: float,
    *,
    current_platform: str | None,
    use_local_aliases: bool,
    use_local_content: bool,
    refresh_visible: RefreshVisible | None = None,
) -> PersonRecallGroup:
    """Gather effective profiles and resolved relationship records for linked people."""
    if limit == 0:
        return PersonRecallGroup(person_ids, {}, (), ())
    profiles = platform_profiles(
        conn,
        person_ids,
        now,
        use_local_aliases=use_local_aliases,
        use_local_content=use_local_content,
        refresh_visible=refresh_visible,
    )
    info = _linked_profile_info(conn, person_id, person_ids)
    common = {
        field: _join_profile_values(
            _profile_text(getattr(entry.record, field)) for _, entry in info
        )
        for field in ("name", "nickname", "known_since", "relationship_state")
    }
    ordered = sorted(profiles, key=lambda item: item.owner_person_id != person_id)
    common["aliases"] = _join_profile_values(
        alias for profile in ordered for alias in profile.aliases
    )
    material = sorted(
        _recall_profiles(profiles, info),
        key=lambda profile: current_platform is None or profile.platform != current_platform,
    )
    remaining = max(0, limit - len(material)) if limit > 0 else -1
    placeholders = ",".join("?" for _ in person_ids)
    others = conn.execute(
        f"""WITH candidates AS (
                SELECT id, row_number() OVER (
                    PARTITION BY kind, source_key
                    ORDER BY (person_id = ? OR other_person_id = ?) DESC, id DESC
                ) AS duplicate
                FROM people_history
                WHERE (person_id IN ({placeholders}) OR other_person_id IN ({placeholders}))
                    AND pending_reason IS NULL AND NOT bundle_disabled
                    AND kind IN ('relation_edge', 'events', 'thread_item')
            )
            SELECT people_history.* FROM candidates JOIN people_history USING (id)
            WHERE duplicate = 1 ORDER BY id DESC LIMIT ?""",
        (person_id, person_id, *person_ids, *person_ids, remaining),
    )
    return PersonRecallGroup(person_ids, common, tuple(material), tuple(map(_entry, others)))
