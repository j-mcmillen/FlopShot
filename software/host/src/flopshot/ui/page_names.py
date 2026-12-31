"""The name of a page in the place of the old setup preview window (issue #623). No Qt."""

from __future__ import annotations

#: The core names "the setup preview": the window that the step pages replaced (issue #623). The
#: user must read the name of the page. The first that fits operates first.
PAGE_NAMES = (
    ("in the pictures of the setup preview", "in the pictures of the page Tee zones"),
    ("in the setup preview", "on the page Tee zones"),
    ("close the setup preview", "leave that page"),
    ("the setup preview", "the page with the pictures"),
    ("The setup preview", "The page with the pictures"),
    ("The preview closed.", "The pictures of the setup ended."),
)


def page_names(text: str) -> str:
    """A text of the core for the user, with the name of the page in the place of the window."""
    for old, new in PAGE_NAMES:
        text = text.replace(old, new)
    return text
