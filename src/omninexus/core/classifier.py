"""Deterministic, local output classification (emotion contract v2).

The downstream expression/voice layer accepts exactly the 12 labels in
``PUBLIC_EMOTION_LABELS``. Legacy lexical groups (fear/confusion/gratitude) are
still scored for compatibility, then normalized to the public contract.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from omninexus.core.emotions import (
    EMOTION_CONTRACT_VERSION,
    Emotion,
    normalize_emotion,
)
from omninexus.core.models import ContentType, Intent, OutputTags, SpeechAnchor

_EN_WORD = re.compile(r"[a-zA-Z']+")
_LIST_LINE = re.compile(r"^\s{0,3}(?:[-*+]|\d{1,3}[.)、])\s+\S", re.M)
_TABLE_LINE = re.compile(r"^\s*\|.+\|\s*$", re.M)
_FENCE = re.compile(r"```")
_CODE_LINE = re.compile(
    r"^\s*(?:def |class |import |from \w+ import|function |const |let |var |"
    r"public |private |#include|SELECT |INSERT |UPDATE |CREATE TABLE|<\w+[^>]*>)",
    re.M,
)
_NEGATED_CUES: dict[str, str] = {
    "不用担心": "放心",
    "别担心": "放心",
    "不要担心": "放心",
    "无须担心": "放心",
    "无需担心": "放心",
    "别难过": "放心",
    "不要难过": "放心",
    "不难过": "放心",
    "没关系": "放心",
    "没问题": "放心",
    "没事的": "放心",
    "没事": "放心",
    "不生气": "平静",
    "别生气": "平静",
    "不要生气": "平静",
    "不害怕": "勇敢",
    "别害怕": "勇敢",
    "不用害怕": "勇敢",
}
_TECHNICAL = re.compile(
    r"(接口|代码|数据库|并发|请求|测试|系统|日志|错误码|部署|服务器|函数|参数|"
    r"配置|事务|缓存|线程|进程|报错|异常|api|http|sql|json|bug|error)",
    re.IGNORECASE,
)
_SELF_EMOTION = re.compile(
    r"(我好烦|我很难过|我受不了|我崩溃|我很生气|我觉得很|心里|情绪|委屈|孤独|"
    r"害怕|焦虑|开心|高兴)"
)
_TAIL_SPLIT = re.compile(r"(?<=[。！？!?；;])")

# Keys are lexical groups; several are legacy labels normalized on output.
_EMOTION_LEXICON: dict[str, tuple[str, ...]] = {
    "joy": (
        "开心",
        "高兴",
        "太好了",
        "真棒",
        "喜欢",
        "满意",
        "哈哈",
        "愉快",
        "幸福",
        "赞",
        "happy",
        "glad",
        "great",
        "awesome",
        "delight",
        "love",
        "wonderful",
        "excellent",
        "🎉",
        "😊",
        "😄",
    ),
    "excitement": (
        "激动",
        "兴奋",
        "迫不及待",
        "热血",
        "燃",
        "excited",
        "thrilled",
        "can't wait",
        "pumped",
        "amazing",
        "🔥",
        "🚀",
    ),
    "comfort": (
        "别担心",
        "会好的",
        "抱抱",
        "安慰",
        "没事的",
        "我在",
        "放心",
        "慢慢来",
        "don't worry",
        "it's okay",
        "comfort",
        "take your time",
        "you're safe",
        "🫂",
    ),
    "tenderness": (
        "温柔",
        "心疼",
        "亲爱的",
        "宝贝",
        "呵护",
        "软软的",
        "乖",
        "么么",
        "sweetheart",
        "dear",
        "gentle",
        "tender",
        "honey",
        "🥰",
        "💗",
    ),
    "calm": (
        "冷静",
        "平静",
        "放松",
        "深呼吸",
        "慢慢",
        "安静",
        "稳定",
        "深呼吸一下",
        "calm",
        "relax",
        "breathe",
        "peaceful",
        "steady",
        "😌",
        "🌿",
    ),
    "sadness": (
        "难过",
        "伤心",
        "遗憾",
        "失望",
        "孤独",
        "哭",
        "可悲",
        "害怕",
        "恐惧",
        "担心",
        "危险",
        "焦虑",
        "不安",
        "sad",
        "unfortunately",
        "sorry to hear",
        "regret",
        "lonely",
        "cry",
        "afraid",
        "fear",
        "scared",
        "danger",
        "anxious",
        "worried",
        "😢",
        "😭",
        "😨",
    ),
    "apology": (
        "对不起",
        "抱歉",
        "不好意思",
        "我错了",
        "请原谅",
        "sorry",
        "apologize",
        "my apologies",
        "my bad",
        "excuse me",
        "🙇",
    ),
    "encouragement": (
        "加油",
        "你可以的",
        "相信你",
        "继续努力",
        "别放弃",
        "坚持",
        "做得好",
        "有进步",
        "you can do it",
        "keep going",
        "don't give up",
        "you got this",
        "well done",
        "proud of you",
        "💪",
    ),
    "surprise": (
        "没想到",
        "竟然",
        "惊讶",
        "意外",
        "居然",
        "surprising",
        "unexpected",
        "wow",
        "astonishing",
        "😮",
        "😲",
    ),
    # Legacy lexical group: normalized to "joy" at the public boundary.
    "gratitude": (
        "谢谢",
        "感谢",
        "多谢",
        "辛苦了",
        "thanks",
        "thank you",
        "appreciate",
        "grateful",
        "🙏",
    ),
    "frustration": (
        "烦",
        "崩溃",
        "无奈",
        "卡住",
        "失败",
        "糟糕",
        "不明白",
        "困惑",
        "不清楚",
        "疑问",
        "搞不懂",
        "frustrated",
        "annoying",
        "stuck",
        "broken",
        "ugh",
        "confused",
        "unclear",
        "not sure",
        "ambiguous",
        "puzzled",
        "😤",
        "🤔",
    ),
    "anger": (
        "愤怒",
        "生气",
        "可恶",
        "讨厌",
        "混蛋",
        "闭嘴",
        "angry",
        "furious",
        "hate",
        "ridiculous",
        "outrageous",
        "😠",
        "😡",
    ),
}

_EMOTION_WEIGHT: dict[str, float] = {
    "joy": 1.0,
    "excitement": 1.05,
    "comfort": 1.1,
    "tenderness": 1.15,
    "calm": 1.05,
    "sadness": 1.1,
    "apology": 1.2,
    "encouragement": 1.1,
    "surprise": 1.0,
    "gratitude": 1.2,
    "frustration": 1.1,
    "anger": 1.2,
}

_PRIORITY = (
    "anger",
    "frustration",
    "sadness",
    "apology",
    "comfort",
    "encouragement",
    "tenderness",
    "calm",
    "gratitude",
    "joy",
    "excitement",
    "surprise",
)


@dataclass(slots=True)
class Classification:
    tags: OutputTags


def _normalize_negated(text: str) -> str:
    for phrase, replacement in _NEGATED_CUES.items():
        text = text.replace(phrase, replacement)
    return text


def _lexicon_scores(lowered: str) -> dict[str, float]:
    words = set(_EN_WORD.findall(lowered))
    scores: dict[str, float] = {}
    for emotion, cues in _EMOTION_LEXICON.items():
        score = 0.0
        for cue in cues:
            if cue.isascii() and cue.isalpha():
                if cue in words:
                    score += 1.0
            elif cue in lowered:
                occurrences = min(lowered.count(cue), 3)
                score += occurrences * (1.0 + min(len(cue), 6) / 20)
        if score:
            scores[emotion] = score * _EMOTION_WEIGHT[emotion]
    return scores


def _tail_text(text: str, count: int = 2) -> str:
    chunks = [chunk.strip() for chunk in _TAIL_SPLIT.split(text) if chunk.strip()]
    return "".join(chunks[-count:]) if len(chunks) > count else ""


def _emotion_scores(text: str) -> dict[str, float]:
    normalized = _normalize_negated(text)
    scores = _lexicon_scores(normalized.lower())
    tail = _tail_text(text)
    if tail:
        for emotion, score in _lexicon_scores(_normalize_negated(tail).lower()).items():
            scores[emotion] = scores.get(emotion, 0.0) + score * 0.25
    # Technical explanations often contain "failure/error/repeat" without the
    # author being frustrated. Penalize only when the text is long and has no
    # first-person emotional cue.
    if len(text) >= 60 and _TECHNICAL.search(text) and not _SELF_EMOTION.search(text):
        for emotion in ("frustration", "sadness", "anger", "apology"):
            if emotion in scores:
                scores[emotion] *= 0.35
    return scores


def _choose_emotion(scores: dict[str, float]) -> str:
    if not scores:
        return Emotion.NEUTRAL.value
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    if ranked[0][1] < 0.75:
        return Emotion.NEUTRAL.value
    if len(ranked) > 1 and ranked[0][1] - ranked[1][1] < 0.35:
        present = {emotion for emotion, _ in ranked[:3]}
        for emotion in _PRIORITY:
            if emotion in present:
                return normalize_emotion(emotion)
        return normalize_emotion(ranked[0][0])
    return normalize_emotion(ranked[0][0])


def _intensity(scores: dict[str, float], ranked: list[tuple[str, float]]) -> float:
    if not ranked:
        return 0.25
    top = ranked[0][1]
    second = ranked[1][1] if len(ranked) > 1 else 0.0
    margin = (top - second) / max(top, 0.001)
    strength = min(1.0, top / 2.5)
    total = max(0.001, sum(scores.values()))
    return round(
        max(0.0, min(1.0, 0.25 + 0.45 * margin + 0.25 * strength + 0.05 * min(1.0, total))), 3
    )


def emotion_profile(text: str) -> tuple[str, float, float]:
    """Return (label, intensity, confidence) without external calls."""
    scores = _emotion_scores(text)
    if not scores:
        return Emotion.NEUTRAL.value, 0.25, 0.0
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    top = ranked[0][1]
    second = ranked[1][1] if len(ranked) > 1 else 0.0
    confidence = round(max(0.0, min(1.0, (top - second) / max(top, 0.001))), 3)
    label = _choose_emotion(scores)
    intensity = _intensity(scores, ranked)
    if label == Emotion.NEUTRAL.value:
        intensity = min(intensity, 0.35)
    return label, intensity, confidence


def classify_emotion(text: str) -> str:
    """Return one of the 12 public labels (legacy labels normalized)."""
    return emotion_profile(text)[0]


def classify_anchors(
    text: str,
    base_emotion: str,
    *,
    max_anchors: int = 3,
) -> list[SpeechAnchor] | None:
    """Optional paragraph-level emotion changes for long answers.

    Paragraphs are split on blank lines, the same boundary MoodVoice uses for
    its SpeechPlan. We only return high-confidence changes; absolute character
    offsets are deliberately not used.
    """

    if max_anchors <= 0 or len(text) < 200:
        return None
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    if len(paragraphs) < 2:
        return None
    anchors: list[SpeechAnchor] = []
    previous = base_emotion
    for index, paragraph in enumerate(paragraphs):
        if len(paragraph) < 30:
            continue
        label, intensity, confidence = emotion_profile(paragraph)
        if label in (previous, base_emotion):
            previous = label
            continue
        if confidence < 0.5:
            continue
        anchors.append(
            SpeechAnchor(
                paragraph=index,
                emotion=label,
                intensity=intensity,
            )
        )
        previous = label
        if len(anchors) >= max_anchors:
            break
    return anchors or None


def classify_type(text: str) -> ContentType:
    stripped = text.strip()
    if not stripped:
        return ContentType.TEXT

    if stripped.startswith(("{", "[")):
        try:
            json.loads(stripped)
            return ContentType.JSON
        except (ValueError, TypeError):
            pass

    fences = len(_FENCE.findall(text))
    if fences >= 2:
        non_code_parts = re.split(r"```.*?```", text, flags=re.S)
        prose = "\n".join(non_code_parts).strip()
        code_chars = len(text) - len(prose)
        if len(prose) > 240 and code_chars < len(text) * 0.8:
            return ContentType.MIXED
        return ContentType.CODE

    lines = [line for line in text.splitlines() if line.strip()]
    table_rows = len(_TABLE_LINE.findall(text))
    if table_rows >= 3:
        return ContentType.TABLE
    if lines:
        list_rows = sum(1 for line in lines if _LIST_LINE.match(line))
        if list_rows >= 3 and list_rows / len(lines) >= 0.5:
            return ContentType.LIST
        code_rows = sum(1 for line in lines if _CODE_LINE.match(line))
        if code_rows >= 3 and code_rows / len(lines) >= 0.4:
            return ContentType.CODE
    return ContentType.TEXT


def classify(
    text: str,
    *,
    used_search: bool = False,
    used_memory: bool = False,
    fallback_used: bool = False,
    anchors: bool = False,
) -> Classification:
    if used_search:
        intent = Intent.TOOL
    elif used_memory or fallback_used:
        intent = Intent.LINKAGE if used_memory else Intent.REPLY
    else:
        intent = Intent.REPLY
    emotion, intensity, _confidence = emotion_profile(text)
    tags = OutputTags(
        emotion=emotion,
        type=classify_type(text).value,
        intent=intent.value,
        intensity=intensity,
        prosody=classify_anchors(text, emotion) if anchors else None,
    )
    return Classification(tags=tags)


__all__ = [
    "Classification",
    "EMOTION_CONTRACT_VERSION",
    "classify",
    "classify_anchors",
    "classify_emotion",
    "classify_type",
    "emotion_profile",
    "normalize_emotion",
]
