"""Auxiliary management API and end-to-end actions contract."""

from __future__ import annotations

import json

import httpx
import pytest

from tests.conftest import app_client, base_config, make_transport, sse_response

MAIN_TEXT = "这是一段足够长的主回答。" * 20
AUX_JSON = json.dumps(
    {
        "emotion": "joy",
        "intensity": 0.9,
        "confidence": 0.95,
        "actions": [{"id": "wave", "at": "start", "intensity": 0.8}],
    }
)


class AuxBackend:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        body = json.loads(request.read())
        last = body["messages"][-1]["content"]
        if isinstance(last, str) and (
            "Allowed actions:" in last or last.startswith("Answer:")
        ):
            return sse_response(AUX_JSON, chunk_size=1000)
        return sse_response(MAIN_TEXT)

    def auxiliary_calls(self) -> list[httpx.Request]:
        result = []
        for request in self.requests:
            body = json.loads(request.read())
            last = body["messages"][-1]["content"]
            if isinstance(last, str) and (
                "Allowed actions:" in last or last.startswith("Answer:")
            ):
                result.append(request)
        return result

    def main_calls(self) -> list[httpx.Request]:
        return [request for request in self.requests if request not in self.auxiliary_calls()]


async def enable_auxiliary(client: httpx.AsyncClient, **overrides) -> dict:
    payload = {
        "enabled": True,
        "mode": "inherit",
        "actionsEnabled": True,
        "emotionEnabled": True,
        "minChars": 1,
        "actionMinChars": 1,
        "maxChars": 5000,
        "timeoutS": 2,
        "allowRemoteAnswerText": True,
    }
    payload.update(overrides)
    response = await client.put("/v1/auxiliary", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_auxiliary_defaults_are_disabled(tmp_path) -> None:
    config = base_config(tmp_path)
    async with app_client(config) as (client, app):
        payload = (await client.get("/v1/auxiliary")).json()
        assert payload["auxiliary"]["enabled"] is False
        assert payload["auxiliary"]["mode"] == "inherit"
        assert payload["contractVersion"] == "1.0"
        assert app.state.auxiliary.enabled is False


@pytest.mark.asyncio
async def test_put_auxiliary_persists_and_updates_runtime(tmp_path) -> None:
    config = base_config(tmp_path)
    async with app_client(config) as (client, app):
        updated = await enable_auxiliary(client, maxActions=3, confidenceThreshold=0.7)
        assert updated["auxiliary"]["enabled"] is True
        assert updated["auxiliary"]["max_actions"] == 3
        assert updated["hasOverride"] is True
        assert app.state.auxiliary.enabled is True
        assert app.state.auxiliary.settings.confidence_threshold == 0.7

        reloaded = (await client.get("/v1/auxiliary")).json()
        assert reloaded["auxiliary"]["max_actions"] == 3


@pytest.mark.asyncio
async def test_invalid_custom_binding_is_rejected(tmp_path) -> None:
    config = base_config(tmp_path)
    async with app_client(config) as (client, _):
        missing = await client.put(
            "/v1/auxiliary",
            json={"enabled": True, "mode": "custom", "providerRef": ""},
        )
        assert missing.status_code == 422

        unknown = await client.put(
            "/v1/auxiliary",
            json={
                "enabled": True,
                "mode": "custom",
                "providerRef": "custom:missing:model",
            },
        )
        assert unknown.status_code == 422


@pytest.mark.asyncio
async def test_events_emit_actions_and_replay_keeps_them(tmp_path) -> None:
    config = base_config(tmp_path)
    backend = AuxBackend()
    async with app_client(config, transport=make_transport(backend)) as (client, app):
        await enable_auxiliary(client)
        body = {
            "event_id": "adadadad-3333-4333-8333-adadadadadad",
            "parts": [{"modality": "text", "content": "你好"}],
            "metadata": {"avatar_actions": ["wave", "nod", "BAD ID", "wave"]},
        }
        response = await client.post("/v1/events", json=body)
        assert response.status_code == 200, response.text
        final = response.json()
        assert final["actions"] == [
            {"id": "wave", "at": "start", "intensity": 0.8}
        ]
        assert len(backend.auxiliary_calls()) == 1

        row = await app.state.db.fetchone(
            "SELECT metadata FROM messages WHERE role = 'assistant'"
        )
        metadata = json.loads(row["metadata"])
        assert metadata["actions"][0]["id"] == "wave"
        assert metadata["auxiliary"]["enabled"] is True
        assert metadata["auxiliary"]["degraded"] is False
        assert "Allowed actions" not in row["metadata"]

        replay = await client.post("/v1/events", json=body)
        assert replay.status_code == 200
        assert replay.json()["actions"] == [
            {"id": "wave", "at": "start", "intensity": 0.8}
        ]
        assert len(backend.auxiliary_calls()) == 1


@pytest.mark.asyncio
async def test_delta_frames_do_not_include_actions(tmp_path) -> None:
    config = base_config(tmp_path)
    async with app_client(
        config, transport=make_transport(lambda request: sse_response("你好"))
    ) as (client, _):
        response = await client.post(
            "/v1/events",
            json={
                "event_id": "abababab-6666-4666-8666-abababababab",
                "parts": [{"modality": "text", "content": "你好"}],
            },
            headers={"Accept": "text/event-stream"},
        )
        assert response.status_code == 200
        deltas = []
        for line in response.text.splitlines():
            if not line.startswith("data: "):
                continue
            payload = json.loads(line[6:])
            if payload.get("stream") is True:
                deltas.append(payload)
        assert deltas
        assert all("actions" not in payload for payload in deltas)


@pytest.mark.asyncio
async def test_auxiliary_failure_does_not_change_main_answer(tmp_path) -> None:
    config = base_config(tmp_path)
    backend = AuxBackend()

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        last = body["messages"][-1]["content"]
        if isinstance(last, str) and (
            "Allowed actions:" in last or last.startswith("Answer:")
        ):
            return sse_response("not-json", chunk_size=1000)
        return backend(request)

    async with app_client(config, transport=make_transport(handler)) as (client, _):
        await enable_auxiliary(client)
        response = await client.post(
            "/v1/events",
            json={
                "event_id": "aeaeaeae-4444-4444-8444-aeaeaeaeaeae",
                "parts": [{"modality": "text", "content": "你好"}],
                "metadata": {"avatar_actions": ["wave"]},
            },
        )
        assert response.status_code == 200, response.text
        final = response.json()
        assert final["content"] == MAIN_TEXT
        assert "actions" not in final
        assert final["tags"]["emotion"] in {
            "neutral",
            "joy",
            "comfort",
            "calm",
            "tenderness",
            "encouragement",
        }


@pytest.mark.asyncio
async def test_probe_fixed_text_and_disabled_has_no_network(tmp_path) -> None:
    config = base_config(tmp_path)
    backend = AuxBackend()
    async with app_client(config, transport=make_transport(backend)) as (client, _):
        disabled = (await client.post("/v1/auxiliary/probe")).json()["probe"]
        assert disabled["status"] == "disabled"
        assert backend.requests == []

        await enable_auxiliary(client)
        probe = (await client.post("/v1/auxiliary/probe")).json()["probe"]
        assert probe["status"] == "ok", probe
        assert probe["actions"] == 1
        calls = backend.auxiliary_calls()
        assert len(calls) == 1
        payload = json.loads(calls[0].read())
        assert "ping" in payload["messages"][-1]["content"]
        assert "你好" not in payload["messages"][-1]["content"]


@pytest.mark.asyncio
async def test_custom_binding_uses_independent_provider(tmp_path) -> None:
    config = base_config(tmp_path)
    backend = AuxBackend()
    async with app_client(config, transport=make_transport(backend)) as (client, app):
        created = await client.post(
            "/v1/custom-providers",
            json={
                "name": "Aux Relay",
                "baseUrl": "http://aux.test/v1",
                "apiKey": "sk-aux-test",
                "protocol": "openai-compatible",
                "timeoutSeconds": 10,
                "enabled": True,
                "models": [
                    {
                        "name": "aux-model",
                        "capabilities": {
                            "inputModalities": ["text"],
                            "contextWindow": 8192,
                            "maxOutputTokens": 512,
                            "supportsStreaming": True,
                        },
                    }
                ],
                "defaultModel": "aux-model",
            },
        )
        assert created.status_code == 201, created.text
        provider = created.json()["provider"]
        await enable_auxiliary(
            client,
            mode="custom",
            providerRef=f"custom:{provider['id']}:aux-model",
            allowRemoteAnswerText=True,
        )

        response = await client.post(
            "/v1/events",
            json={
                "event_id": "afafafaf-5555-4555-8555-afafafafafaf",
                "parts": [{"modality": "text", "content": "你好"}],
                "metadata": {"avatar_actions": ["wave"]},
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()["actions"][0]["id"] == "wave"
        hosts = {request.url.host for request in backend.auxiliary_calls()}
        assert hosts == {"aux.test"}
        assert app.state.auxiliary.settings.mode == "custom"
