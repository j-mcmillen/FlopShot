"""The guard of the lines to the controller (issue #340).

One place for the rules that the link check, the firmware update and the arm guard of the link
client use. The sequence is important:

1. Refuse each character that the line reader of the firmware or the argument split of its
   console can change (``unsafe_chars``). After this step the firmware sees the same text.
2. Read the request number ``@<n>`` (``guard_words``).
3. Compare the words. ``check_permitted`` accepts only the commands of a list; the link check
   and the firmware update use it with different lists. The arm guard of the client
   (``client.py``) permits each command that is not an arm command: it uses only steps 1 and 2
   of this module.
"""

from __future__ import annotations

from collections.abc import Collection

from flopshot.link.protocol import parse_request

#: A line may contain only these characters: printable ASCII (0x21 to 0x7E) and the space, but
#: no double quote and no backslash. The firmware can turn a line with other characters into an
#: arm word that a guard does not see:
#: - the line reader (firmware cmdreq.c cmdreq_reader_feed()) ignores control and non-ASCII bytes,
#:   deletes a character for each backspace (0x08, 0x7F), forgets the line at Ctrl-C (0x03)
#:   and skips escape sequences (ESC, 0x1B);
#: - the argv split of esp_console removes double quotes and backslashes ("re""ady" and
#:   re\ady give the word ready).
GUARD_CHARS = (frozenset(chr(c) for c in range(0x21, 0x7F)) - {'"', "\\"}) | {" "}


class UnsafeCommand(ValueError):
    """A line that must not go to the controller."""


def unsafe_chars(line: str) -> str:
    """The characters of ``line`` that no guard accepts (empty if none)."""
    return "".join(sorted({c for c in line if c not in GUARD_CHARS}))


def guard_words(line: str) -> tuple[str, ...]:
    """The words of a console command, or of the command of a request ``@<n> <command>``
    (steps 1 and 2). An empty line has no words. Raises ``UnsafeCommand`` for a character that
    the firmware can change and for an ``@`` line that is not a correct request."""
    bad = unsafe_chars(line)
    if bad:
        raise UnsafeCommand(
            f"refused a line with the characters {bad!r}: only printable ASCII and the space, "
            "without '\"' and '\\', can go to the controller"
        )
    command = line
    if line.lstrip().startswith("@"):
        parsed = parse_request(line)
        if parsed is None:
            raise UnsafeCommand(f"refused '{line}': not a correct request '@<n> <command>'")
        command = parsed[1]
    return tuple(command.split())


def check_permitted(
    line: str, permitted: Collection[str], *, sender: str, max_words: int | None = None
) -> str:
    """Return ``line`` if its first word is in ``permitted`` and it has ``max_words`` words or
    less (None: no limit). Else raise ``UnsafeCommand``. ``sender``: the name of the tool, for
    the message."""
    try:
        words = guard_words(line)
    except UnsafeCommand as exc:
        raise UnsafeCommand(f"{sender}: {exc}") from None
    too_many = max_words is not None and len(words) > max_words
    if not words or words[0] not in permitted or too_many:
        raise UnsafeCommand(f"{sender} does not send '{' '.join(words)}'")
    return line
