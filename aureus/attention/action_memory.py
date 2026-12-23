"""Keep trusted, settled outcomes separate from tool requests and private audit prose."""

from dataclasses import dataclass
from sqlite3 import Connection
from typing import Any, Literal

from aureus.attention.focus_memory import FocusMemory
from aureus.timeline import TimelineRecord
from aureus.timeline.database import AfterInsert
from aureus.timeline.focus_memory import FocusMemoryStore

type OutcomeState = Literal["confirmed", "unconfirmed", "failed", "blocked", "answered", "expired"]


@dataclass(frozen=True, slots=True)
class ActionReceipt:
    """The owner determines status from the operation, never from localized text."""

    action: str
    status: OutcomeState
    text: str
    target: str
    account_id: str = ""
    observation_id: int | None = None

    def metadata(self, focus: FocusMemory | None) -> dict[str, Any]:
        """Freeze eligibility at settlement, including when short-term recording is off."""
        data = {
            "version": 1,
            "action": self.action,
            "status": self.status,
            "text": self.text,
            "account_id": self.account_id,
            "target": self.target,
            "observation_id": self.observation_id,
        }
        lived = (
            focus is not None
            and focus.record_lived_episodes
            and self.status == "confirmed"
            and self.action
            in {"like", "unlike", "post", "delete", "comment", "agenda_done", "explore"}
        )
        return {"action_memory": data, **({"lived_episode": 1} if lived else {})}


def admit_action(focus: FocusMemory | None, label: str) -> AfterInsert | None:
    """Freeze the clear generation before handing the result to the writer."""
    if focus is None or not focus.remember_action_outcomes:
        return None
    return admit_to_store(focus.store, label)


def admit_to_store(store: FocusMemoryStore, label: str) -> AfterInsert:
    """Link the committed action without revisiting its old source after a clear."""
    generation = store.generation

    def add(connection: Connection, records: list[TimelineRecord]) -> None:
        [record] = records
        store.add_items_in_transaction(
            connection,
            [(record.id, "行动结果")],
            source="rule",
            scope_label=label,
            now=record.timestamp,
            generation=generation,
            seen_ids=[record.id],
        )

    return add
