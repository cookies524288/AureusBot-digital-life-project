"""D401. Reading saved pictures does not require an embedding call."""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from aureus.common import ManualClock
from aureus.common.sqlite import write_transaction
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_store import InboxImageNote, InboxMessage, InboxStore
from aureus.heartbeat.perception import MediaReference, MessageRoute, Perception, TrustLevel
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import VisibilityScope
from aureus.web.resource_api import ResourceStores, register_resource_routes

PICTURES = "/api/resources/pictures"
IMAGES = "/api/resources/images"


async def _no_embedding(request: OrganRequest) -> OrganResponse:
    raise AssertionError("Browsing must not invoke an embedding model")


async def _require_session(request: Request) -> str:
    if request.cookies.get("session") != "fixture":
        raise HTTPException(401)
    return "fixture"


class Gallery:
    def __init__(self, root: Path) -> None:
        self.path = root / "gallery.sqlite"
        self.clock = ManualClock(datetime(2026, 12, 17, tzinfo=UTC))
        self.inbox = InboxStore(self.path, self.clock)
        self.archive = InboxMediaArchive(
            self.path, root / "media", self.clock, max_bytes=128, total_bytes=256, retention_days=1
        )
        self.enabled = False
        self.images = InboxImageIndex(
            self.path, _no_embedding, lambda: self.enabled, clock=self.clock
        )

    def receive(
        self,
        name: str,
        *attachments: MediaReference,
        account: str = "account",
        visibility: VisibilityScope = VisibilityScope.USER_ONLY,
    ) -> InboxMessage:
        row = self.inbox.add(
            Perception(
                "qq",
                "other",
                "unrelated message text",
                visibility,
                TrustLevel.VERIFIED_USER,
                route=MessageRoute(account, "private", "other", name),
                attachments=attachments,
            ),
            conversation_name="合成会话",
        )
        assert row is not None
        for attachment in attachments:
            self.archive.save(row, attachment, b"\x89PNG\r\n\x1a\n" + bytes(8), "image/png")
        return row


@pytest.fixture
def gallery(tmp_path: Path) -> Gallery:
    return Gallery(tmp_path)


@pytest.fixture
def client(gallery: Gallery) -> Iterator[TestClient]:
    app = FastAPI()
    register_resource_routes(
        app, _require_session, ResourceStores(images=gallery.images, database=gallery.path)
    )
    with TestClient(app) as client:
        assert client.get(PICTURES).status_code == 401
        client.cookies.set("session", "fixture")
        yield client


def test_unindexed_archives_keep_their_own_position_and_caption(
    gallery: Gallery, client: TestClient
) -> None:
    first = MediaReference("image", "alpha-1")
    second = MediaReference("image", "beta-2")
    row = gallery.receive("one", first, second)
    assert gallery.inbox.save_image_note(
        row.id, row.perception, 1, InboxImageNote("vlm", "冰海 Sun")
    )
    assert gallery.inbox.save_image_note(row.id, row.perception, 0, InboxImageNote("vlm", "春日"))
    assert client.get(PICTURES, params={"q": "合成会话"}).json()["total"] == 2
    for search in ("冰海", "sun", "BETA-2"):
        page = client.get(PICTURES, params={"q": search, "availability": "archived"}).json()
        assert page["total"] == 1 and page["next_offset"] is None
        [picture] = page["items"]
        assert picture["text"] == "冰海 Sun"
        assert picture["conversation"] == "合成会话" and picture["digest"]
        assert (picture["message_id"], picture["position"]) == (row.id, 1)
        assert picture["id"] is None and picture["index_status"] == "disabled"
    assert client.get(PICTURES, params={"q": "unrelated"}).json()["total"] == 0
    assert client.get(IMAGES).json()["total"] == 0
    gallery.enabled = True
    pages = [
        client.get(PICTURES, params={"limit": 1, "offset": offset}).json() for offset in range(2)
    ]
    assert [page["next_offset"] for page in pages] == [1, None]
    assert {page["items"][0]["position"] for page in pages} == {0, 1}
    assert all(page["items"][0]["index_status"] == "missing" for page in pages)
    gallery.images._mark_retry(row.id, first.file_id, "synthetic reason", gallery.clock.now())
    retry = client.get(PICTURES, params={"q": "春日"}).json()["items"][0]
    assert retry["index_status"] == "retry" and "synthetic reason" not in str(retry)
    gallery.images._save(row.id, second.file_id, "fixture", (1.0,))
    indexed = client.get(PICTURES, params={"q": "冰海"}).json()
    assert indexed["total"] == 1
    assert indexed["items"][0]["id"] == 1 and indexed["items"][0]["index_status"] == "ready"
    assert client.get(PICTURES).json()["total"] == 2


def test_picture_search_keeps_each_candidates_origin_even_at_maximum_similarity(
    gallery: Gallery, client: TestClient
) -> None:
    gallery.enabled = True
    image = MediaReference("image", "query")
    query = gallery.receive("query", image)
    gallery.images._save(query.id, image.file_id, "fixture", (1.0,))
    expected = {}
    for tag, origin in (("vlm", "legacy"), ("vlm_direct", "direct"), ("vlm_exact", "exact")):
        row = gallery.receive(tag, MediaReference("image", tag))
        caption = f"船只 {origin}"
        with write_transaction(gallery.path, operation="test.caption_origin") as db:
            db.execute(
                "UPDATE inbox_messages SET image_notes=json_object('0',json_array(?,?)) WHERE id=?",
                (tag, caption, row.id),
            )
        gallery.images._save(row.id, tag, "fixture", (1.0,))
        expected[row.id] = (caption, origin)
    search = client.get(PICTURES, params={"q": "船只"})
    indexed = client.get(IMAGES)
    query_item = next(item for item in indexed.json()["items"] if item["message_id"] == query.id)
    assert query_item["origin"] is None and query_item["text"] is None
    similar = client.get(IMAGES, params={"similar_to": query_item["id"]})
    for result in (search, indexed, similar):
        assert result.headers["Cache-Control"] == "no-store"
        actual = {
            item["message_id"]: (item["text"], item["origin"])
            for item in result.json()["items"]
            if item["message_id"] != query.id
        }
        assert actual == expected
    assert search.json()["total"] == 3
    assert all(item["score"] == 1.0 for item in similar.json()["items"])


def test_repeated_file_ids_keep_valid_per_position_notes(
    gallery: Gallery, client: TestClient
) -> None:
    picture = MediaReference("image", "BEAR")
    row = gallery.receive("duplicate", picture, picture)
    gallery.images._save(row.id, picture.file_id, "fixture", (1.0,))
    for position, caption in enumerate(("Straße", "ÉTÉ")):
        assert gallery.inbox.save_image_note(
            row.id, row.perception, position, InboxImageNote("vlm", caption)
        )
    for expected, query in enumerate(("STRASSE", "été")):
        [entry] = client.get(PICTURES, params={"q": query}).json()["items"]
        assert entry["position"] == expected and entry["id"] == 1
    with write_transaction(gallery.path, operation="test.notes") as connection:
        connection.execute(
            "UPDATE inbox_messages SET image_notes=? WHERE id=?",
            ('{"0":["vlm","malformed","extra"],"1":["document","malformed"]}', row.id),
        )
    assert client.get(PICTURES, params={"q": "malformed"}).json()["total"] == 0
    assert client.get(PICTURES).json()["total"] == 2


def test_gallery_excludes_stale_hidden_and_catalog_descriptions(
    gallery: Gallery, client: TestClient
) -> None:
    image = MediaReference("image", "visible")
    row = gallery.receive("one", image)
    assert gallery.inbox.save_image_note(
        row.id, row.perception, 0, InboxImageNote("vlm", "caption")
    )
    gallery.receive("hidden", image, visibility=VisibilityScope.PRIVATE)
    emoji = MediaReference("image", "emoji", is_emoji=True)
    catalog = gallery.receive("catalog", emoji)
    assert gallery.inbox.save_image_note(
        catalog.id, catalog.perception, 0, InboxImageNote("emoji_catalog", "secret label")
    )
    gallery.images._save(catalog.id, emoji.file_id, "fixture", (1.0,))
    assert client.get(PICTURES, params={"q": "secret"}).json()["total"] == 0
    assert client.get(PICTURES, params={"availability": "archived"}).json()["total"] == 1
    with write_transaction(gallery.path, operation="test.evict") as connection:
        connection.execute("UPDATE inbox_media_assets SET available=0")
    page = client.get(PICTURES, params={"availability": "reference"}).json()
    assert page["total"] == 2
    assert "secret label" not in str(page)
    with write_transaction(gallery.path, operation="test.change") as connection:
        connection.execute("UPDATE inbox_messages SET attachments='[]' WHERE id=?", (row.id,))
    assert client.get(PICTURES, params={"q": "caption"}).json()["total"] == 0
    assert client.get(PICTURES).json()["total"] == 1
    gallery.inbox.mark_recalled(catalog.conversation, "catalog")
    assert client.get(PICTURES).json()["total"] == 0
    assert client.get(IMAGES, params={"similar_to": 1}).status_code == 404


def test_route_revocation_applies_to_catalog_counts_and_similarity(gallery: Gallery) -> None:
    accounts = {"account", "other account"}
    gallery.images = InboxImageIndex(
        gallery.path,
        _no_embedding,
        lambda: True,
        clock=gallery.clock,
        allows=lambda key: key.account_id in accounts,
    )
    attachment = MediaReference("image", "photo")
    for account in sorted(accounts):
        row = gallery.receive("key", attachment, account=account)
        gallery.images._save(row.id, attachment.file_id, "fixture", (1.0,))
    gallery.receive("other", attachment, account="other account")
    app = FastAPI()
    register_resource_routes(
        app, _require_session, ResourceStores(images=gallery.images, database=gallery.path)
    )
    with TestClient(app, cookies={"session": "fixture"}) as client:
        assert client.get(PICTURES).json()["total"] == 3
        assert len(client.get(IMAGES, params={"similar_to": 1}).json()["items"]) == 1
        accounts.remove("other account")
        for endpoint in (PICTURES, IMAGES):
            result = client.get(endpoint).json()
            assert result["total"] == 1 and result["items"][0]["account_id"] == "account"
        assert client.get(IMAGES, params={"similar_to": 1}).json()["items"] == []
        assert client.get(IMAGES, params={"similar_to": 2}).status_code == 404


def test_changed_embedding_space_preserves_archive_and_explains_stale_id(gallery: Gallery) -> None:
    spaces = ((1, "old"),)
    images = InboxImageIndex(
        gallery.path, _no_embedding, lambda: True, clock=gallery.clock, spaces=lambda: spaces
    )
    row = gallery.receive("one", MediaReference("image", "file-id"))
    images._save(row.id, "file-id", "old", (1.0,))
    app = FastAPI()
    register_resource_routes(
        app, _require_session, ResourceStores(images=images, database=gallery.path)
    )
    with TestClient(app, cookies={"session": "fixture"}) as client:
        [original] = client.get(PICTURES).json()["items"]
        assert original["index_status"] == "ready"
        spaces = ((1, "new"),)
        [stale] = client.get(PICTURES, params={"availability": "archived"}).json()["items"]
        assert stale == dict(original, index_status="stale")
        assert client.get(IMAGES, params={"similar_to": stale["id"]}).status_code == 404
        images._save(row.id, "file-id", "new", (1.0,))
        assert client.get(PICTURES).json()["items"] == [original]
        assert client.get(IMAGES, params={"similar_to": original["id"]}).status_code == 200
