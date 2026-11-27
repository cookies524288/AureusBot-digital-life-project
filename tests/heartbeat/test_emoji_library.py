"""表情审批、登记与候选用同一份真实目录状态。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

from PIL import Image

from aureus.common import ManualClock
from aureus.memory.emoji import EmojiReviewResult, EmojiStore


def _store(root: Path, limit: int = 200, auto_register: bool = True) -> EmojiStore:
    store = EmojiStore(
        root / "memory.db",
        root,
        ManualClock(datetime(2026, 1, 1, tzinfo=UTC)),
        registration_limit=limit,
        review_auto_register=auto_register,
    )
    store.open()
    return store


def _upload(store: EmojiStore, number: int, registered: bool = False) -> str:
    with Image.new("RGB", (1, 1), (number, 0, 0)) as image, BytesIO() as data:
        image.save(data, "PNG")
        return store.upload(
            data.getvalue(),
            registration_description="共同描述",
            tags=("共同标签",),
            is_registered=registered,
        )[0]


def test_many_approved_but_unregistered_are_not_sendable(tmp_path: Path) -> None:
    store = _store(tmp_path, limit=1)
    digests = [_upload(store, number) for number in range(5)]
    with ThreadPoolExecutor() as workers:
        results = list(
            workers.map(lambda digest: store.review_catalog(digest, "approved"), digests)
        )
    [candidate] = store.candidates()
    for digest, result in zip(digests, results, strict=True):
        assert result == EmojiReviewResult(
            "approved",
            digest == candidate.digest,
            None if digest == candidate.digest else "capacity_full",
        )
        assert (store.read_sendable(digest) is not None) == (digest == candidate.digest)


def test_review_approved_auto_registers_when_slot_available(tmp_path: Path) -> None:
    store = _store(tmp_path)
    digest = _upload(store, 0)
    assert store.review_catalog(digest, "approved") == EmojiReviewResult("approved", True)
    assert store.candidates()[0].digest == digest
    assert store.review_catalog(digest, "rejected") == EmojiReviewResult("rejected", True)
    assert not store.candidates() and store.is_registered(digest)


def test_disabled_auto_registration_preserves_approval(tmp_path: Path) -> None:
    store = _store(tmp_path, auto_register=False)
    digest = _upload(store, 0)
    assert store.review_catalog(digest, "approved") == EmojiReviewResult(
        "approved", False, "auto_register_disabled"
    )
    assert not store.candidates()


def test_candidates_do_not_collapse_on_shared_tags(tmp_path: Path) -> None:
    store = _store(tmp_path)
    digests = {_upload(store, number, True) for number in range(100)}
    assert {record.digest for record in store.candidates()} == digests
    assert store.candidate_count() == 100
