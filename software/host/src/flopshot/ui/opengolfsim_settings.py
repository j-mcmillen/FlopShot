"""OpenGolfSim output settings on the UI side (issue #61). No Qt widgets.

The OpenGolfSim tab of the settings window (``ui/opengolfsim_panel.py``) sends the output
configuration with ``SetOpenGolfSim(OpenGolfSimConfig)`` and the test shot with
``TestOpenGolfSim(TEST_SHOT)``. The rule of the values and the transport are in
``flopshot.output`` (docs/opengolfsim-output.md, sections 4 and 5).

This module has:

- ``OgsSettings``: the values of the tab (host, port, the switches). The preference store
  (QSettings) keeps them for the next start of the app (``load_settings``, ``save_settings``).
  The store never keeps "on": the output starts off at each start of the app, except with the
  option ``--opengolfsim`` of ``flopshot``.
- ``parse_endpoint`` and ``make_config``: the check of the typed values with
  ``validate_endpoint`` of the output. A bad value gives a text for the user and no command.
- The texts of the status area: the connection state in words (``connection_state``,
  ``connection_view``) and the last sent shot (``shot_text``).
"""

from __future__ import annotations

import contextlib
import ipaddress
import json
import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any, Protocol

from flopshot.output.integration import OpenGolfSimConfig, OpenGolfSimShotOutcome
from flopshot.output.opengolfsim import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    RECONNECT_INTERVAL_S,
    RECONNECT_MAX_S,
    OpenGolfSimShot,
    validate_endpoint,
)
from flopshot.output.shotvalues import (
    DEFAULT_SPIN_IF_NONE,
    DEFAULT_SPIN_RPM,
    MAX_SPIN_RPM,
    MPS_PER_MPH,
    SPIN_IF_NONE_DEFAULT,
    SPIN_IF_NONE_POLICIES,
    SPIN_IF_NONE_REFUSE,
    SPIN_IF_NONE_ZERO,
)

log = logging.getLogger(__name__)

#: The key of the OpenGolfSim settings in the preference store (QSettings).
STORE_KEY = "opengolfsim"

#: The test shot of the button "Send test shot": the example shot of
#: docs/opengolfsim-output.md section 2 (150 mph, VLA 12.5 degrees, HLA 0, 2500 rpm, axis 0).
TEST_SHOT = OpenGolfSimShot(
    ball_speed_mph=150.0,
    vertical_launch_angle_deg=12.5,
    horizontal_launch_angle_deg=0.0,
    spin_speed_rpm=2500.0,
    spin_axis_deg=0.0,
)

#: The choices of "When a shot has no spin" (``OpenGolfSimConfig.spin_if_none``), in order.
SPIN_CHOICES: tuple[tuple[str, str], ...] = (
    (SPIN_IF_NONE_REFUSE, "Do not send"),
    (SPIN_IF_NONE_DEFAULT, "Send a default spin"),
    (SPIN_IF_NONE_ZERO, "Send 0 rpm"),
)

#: The one line about the live shots. It goes when the app runs the analysis after a
#: capture (Vision 5): remove this constant and its label in ui/opengolfsim_panel.py.
LIVE_NOT_SENT_YET_TEXT = (
    "Live shots are not sent yet: the app does not analyse a shot after the capture "
    "(Vision 5). Today, send a shot with the button Send test shot, or send a recorded "
    "session with the command flopshot-opengolfsim-send."
)

ESTIMATED_TIP = (
    "Also send estimated values (ball speed, launch angles, spin). Most shots are estimated "
    "today. Off: only measured values go."
)
SPIN_TIP = (
    "A shot gets its spin from the spin model, and the spin model needs the club. Select a "
    "club in the main window (keys 1 to 9, 0 or C). Without a club the shot has no spin."
)
SPIN_HINT_TEXT = "Select a club in the main window: the club gives the spin of a shot."
HLA_HINT_TEXT = (
    "A shot without a measured direction goes with HLA 0. The status then shows the note "
    "'direction not measured: sent as 0'."
)
TEST_SHOT_TIP = (
    "OpenGolfSim plays the test shot as a real shot: it goes into the OpenGolfSim session "
    "(its shot list, and the score of a round on a course). Use the practice range."
)
REMOTE_HOST_TEXT = (
    "This host is not this computer. The shot data goes to another computer on the network."
)
PORT_ERROR_TEXT = "The port is a number from 1 to 65535"
NO_SESSION_TEXT = "No session: the app connects when a session starts."
RETRY_TEXT = (
    f"The app tries again: first after {RECONNECT_INTERVAL_S:g} s, then the wait doubles up "
    f"to {RECONNECT_MAX_S:g} s."
)

#: The connection states of the status area (``connection_view``).
OFF = "off"
NO_SESSION = "no session"
CONNECTING = "connecting"
CONNECTED = "connected"
DISCONNECTED = "disconnected"

#: The states of ``OpenGolfSimSnapshot.state`` that tell the connection.
_CONNECTING_STATES = ("starting", "connecting")
_OFF_STATES = ("disabled", "closed")


class Store(Protocol):
    """The part of ``QSettings`` that this module uses."""

    def value(self, key: str) -> Any: ...

    def setValue(self, key: str, value: Any) -> None: ...  # noqa: N802 (Qt name)

    def sync(self) -> None: ...


# ---------------------------------------------------------------- the settings


@dataclass(frozen=True, slots=True)
class OgsSettings:
    """The values of the OpenGolfSim tab. ``port`` is a number; the tab checks the text."""

    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    allow_estimated: bool = True
    spin_if_none: str = DEFAULT_SPIN_IF_NONE
    spin_default_rpm: float = DEFAULT_SPIN_RPM


def settings_to_text(settings: OgsSettings) -> str:
    return json.dumps(
        {
            "host": settings.host,
            "port": settings.port,
            "allow_estimated": settings.allow_estimated,
            "spin_if_none": settings.spin_if_none,
            "spin_default_rpm": settings.spin_default_rpm,
        }
    )


def settings_from_text(text: Any) -> OgsSettings:
    """The settings of ``settings_to_text``. A bad or missing value gives its default."""
    out = OgsSettings()
    if not isinstance(text, str) or not text.strip():
        return out
    try:
        raw = json.loads(text)
    except ValueError:
        log.warning("the stored OpenGolfSim settings are damaged: the defaults are used")
        return out
    if not isinstance(raw, Mapping):
        return out
    changes: dict[str, Any] = {}
    host, port = raw.get("host"), raw.get("port")
    with contextlib.suppress(ValueError):
        changes["host"], changes["port"] = validate_endpoint(host, port)  # type: ignore[arg-type]
    if isinstance(raw.get("allow_estimated"), bool):
        changes["allow_estimated"] = raw["allow_estimated"]
    if raw.get("spin_if_none") in SPIN_IF_NONE_POLICIES:
        changes["spin_if_none"] = raw["spin_if_none"]
    rpm = raw.get("spin_default_rpm")
    if (
        isinstance(rpm, int | float)
        and not isinstance(rpm, bool)
        and math.isfinite(rpm)
        and 0 <= rpm <= MAX_SPIN_RPM
    ):
        changes["spin_default_rpm"] = float(rpm)
    return replace(out, **changes)


def load_settings(store: Store | None) -> OgsSettings:
    if store is None:
        return OgsSettings()
    return settings_from_text(store.value(STORE_KEY))


def save_settings(store: Store | None, settings: OgsSettings) -> None:
    if store is None:
        return
    store.setValue(STORE_KEY, settings_to_text(settings))
    store.sync()


# ---------------------------------------------------------------- checks of typed values


def parse_endpoint(host_text: str, port_text: str) -> tuple[str, int]:
    """The host and the port of the typed texts. ``ValueError`` with a text for the user.

    The port is ASCII digits only (``str.isdigit`` also accepts "²" and other digits, which
    ``int`` refuses with a Python message)."""
    text = port_text.strip()
    if not (text.isascii() and text.isdigit()) or not 1 <= int(text) <= 65535:
        raise ValueError(PORT_ERROR_TEXT)
    return validate_endpoint(host_text, int(text))


def make_config(settings: OgsSettings, enabled: bool) -> OpenGolfSimConfig:
    """The configuration of ``SetOpenGolfSim``. ``ValueError`` for a bad value."""
    return OpenGolfSimConfig(
        enabled=enabled,
        host=settings.host,
        port=settings.port,
        allow_estimated=settings.allow_estimated,
        spin_if_none=settings.spin_if_none,
        spin_default_rpm=float(settings.spin_default_rpm),
    )


def is_local_host(host: str) -> bool:
    """True for a name or an address of this computer (loopback)."""
    name = host.strip().lower().strip("[]")
    if name == "localhost" or name.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


# ---------------------------------------------------------------- texts of the status area


def connection_state(status: Any, previous: str) -> str:
    """The connection state of an ``OpenGolfSimStatus`` (``previous``: the state before it).

    The snapshot states "sent", "skipped" and "error" do not tell the connection: then
    ``connected`` tells it, and a connection that was there and is lost is "disconnected"."""
    if status is None or not getattr(status, "enabled", False):
        return OFF
    state = getattr(status, "state", "")
    if state in _OFF_STATES:
        return OFF
    if state == "connected" or getattr(status, "connected", False):
        return CONNECTED
    if state in _CONNECTING_STATES:
        return CONNECTING
    if state == "disconnected":
        return DISCONNECTED
    if previous == CONNECTED:
        return DISCONNECTED
    return previous if previous in (CONNECTING, DISCONNECTED) else CONNECTING


def disconnect_reason(status: Any) -> str:
    """The reason of a lost connection, for example "connection refused"."""
    for text in (getattr(status, "text", None), getattr(status, "last_error", None)):
        if isinstance(text, str) and "disconnected:" in text:
            return text.split("disconnected:", 1)[1].strip().rstrip(".")
    error = getattr(status, "last_error", None)
    if isinstance(error, str) and error:
        return error.removeprefix("OpenGolfSim").strip(" :").rstrip(".")
    return "no connection"


def connection_view(state: str, host: str, port: int, reason: str = "") -> tuple[str, str, str]:
    """The badge text, the colour name and the detail text of a connection state.

    Colour names: "off", "busy", "ok", "fail" (ui/opengolfsim_panel.py maps them to the colours
    of ui/style.py)."""
    where = f"{host}:{port}"
    if state == CONNECTED:
        return "CONNECTED", "ok", f"Connected to OpenGolfSim at {where}."
    if state == CONNECTING:
        return "CONNECTING", "busy", f"Connecting to OpenGolfSim at {where}..."
    if state == DISCONNECTED:
        why = f": {reason}" if reason else ""
        return "DISCONNECTED", "fail", f"Not connected to {where}{why}. {RETRY_TEXT}"
    if state == NO_SESSION:
        return "NO SESSION", "off", NO_SESSION_TEXT
    return "OFF", "off", "OpenGolfSim output is off. Nothing is sent."


def shot_values_text(shot: OpenGolfSimShot) -> str:
    """``150.0 mph (67.1 m/s), VLA 12.5°, HLA 0.0°, spin 2500 rpm, spin axis 0.0°``."""
    mps = float(shot.ball_speed_mph) * MPS_PER_MPH
    return (
        f"{shot.ball_speed_mph:.1f} mph ({mps:.1f} m/s), "
        f"VLA {shot.vertical_launch_angle_deg:.1f}°, "
        f"HLA {shot.horizontal_launch_angle_deg:.1f}°, "
        f"spin {shot.spin_speed_rpm:.0f} rpm, "
        f"spin axis {shot.spin_axis_deg:.1f}°"
    )


TEST_SHOT_TEXT = f"Test shot: {shot_values_text(TEST_SHOT)}."


def shot_text(sent: OpenGolfSimShotOutcome | None) -> str:
    """The text of "Last shot sent": the values and the notes of the shot that went
    (``OpenGolfSimStatus.last_sent_shot``), never values of the settings of now."""
    if sent is None:
        return "No shot sent yet."
    name = "Test shot" if sent.is_test_shot else f"Record {sent.record}"
    text = f"{name}: {shot_values_text(sent.shot)}."
    if sent.notes:
        text += " Notes: " + "; ".join(sent.notes) + "."
    answer = answer_of(sent.outcome)
    if answer:
        text += f" OpenGolfSim: {answer}."
    return text


def answer_of(outcome: str) -> str:
    """The answer of OpenGolfSim in the outcome text of a sent shot, for example "shot
    echoed" for "sent: shot echoed"."""
    if outcome.startswith("sent: "):
        return outcome.removeprefix("sent: ").rstrip(".")
    if outcome.startswith("sent (no acknowledgement)"):
        return "no acknowledgement"
    return ""


TEST_SHOT_QUEUED_TEXT = (
    "Test shot queued. OpenGolfSim plays it as a real shot in its session "
    f"({shot_values_text(TEST_SHOT)})."
)


def result_of_test_shot(outcome: OpenGolfSimShotOutcome) -> str:
    """The result of the button "Send test shot" (``OpenGolfSimStatus.last_test_shot``)."""
    if outcome.sent:
        answer = answer_of(outcome.outcome)
        return "Test shot sent." + (f" OpenGolfSim: {answer}." if answer else "")
    return f"Test shot not sent: {outcome.outcome.rstrip('.')}."


def result_text(result: Mapping[str, Any] | None) -> str:
    """The result event of OpenGolfSim (``last_result``): ``carry 212.2, total 230.6, ...``."""
    if not result:
        return ""
    parts = []
    for key, value in result.items():
        if isinstance(value, int | float) and not isinstance(value, bool):
            parts.append(f"{key} {value:g}")
    return ", ".join(parts)
