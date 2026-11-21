"""Per-session search source selection and its HTTP contract."""

from __future__ import annotations

import httpx
import pytest

from omninexus.config import CustomSearchConfig, SearchConfig
from tests.conftest import Recorder, app_client, base_config, make_transport, sse_response


def search_config() -> SearchConfig:
    return SearchConfig(
        enabled=True,
        provider="custom",
        development_provider="deepseek",
        top_k=3,
        timeout_s=2,
        custom=CustomSearchConfig(endpoint="http://search.test/search"),
    )


def bing_feed() -> str:
    return """<?xml version="1.0" encoding="utf-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>Bing source</title>
        <link>https://example.com/bing-source</link>
        <description>From Bing</description>
      </item>
    </channel></rss>
    """


@pytest.mark.asyncio
async def test_session_search_provider_overrides_default_and_persists(tmp_path) -> None:
    config = base_config(tmp_path)
    config.search = search_config()
    recorder = Recorder()

    def handler(request: httpx.Request) -> httpx.Response:
        recorder.requests.append(request)
        if request.url.host in {"www.bing.com", "cn.bing.com"}:
            return httpx.Response(200, text=bing_feed())
        if request.url.host == "search.test":
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "Custom source",
                            "url": "https://example.com/custom-source",
                            "snippet": "custom",
                        }
                    ]
                },
            )
        return sse_response("Answer from the selected source.")

    async with app_client(config, transport=make_transport(handler)) as (client, _):
        first = await client.post(
            "/v1/events",
            json={
                "event_id": "11111111-1111-4111-8111-111111111111",
                "parts": [{"modality": "text", "content": "current question"}],
                "metadata": {"web_search": True, "search_provider": "bing"},
            },
        )
        assert first.status_code == 200
        payload = first.json()
        session_id = payload["session_id"]

        citations = await client.get(f"/v1/events/{payload['event_id']}/citations")
        assert citations.status_code == 200
        assert [item["url"] for item in citations.json()["citations"]] == [
            "https://example.com/bing-source"
        ]
        assert recorder.with_host("www.bing.com")
        assert not recorder.with_host("search.test")

        settings = await client.get(f"/v1/sessions/{session_id}/settings")
        assert settings.status_code == 200
        assert settings.json()["search_provider"] == "bing"

        # 下一轮不再显式带 search_provider，仍沿用会话保存的选择。
        second = await client.post(
            "/v1/events",
            json={
                "event_id": "22222222-2222-4222-8222-222222222222",
                "session_id": session_id,
                "parts": [{"modality": "text", "content": "follow-up question"}],
                "metadata": {"web_search": True},
            },
        )
        assert second.status_code == 200
        assert len(recorder.with_host("www.bing.com")) == 2

        invalid = await client.patch(
            f"/v1/sessions/{session_id}", json={"search_provider": "not-a-provider"}
        )
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "INVALID_INPUT"


@pytest.mark.asyncio
async def test_unknown_search_provider_falls_back_without_blocking_answer(tmp_path) -> None:
    config = base_config(tmp_path)
    config.search = search_config()
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return sse_response("The answer still works.")

    async with app_client(config, transport=make_transport(handler)) as (client, _):
        response = await client.post(
            "/v1/events",
            json={
                "event_id": "33333333-3333-4333-8333-333333333333",
                "parts": [{"modality": "text", "content": "question"}],
                "metadata": {"web_search": True, "search_provider": "typo"},
            },
        )
        assert response.status_code == 200
        assert response.json()["content"] == "The answer still works."
        # No search host was contacted; the chat answer is not blocked.
        assert not [request for request in seen if request.url.host == "search.test"]
        assert not [request for request in seen if request.url.host.endswith("bing.com")]
