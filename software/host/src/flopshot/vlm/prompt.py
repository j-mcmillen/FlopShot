"""The request text and the answer of the VLM labeller (task V10-T1).

All backends send the same text (``build_prompt``) and ask for the same JSON answer
(``ANSWER_SCHEMA``). ``PROMPT_VERSION`` goes into ``prompt_version`` of each item (shot record
format, section 5.9.2). Change it at each change of the text or of the schema.

The schema uses only the JSON Schema words that the structured outputs of both services
accept: ``type``, ``properties``, ``required``, ``additionalProperties`` false, ``items`` and
``enum``. Ranges (for example a confidence from 0 to 1) are not in the schema: the parser
checks them (``parse_answer``).
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Any

from flopshot.storage.annotations import STANDARD_TAGS, NewBall, NewClub, NewTag
from flopshot.vlm.interface import LabellerError, LabelRequest, LabelResult, NewLabel, Rejected

PROMPT_VERSION = "1"

_NUMBER = {"type": "number"}
_BALL = {
    "type": "object",
    "properties": {
        "x": _NUMBER,
        "y": _NUMBER,
        "r": _NUMBER,
        "at_rest": {"type": "string", "enum": ["yes", "no", "unknown"]},
        "partial": {"type": "boolean"},
        "confidence": _NUMBER,
    },
    "required": ["x", "y", "r", "at_rest", "partial", "confidence"],
    "additionalProperties": False,
}
_CLUB = {
    "type": "object",
    "properties": {
        "box_x_min": _NUMBER,
        "box_y_min": _NUMBER,
        "box_x_max": _NUMBER,
        "box_y_max": _NUMBER,
        "x": _NUMBER,
        "y": _NUMBER,
        "partial": {"type": "boolean"},
        "confidence": _NUMBER,
    },
    "required": [
        "box_x_min",
        "box_y_min",
        "box_x_max",
        "box_y_max",
        "x",
        "y",
        "partial",
        "confidence",
    ],
    "additionalProperties": False,
}
_TAG = {
    "type": "object",
    "properties": {
        "tag": {"type": "string", "enum": list(STANDARD_TAGS)},
        "note": {"type": "string"},
        "confidence": _NUMBER,
    },
    "required": ["tag", "note", "confidence"],
    "additionalProperties": False,
}
#: The JSON answer of the model (strict: no other field).
ANSWER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "balls": {"type": "array", "items": _BALL},
        "clubs": {"type": "array", "items": _CLUB},
        "tags": {"type": "array", "items": _TAG},
    },
    "required": ["balls", "clubs", "tags"],
    "additionalProperties": False,
}

_TAG_TEXT = {
    "glare": "a bright reflection or an area of maximum pixel value hides or changes an object",
    "club_covers_ball": "the club head covers a part or all of a ball image",
    "balls_overlap": "two ball images touch or overlap",
    "ball_at_edge": "a ball image is cut by the edge of the frame",
    "player_visible": "the legs, the shoes or the hands of the player are in the frame",
    "dark": "the frame has no strobe light",
    "not_usable": "do not use this frame for training (give the reason in note)",
}


def build_prompt(request: LabelRequest) -> str:
    """The request text for one frame (the same for each backend)."""
    width, height = request.width, request.height
    lines = [
        "You label one grey image of a golf launch monitor. A strobe lights the scene several "
        "times in one exposure. Thus the image can show the golf ball and the club head more "
        "than one time: one image of the object for each light pulse. The ball before the "
        "impact does not move: it shows one time only.",
        "",
        f"The image is {width} pixels wide and {height} pixels high. Give all positions in "
        "pixels of this image: x to the right, y down. The point (0, 0) is the centre of the "
        f"top-left pixel. The edges of the image are at -0.5 and {width - 0.5} in x, and at "
        f"-0.5 and {height - 0.5} in y.",
        "",
    ]
    if "ball" in request.kinds:
        lines += [
            "Balls: find each image of the golf ball. For each one give a circle along the "
            "edge of the ball image: centre x, y and radius r (more than 0). If a part of the "
            "ball image is hidden or outside the image, set partial to true and give the "
            "circle of the full ball as well as you can. at_rest: 'yes' for the ball that did "
            "not move (before the impact), 'no' for a moving ball, 'unknown' if you cannot "
            "tell. Do not give one circle for two ball images that touch: use the tag "
            "balls_overlap.",
            "",
        ]
    else:
        lines += ["Do not give balls: return an empty list 'balls'.", ""]
    if "club" in request.kinds:
        lines += [
            "Clubs: find each image of the club head (not the shaft). For each one give the "
            "smallest box, parallel to the image edges, that contains the visible part of the "
            "club head: box_x_min < box_x_max and box_y_min < box_y_max, inside the image "
            "edges. Also give the club point x, y: the centre of the club head region. Set "
            "partial to true if a part of the club head is hidden or outside the image.",
            "",
        ]
    else:
        lines += ["Do not give clubs: return an empty list 'clubs'.", ""]
    lines.append("Tags: give each tag that applies to the image, with a short note or '':")
    lines += [f"- {tag}: {text}" for tag, text in _TAG_TEXT.items()]
    lines += [
        "",
        "For each item give confidence: a number from 0 to 1. Give only objects that you can "
        "see. An empty list is a correct answer.",
        "Answer with one JSON object and nothing else, with this JSON Schema:",
        json.dumps(ANSWER_SCHEMA, separators=(",", ":")),
    ]
    return "\n".join(lines)


def extract_json(text: str) -> Any:
    """The JSON value of an answer text. Accepts a text in a Markdown code block. ValueError
    if there is no JSON object."""
    text = text.strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("the answer has no JSON object")
    return json.loads(text[start : end + 1])


def parse_answer(
    answer: Any, request: LabelRequest
) -> tuple[tuple[NewLabel, ...], tuple[Rejected, ...]]:
    """The accepted labels and the rejected items of one answer (a JSON object or its text).

    Checks: each number finite; confidence from 0 to 1; r more than 0; a club box with
    min < max and inside the frame (-0.5 to width - 0.5, -0.5 to height - 0.5, section 5.9.3);
    a known standard tag; a ball or a club only for a requested kind. ValueError if the answer
    is not an object with the three lists.
    """
    if isinstance(answer, str | bytes):
        answer = extract_json(answer.decode() if isinstance(answer, bytes) else answer)
    if not isinstance(answer, Mapping):
        raise ValueError("the answer is not a JSON object")
    lists = {}
    for name in ("balls", "clubs", "tags"):
        value = answer.get(name, [])
        if not isinstance(value, list):
            raise ValueError(f"the answer field {name!r} is not a list")
        lists[name] = value
    items: list[NewLabel] = []
    rejected: list[Rejected] = []
    for kind, name, parse in (
        ("ball", "balls", _ball),
        ("club", "clubs", _club),
        (None, "tags", _tag),
    ):
        for raw in lists[name]:
            if kind is not None and kind not in request.kinds:
                rejected.append(Rejected(raw, f"the kind {kind!r} was not requested"))
                continue
            try:
                items.append(parse(raw, request))
            except (ValueError, TypeError, KeyError) as exc:
                rejected.append(Rejected(raw, str(exc)))
    return tuple(items), tuple(rejected)


def parse_result(
    backend: str, service: str, model: str, answer: Any, request: LabelRequest
) -> LabelResult:
    """Parse ``answer`` into a ``LabelResult``; raises ``LabellerError`` on unusable output."""
    try:
        items, rejected = parse_answer(answer, request)
    except ValueError as exc:
        raise LabellerError(f"{service}: the answer is not usable: {exc}") from None
    return LabelResult(
        backend,
        model,
        PROMPT_VERSION,
        request.camera,
        request.frame,
        request.kinds,
        items,
        rejected,
    )


_AT_REST: dict[Any, bool | None] = {"yes": True, "no": False, "unknown": None, None: None}


def _number(raw: Mapping[str, Any], name: str) -> float:
    value = raw.get(name)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{name} is not a number")
    if not math.isfinite(value):
        raise ValueError(f"{name} is not a finite number")
    return float(value)


def _confidence(raw: Mapping[str, Any]) -> float | None:
    if raw.get("confidence") is None:
        return None
    value = _number(raw, "confidence")
    if not 0 <= value <= 1:
        raise ValueError("confidence is not from 0 to 1")
    return value


def _partial(raw: Mapping[str, Any]) -> bool:
    value = raw.get("partial", False)
    if not isinstance(value, bool):
        raise ValueError("partial is not true or false")
    return value


def _ball(raw: Any, request: LabelRequest) -> NewBall:
    if not isinstance(raw, Mapping):
        raise ValueError("a ball is not an object")
    x, y, r = _number(raw, "x"), _number(raw, "y"), _number(raw, "r")
    if r <= 0:
        raise ValueError("r is not more than 0")
    raw_at_rest = raw.get("at_rest")
    if not isinstance(raw_at_rest, str | type(None)) or raw_at_rest not in _AT_REST:
        raise ValueError("at_rest is not 'yes', 'no' or 'unknown'")
    return NewBall(
        x, y, r, at_rest=_AT_REST[raw_at_rest], partial=_partial(raw), confidence=_confidence(raw)
    )


def _club(raw: Any, request: LabelRequest) -> NewClub:
    if not isinstance(raw, Mapping):
        raise ValueError("a club is not an object")
    x0, y0 = _number(raw, "box_x_min"), _number(raw, "box_y_min")
    x1, y1 = _number(raw, "box_x_max"), _number(raw, "box_y_max")
    x, y = _number(raw, "x"), _number(raw, "y")
    if x0 >= x1 or y0 >= y1:
        raise ValueError("the box has a minimum that is not less than its maximum")
    if x0 < -0.5 or y0 < -0.5 or x1 > request.width - 0.5 or y1 > request.height - 0.5:
        raise ValueError("the box is not inside the frame")
    if not (x0 <= x <= x1 and y0 <= y <= y1):
        raise ValueError("the club point is not in the box")
    return NewClub(x0, y0, x1, y1, x, y, partial=_partial(raw), confidence=_confidence(raw))


def _tag(raw: Any, request: LabelRequest) -> NewTag:
    if not isinstance(raw, Mapping):
        raise ValueError("a tag is not an object")
    tag = raw.get("tag")
    if tag not in STANDARD_TAGS:
        raise ValueError(f"unknown tag {tag!r}")
    note = raw.get("note") or ""
    if not isinstance(note, str):
        raise ValueError("note is not a text")
    return NewTag(tag, note[:200], confidence=_confidence(raw))
