"""The interface of the VLM labeller (task V10-T1; shot record format, section 5.9.4).

A ``Labeller`` gets one frame and gives the image labels of the model in the image coordinates
of section 5.9.3. ``to_command`` makes the command of the image label store: one examination
for each kind that was requested, with the source "vlm".
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from flopshot.cameras.jpeg import JpegImage
from flopshot.storage import annotations as an
from flopshot.storage.annotations import NewBall, NewClub, NewTag
from flopshot.storage.payload import upright_file

Kind = Literal["ball", "club"]
KINDS: tuple[Kind, ...] = ("ball", "club")
NewLabel = NewBall | NewClub | NewTag

#: The environment variables that can hold an API key. Their values are removed from each
#: error text of this package (``scrub``).
KEY_VARIABLES = ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY")

_PNG = b"\x89PNG\r\n\x1a\n"
_JPEG = b"\xff\xd8"


class LabellerError(RuntimeError):
    """The model service or the command line tool failed, or the answer was not usable. The
    text never contains an API key."""


class LabellerUnavailable(LabellerError):
    """The labeller cannot run: it is off, a package or a tool is missing, or a key is not set.
    The text tells the user what to do."""


@dataclass(frozen=True)
class LabelRequest:
    """One frame to label.

    ``image``: the PNG or JPEG data, or the path of the image file. ``width``, ``height``: the
    frame size of ``shot.json`` (section 5.4). ``kinds``: the kinds to examine (``"ball"``,
    ``"club"``). The model can also give image tags.
    ``rotation``: the turn (``file_rotation`` of the frame) that the file of a path needs.
    """

    image: bytes | Path
    camera: str
    frame: int
    width: int
    height: int
    kinds: tuple[Kind, ...] = KINDS
    rotation: int = 0

    def __post_init__(self) -> None:
        if self.camera not in ("a", "b"):
            raise ValueError(f"bad camera {self.camera!r}")
        if self.width <= 0 or self.height <= 0:
            raise ValueError("the frame size must be more than 0")
        kinds = tuple(self.kinds)
        if not kinds or any(k not in KINDS for k in kinds):
            raise ValueError(f"bad kinds {self.kinds!r}: use 'ball' and/or 'club'")
        object.__setattr__(self, "kinds", tuple(dict.fromkeys(kinds)))

    def image_bytes(self) -> bytes:
        """The PNG or JPEG data, the right way up: a model knows nothing of a turn."""
        image = self.image
        if isinstance(image, Path):
            image = JpegImage(image.read_bytes(), self.rotation)
        return upright_file(image)

    def media_type(self, data: bytes | None = None) -> str:
        """``image/png`` or ``image/jpeg``, from the first bytes. ValueError for other data."""
        data = self.image_bytes() if data is None else data
        if data.startswith(_PNG):
            return "image/png"
        if data.startswith(_JPEG):
            return "image/jpeg"
        raise ValueError("the image is not PNG or JPEG data")


@dataclass(frozen=True)
class Rejected:
    """An item of the answer that the parser did not accept, with the reason."""

    item: Any
    reason: str


@dataclass(frozen=True)
class LabelResult:
    """The answer of the model for one frame.

    ``source_version``: the model name as the service gives it (``source_version`` of the
    items, section 5.9.4). ``prompt_version``: ``prompt.PROMPT_VERSION``. ``items``: the
    accepted labels, in image coordinates (section 5.9.3), with the confidence of the model or
    None. ``rejected``: the items that the parser refused.
    """

    backend: str
    source_version: str
    prompt_version: str
    camera: str
    frame: int
    kinds: tuple[Kind, ...]
    items: tuple[NewLabel, ...]
    rejected: tuple[Rejected, ...] = ()


class Labeller(Protocol):
    """A backend of the VLM labeller. ``label`` can take a long time (a network call or a
    command line tool); do not call it in the UI thread or while the session lock is held."""

    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str: ...

    def label(self, request: LabelRequest) -> LabelResult: ...


def to_command(annotations: an.Annotations, result: LabelResult, utc: str) -> an.Command:
    """The command of the image label store for a result: ``annotations.examine`` with the
    source "vlm" (one examination for each requested kind, older items of the same model
    outdated, section 5.9.6)."""
    return an.examine(
        annotations,
        source="vlm",
        source_version=result.source_version,
        prompt_version=result.prompt_version,
        camera=result.camera,
        frame=result.frame,
        kinds=list(result.kinds),
        items=list(result.items),
        utc=utc,
    )


def scrub(text: str, extra: Sequence[str] = ()) -> str:
    """``text`` without the value of each API key of the environment (and of ``extra``)."""
    secrets = [os.environ.get(name, "") for name in KEY_VARIABLES]
    secrets.extend(extra)
    for secret in secrets:
        if secret and len(secret) >= 8:
            text = text.replace(secret, "[key removed]")
    return text


def error_text(service: str, exc: BaseException) -> str:
    """A short error text for the user, without a key."""
    return scrub(f"{service}: {type(exc).__name__}: {exc}")[:500]
