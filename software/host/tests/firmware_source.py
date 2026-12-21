"""Reads the firmware source (``software/firmware/main``) as text, for the comparison with the
simulated controller (``test_sim_firmware_agree.py``). It reads only: it compiles nothing."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

FIRMWARE_MAIN = Path(__file__).resolve().parents[2] / "firmware" / "main"
#: The files that the comparison reads.
FILES = (
    "blank_logic.h", "cmdreq.h", "dump.c", "dump.h", "evring.h", "link_fmt.h", "main.c", "radar.h",
    "radar_dsp.h", "settings.c", "settings_logic.c", "shot.c", "strobe_logic.c",
    "strobe_logic.h", "watch_logic.c", "watch_logic.h",
)  # fmt: skip

_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"')
_TOKENS = re.compile(r"/\*.*?\*/|//[^\n]*|(\"(?:[^\"\\]|\\.)*\")", re.S)


@dataclass(frozen=True)
class Setting:
    """One line of the table ``DESC`` with its default."""

    name: str
    kind: str  # "u32", "float" or "sync"
    low: float
    high: float
    default: float | str


class FirmwareSource:
    """The texts of the firmware files, without comments. ``texts``: file name to content; a
    test gives a changed content."""

    def __init__(self, texts: Mapping[str, str]) -> None:
        self.texts = {
            name: _TOKENS.sub(lambda m: m.group(1) or " ", text) for name, text in texts.items()
        }
        self.defines: dict[str, str] = {}
        for text in self.texts.values():
            for m in re.finditer(r"^[ \t]*#define[ \t]+(\w+)[ \t]+(\S.*?)[ \t]*$", text, re.M):
                self.defines[m.group(1)] = m.group(2)

    def number(self, expression: str) -> float:
        """The value of a constant expression: numbers, ``#define`` names, + - * / ( )."""

        def value(m: re.Match[str]) -> str:
            return f"({self.number(self.defines[m.group(0)])})"  # KeyError: not known

        text = re.sub(r"\b(\d+(?:\.\d+)?)[uUlLfF]+\b", r"\1", expression.strip())
        text = re.sub(r"\b[A-Za-z_]\w*\b", value, text)
        if not re.fullmatch(r"[\d.\s()+\-*/]+", text):
            raise ValueError(f"not a constant expression: {expression!r}")
        result = eval(text.replace("/", "//") if "." not in text else text)  # noqa: S307
        return int(result) if result == int(result) else float(result)

    def define(self, name: str) -> float:
        return self.number(self.defines[name])

    def string_define(self, name: str) -> str:
        return strings(self.defines[name])

    def body(self, file: str, start: str) -> str:
        """The text in the braces after ``start`` (a function or an initializer)."""
        text = self.texts[file]
        pos = text.index(start)
        begin = text.index("{", pos)
        depth = 0
        for m in re.compile(r'"(?:[^"\\]|\\.)*"|[{}]').finditer(text, begin):
            if m.group(0) == "{":
                depth += 1
            elif m.group(0) == "}":
                depth -= 1
                if depth == 0:
                    return text[begin + 1 : m.start()]
        raise ValueError(f"no end of {start!r} in {file}")

    def printed(self, file: str, function: str) -> list[str]:
        """The formats of the ``cmd_printf`` calls of a function, in sequence."""
        return [
            strings(m.group(1))
            for m in re.finditer(
                r'cmd_printf\(\s*((?:"(?:[^"\\]|\\.)*"\s*)+)', self.body(file, function)
            )
        ]

    def settings(self) -> list[Setting]:
        """The table ``DESC`` of settings_logic.c with the values of ``settings_defaults``."""
        defaults = dict(
            re.findall(
                r"\.(\w+)\s*=\s*([^,]+),", self.body("settings_logic.c", "void settings_defaults")
            )
        )
        out: list[Setting] = []
        for entry in _split(self.body("settings_logic.c", "sdesc_t DESC[]")):
            macro = re.fullmatch(r"U32\((.*)\)", entry, re.S)
            if macro:
                name, low, high = _split(macro.group(1))[:3]
                kind, default = "u32", self.number(defaults[name])
                out.append(Setting(name, kind, self.number(low), self.number(high), default))
                continue
            fields = _split(entry.strip()[1:-1])
            name = strings(fields[0])
            if fields[1] == "T_FLOAT":
                low, high = fields[5], fields[6]
                value = self.number(defaults[name])
                out.append(Setting(name, "float", self.number(low), self.number(high), value))
            elif fields[1] == "T_SYNC":
                word = defaults[name].strip().removeprefix("CAMERA_SYNC_").lower()
                out.append(Setting(name, "sync", 0, 1, word))
            else:
                raise ValueError(f"unknown setting type: {entry!r}")
        return out

    def all_strings(self) -> set[str]:
        """All string literals of the files (adjacent literals are one string)."""
        return {
            strings(m.group(0))
            for text in self.texts.values()
            for m in re.finditer(r'"(?:[^"\\]|\\.)*"(?:\s*"(?:[^"\\]|\\.)*")*', text)
        }


def strings(text: str) -> str:
    """The value of one or more adjacent C string literals."""
    return "".join(_STRING.findall(text)).replace("\\n", "\n").replace('\\"', '"')


def _split(text: str) -> list[str]:
    """The parts between the commas at the top level."""
    parts, depth, part = [], 0, ""
    for token in re.findall(r'"(?:[^"\\]|\\.)*"|.', text, re.S):
        if token == "," and depth == 0:
            parts.append(part.strip())
            part = ""
            continue
        depth += (token in "({[") - (token in ")}]")
        part += token
    return [p for p in [*parts, part.strip()] if p]


def read_texts() -> dict[str, str]:
    return {name: (FIRMWARE_MAIN / name).read_text(encoding="utf-8") for name in FILES}
