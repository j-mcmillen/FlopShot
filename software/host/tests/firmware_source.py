"""Reads the firmware source (``software/firmware/main``) as text, for the comparison with the
simulated controller (``test_sim_firmware_agree.py``, ``test_firmware_contract.py``). It reads
only: it compiles nothing."""

from __future__ import annotations

import contextlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

FIRMWARE_MAIN = Path(__file__).resolve().parents[2] / "firmware" / "main"
#: The files that the comparison reads.
FILES = (
    "blank_logic.h", "cal_logic.c", "cal_logic.h", "club_logic.c", "club_logic.h", "cmdline.c",
    "cmdreq.h", "dump.c", "dump.h", "evring.h", "link.c", "link_fmt.c", "link_fmt.h", "main.c",
    "radar.h", "radar_dsp.h", "radar_speed.c", "radar_speed.h", "settings.c", "settings.h",
    "settings_logic.c", "shot.c", "strobe.c", "strobe_logic.c", "strobe_logic.h", "watch_logic.c",
    "watch_logic.h",
)  # fmt: skip

_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"')
_CAST = re.compile(r"^\((?:unsigned|int|long long)\)\s*")
_FIELD = re.compile(r"%(?:%|[-+0]*\d*[a-z]+)")
#: One string: one or more adjacent literals.
_LITERALS = re.compile(r'"(?:[^"\\]|\\.)*"(?:\s*"(?:[^"\\]|\\.)*")*')
_TOKENS = re.compile(r"/\*.*?\*/|//[^\n]*|(\"(?:[^\"\\]|\\.)*\")", re.S)


@dataclass(frozen=True)
class Setting:
    """One line of the table ``DESC`` with its default."""

    name: str
    kind: str  # "u32", "i32", "float" or "sync"
    low: float
    high: float
    default: float | str
    unit: str = ""
    help: str = ""


class FirmwareSource:
    """The texts of the firmware files, without comments. ``texts``: file name to content; a
    test gives a changed content."""

    def __init__(self, texts: Mapping[str, str]) -> None:
        self.texts = {
            name: _TOKENS.sub(lambda m: m.group(1) or " ", text) for name, text in texts.items()
        }
        self.defines: dict[str, str] = {}
        #: The names with two different values. The parser does not read ``#if``, so it does not
        #: know which value the compiler uses.
        self.ambiguous: dict[str, list[str]] = {}
        pattern = re.compile(r"^[ \t]*#[ \t]*define[ \t]+(\w+)[ \t]+(\S.*?)[ \t]*$", re.M)
        for text in self.texts.values():
            for m in pattern.finditer(text):
                name, value = m.group(1), " ".join(m.group(2).split())
                first = self.defines.setdefault(name, value)
                if value != first:
                    self.ambiguous.setdefault(name, [first]).append(value)

    def _define_text(self, name: str) -> str:
        """The text of a ``#define``. ``KeyError``: not known (possibly a file that is not in
        ``FILES``)."""
        if name in self.ambiguous:
            raise ValueError(f"#define {name} has different values: {self.ambiguous[name]}")
        if name not in self.defines:
            raise KeyError(f"no #define {name} in the files of FILES (firmware_source.py)")
        return self.defines[name]

    def number(self, expression: str) -> float:
        """The value of a constant expression: numbers, ``#define`` names, + - * / ( )."""

        def value(m: re.Match[str]) -> str:
            return f"({self.number(self._define_text(m.group(0)))})"

        text = re.sub(r"\b(\d+(?:\.\d+)?)[uUlLfF]+\b", r"\1", expression.strip())
        text = re.sub(r"\b[A-Za-z_]\w*\b", value, text)
        if not re.fullmatch(r"[\d.\s()+\-*/]+", text):
            raise ValueError(f"not a constant expression: {expression!r}")
        result = eval(text.replace("/", "//") if "." not in text else text)  # noqa: S307
        return int(result) if result == int(result) else float(result)

    def define(self, name: str) -> float:
        return self.number(self._define_text(name))

    def string_define(self, name: str) -> str:
        return strings(self._define_text(name))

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

    def print_calls(self, file: str, function: str) -> list[tuple[str, ...]]:
        """Each call of a function with ``print`` in its name, in sequence: the name of the
        function, then the arguments (a string literal: its value; without casts)."""
        text = self.body(file, function)
        out: list[tuple[str, ...]] = []
        for m in re.finditer(r'"(?:[^"\\]|\\.)*"|\b(\w*print\w*)\s*\(', text):
            if m.group(1) is None:
                continue
            args = _split(_in_brackets(text, m.end()))
            args = [strings(a) if a.startswith('"') else _CAST.sub("", a) for a in args]
            out.append((m.group(1), *args))
        return out

    def printed_texts(self, file: str, function: str) -> list[str]:
        """The texts that the ``cmd_printf`` calls of a function give, in sequence. A format is
        filled with the values of its arguments if each argument is a constant expression
        (``#define`` names). A call with a different argument gives the format itself."""
        out: list[str] = []
        for name, *args in self.print_calls(file, function):
            if name != "cmd_printf":
                continue
            text, values = args[0], args[1:]
            fields = [f for f in _FIELD.findall(text) if f != "%%"]
            if len(fields) != len(values):
                raise ValueError(f"{file} {function}: {len(values)} values for {text!r}")
            with contextlib.suppress(KeyError):  # a variable: the format stays
                text = text % tuple(self.number(v) for v in values)
            out.append(text)
        return out

    def number_ranges(self, file: str, function: str) -> list[tuple[float, float]]:
        """The limits of the ``settings_parse_u32`` calls of a function, in sequence."""
        body = self.body(file, function)
        out: list[tuple[float, float]] = []
        for m in re.finditer(r"\bsettings_parse_u32\s*\(", body):
            _, low, high, _ = _split(_in_brackets(body, m.end()))
            out.append((self.number(low), self.number(high)))
        return out

    def names_of_switch(self, file: str, function: str) -> dict[str, str]:
        """The texts that a function gives with ``case X: return "text";``."""
        pattern = r'(?:case\s+(\w+)|(default))\s*:\s*return\s+"([^"]*)"'
        found = re.findall(pattern, self.body(file, function))
        return {case or default: text for case, default, text in found}

    def settings(self) -> list[Setting]:
        """The table ``DESC`` of settings_logic.c with the values of ``settings_defaults``."""
        defaults = dict(
            re.findall(
                r"\.(\w+)\s*=\s*([^,]+),", self.body("settings_logic.c", "void settings_defaults")
            )
        )
        out: list[Setting] = []
        for entry in _split(self.body("settings_logic.c", "sdesc_t DESC[]")):
            macro = re.fullmatch(r"([UI]32)\((.*)\)", entry, re.S)
            if macro:
                name, low, high, unit, text = _split(macro.group(2))
                kind, default = macro.group(1).lower(), self.number(defaults[name])
                limits = (self.number(low), self.number(high))
                out.append(Setting(name, kind, *limits, default, strings(unit), strings(text)))
                continue
            fields = _split(entry.strip()[1:-1])
            name = strings(fields[0])
            words = (strings(fields[7]), strings(fields[8]))  # the unit and the help
            if fields[1] == "T_FLOAT":
                low, high = fields[5], fields[6]
                value = self.number(defaults[name])
                limits = (self.number(low), self.number(high))
                out.append(Setting(name, "float", *limits, value, *words))
            elif fields[1] == "T_SYNC":
                word = defaults[name].strip().removeprefix("CAMERA_SYNC_").lower()
                out.append(Setting(name, "sync", 0, 1, word, *words))
            else:
                raise ValueError(f"unknown setting type: {entry!r}")
        return out

    def literal(self, file: str, function: str, start: str) -> str:
        """The one string literal of a function that starts with ``start`` (adjacent literals are
        one string), without the line end. ``KeyError``: not there, or more than one."""
        found = {
            strings(m.group(0)).removesuffix("\n")
            for m in _LITERALS.finditer(_without_asserts(self.body(file, function)))
        }
        found = {text for text in found if text.startswith(start)}
        if len(found) != 1:
            raise KeyError(f"{len(found)} texts {start!r}... in {function!r} of {file}")
        return found.pop()

    def all_strings(self) -> set[str]:
        """All string literals of the files (adjacent literals are one string), without the
        messages of ``_Static_assert``: the console never sends them."""
        return {
            strings(m.group(0))
            for text in map(_without_asserts, self.texts.values())
            for m in _LITERALS.finditer(text)
        }


def strings(text: str) -> str:
    """The value of one or more adjacent C string literals."""
    return "".join(_STRING.findall(text)).replace("\\n", "\n").replace('\\"', '"')


def _without_asserts(text: str) -> str:
    """``text`` without its ``_Static_assert(...)`` declarations."""
    out, pos = "", 0
    for m in re.finditer(r"\b_Static_assert\s*\(", text):
        out += text[pos : m.start()]
        pos = m.end() + len(_in_brackets(text, m.end())) + 1
    return out + text[pos:]


def _in_brackets(text: str, begin: int) -> str:
    """The text from ``begin`` (after an open bracket) to the bracket that closes it."""
    depth = 1
    for m in re.compile(r'"(?:[^"\\]|\\.)*"|[()]').finditer(text, begin):
        depth += (m.group(0) == "(") - (m.group(0) == ")")
        if depth == 0:
            return text[begin : m.start()]
    raise ValueError("no end of the bracket")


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
