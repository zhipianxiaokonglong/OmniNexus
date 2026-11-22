from __future__ import annotations

import pytest

from omninexus.config import TaggingConfig
from omninexus.core.models import OutputTags
from omninexus.tagging import AuxiliaryTagger


class FakeGateway:
    def __init__(self, response: str = '{"emotion":"joy","intensity":0.8,"confidence":0.9}'):
        self.response = response
        self.calls: list[dict] = []

    async def complete(self, **kwargs):
        self.calls.append(kwargs)
        if self.response == "__raise__":
            raise TimeoutError
        return self.response, None, False


def base() -> OutputTags:
    return OutputTags(emotion="comfort", type="text", intent="reply", intensity=0.5)


@pytest.mark.asyncio
async def test_disabled_does_not_call_model() -> None:
    gateway = FakeGateway()
    tagger = AuxiliaryTagger(gateway, TaggingConfig(enabled=False, min_chars=1))
    result = await tagger.refine("这是一段很长的回答。", base(), object())
    assert result.emotion == "comfort"
    assert gateway.calls == []


@pytest.mark.asyncio
async def test_short_answer_does_not_call_model() -> None:
    gateway = FakeGateway()
    tagger = AuxiliaryTagger(gateway, TaggingConfig(enabled=True, min_chars=100))
    await tagger.refine("短", base(), object())
    assert gateway.calls == []


@pytest.mark.asyncio
async def test_refinement_uses_answer_only_and_validates_output() -> None:
    gateway = FakeGateway()
    tagger = AuxiliaryTagger(
        gateway,
        TaggingConfig(
            enabled=True,
            min_chars=1,
            max_chars=100,
            timeout_s=1,
            confidence_threshold=0.5,
        ),
    )
    result = await tagger.refine("这是当前回答，不含历史。", base(), object())

    assert result.emotion == "joy"
    assert result.intensity == 0.8
    assert len(gateway.calls) == 1
    messages = gateway.calls[0]["messages"]
    assert [message.role for message in messages] == ["system", "user"]
    assert messages[1].content == "这是当前回答，不含历史。"
    assert "persona" not in messages[0].content.lower()
    assert "history" not in messages[1].content.lower()


@pytest.mark.asyncio
async def test_invalid_or_low_confidence_output_falls_back() -> None:
    tagger = AuxiliaryTagger(
        FakeGateway('{"emotion":"not-real","intensity":0.8,"confidence":0.9}'),
        TaggingConfig(enabled=True, min_chars=1),
    )
    assert (await tagger.refine("一段回答", base(), object())).emotion == "comfort"

    low = AuxiliaryTagger(
        FakeGateway('{"emotion":"joy","intensity":0.8,"confidence":0.1}'),
        TaggingConfig(enabled=True, min_chars=1, confidence_threshold=0.5),
    )
    assert (await low.refine("一段回答", base(), object())).emotion == "comfort"


@pytest.mark.asyncio
async def test_timeout_keeps_deterministic_tags() -> None:
    tagger = AuxiliaryTagger(
        FakeGateway("__raise__"),
        TaggingConfig(enabled=True, min_chars=1, timeout_s=0.1),
    )
    result = await tagger.refine("一段回答", base(), object())
    assert result.emotion == "comfort"
    assert result.intensity == 0.5
