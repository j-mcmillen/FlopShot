"""The name of a page in the place of the setup preview (issues #623 and #639). No Qt."""

from __future__ import annotations

#: The reasons of the arm manager and of the setup light (``core/arm.py``, ``core/watch_light.py``)
#: name "the setup preview": the window that the step pages replaced (issue #623). The user must
#: read the name of the page. All the other texts of the core name the page (issue #639). The first
#: that fits operates first.
PAGE_NAMES = (
    ("close the setup preview", "leave that page"),
    ("the setup preview", "the page with the pictures"),
    ("The setup preview", "The page with the pictures"),
)


def page_names(text: str) -> str:
    """A text of the core for the user, without the name of the setup preview."""
    for old, new in PAGE_NAMES:
        text = text.replace(old, new)
    return text
