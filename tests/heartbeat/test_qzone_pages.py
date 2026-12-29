"""Offline checks for reliable feed positions across a QQ Zone visit."""

from unittest.mock import AsyncMock, call

import pytest

from aureus.heartbeat.qzone_pages import QzonePages


@pytest.mark.asyncio
async def test_first_window_slices_only_requested_rows_and_refreshes() -> None:
    pages = QzonePages()
    feeds = [{"key": str(index), "html": f"<p>{index}</p>"} for index in range(6)]
    fetch = AsyncMock(
        side_effect=[
            {"feeds": feeds[:2], "has_more": True},
            {"feeds": feeds[:4], "has_more": True},
            {"feeds": feeds, "has_more": False},
            {"feeds": feeds[:4], "has_more": True},
            {"feeds": feeds[1:3], "has_more": True},
        ]
    )
    for page, expected in [(1, feeds[:2]), (2, feeds[2:4]), (3, feeds[4:]), (2, feeds[2:4])]:
        result = await pages.fetch(fetch, page, 2)
        assert result == {"feeds": expected, "has_more": page < 3}
    assert (await pages.fetch(fetch, 1, 2))["feeds"] == feeds[1:3]
    assert fetch.await_args_list == [
        call("get_qzone_feeds", {"page_num": 1, "count": count}) for count in (2, 4, 6, 4, 2)
    ]


@pytest.mark.asyncio
async def test_first_window_reaches_only_the_provider_limit_and_resets() -> None:
    pages = QzonePages()
    feeds = [{"key": str(index), "html": "text"} for index in range(50)]
    fetch = AsyncMock(
        side_effect=[
            {"feeds": feeds[:30], "has_more": True},
            {"feeds": feeds, "has_more": True},
            [{"tid": "older"}],
        ]
    )
    await pages.fetch(fetch, 1, 30)
    tail = await pages.fetch(fetch, 2, 30)
    assert tail["feeds"] == feeds[30:] and tail["has_more"] is False and tail["warnings"]
    fetch.assert_awaited_with("get_qzone_feeds", {"page_num": 1, "count": 50})
    end = await pages.fetch(fetch, 3, 30)
    assert not end["feeds"] and end["has_more"] is False and end["warnings"]
    assert fetch.await_count == 2
    pages.clear()
    assert await pages.fetch(fetch, 3, 30) == {"feeds": [{"tid": "older"}]}
    fetch.assert_awaited_with("get_qzone_feeds", {"page_num": 3, "count": 30})


@pytest.mark.asyncio
async def test_unverifiable_jump_and_incomplete_window_do_not_repeat_the_first_page() -> None:
    pages = QzonePages()
    feeds = [{"key": "a", "html": "A"}, {"key": "b", "html": "B"}]
    fetch = AsyncMock(return_value={"feeds": feeds, "has_more": True})
    jump = await pages.fetch(fetch, 2, 2)
    assert not jump["feeds"] and jump["warnings"]
    assert (await pages.fetch(fetch, 1, 2))["feeds"] == feeds
    missing = await pages.fetch(fetch, 2, 2)
    assert not missing["feeds"] and missing["has_more"] is False and missing["warnings"]
    assert fetch.await_count == 3


@pytest.mark.asyncio
async def test_structured_pages_retain_positions_and_reject_a_repeated_page() -> None:
    pages = QzonePages()
    first, second = [{"tid": "a"}, {"tid": "b"}], [{"tid": "c"}, {"tid": "d"}]
    fetch = AsyncMock(side_effect=[first, second, first, second, first])
    for number, expected in [(1, first), (2, second), (1, first), (2, second)]:
        assert await pages.fetch(fetch, number, 2) == {"feeds": expected}
        fetch.assert_awaited_with("get_qzone_feeds", {"page_num": number, "count": 2})
    repeated = await pages.fetch(fetch, 3, 2)
    assert not repeated["feeds"] and repeated["has_more"] is False and repeated["warnings"]
    assert fetch.await_count == 5


@pytest.mark.asyncio
async def test_invalid_response_is_reported_after_one_request() -> None:
    fetch = AsyncMock(return_value={"feeds": None})
    with pytest.raises(ValueError, match="动态列表"):
        await QzonePages().fetch(fetch, 1, 10)
    fetch.assert_awaited_once()
