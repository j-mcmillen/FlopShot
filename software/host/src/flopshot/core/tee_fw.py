"""The firmware settings of the tee watcher (contract sections 2.1 and 3; controller link 8.1).
Pure functions and one job function (``apply_firmware_settings``, in a job thread). Qt-free.

The order of the ``set`` commands is the order of the contract. If a ``set`` fails, the
settings for "off" follow, then a last ``get``: the complete "on" settings give on, the
complete "off" settings give off, anything else is ``unknown`` (the arm command must not go).

With cameras in stream mode the same job sets ``camera_sync`` to ``STREAM_CAMERA_SYNC`` (issue
#527), also when the tee watcher is off. Without it the strobe gives no flash.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from flopshot.cameras.interface import CameraMode
from flopshot.core.safety import SafeLink
from flopshot.link.client import LinkError, ack_timeout

log = logging.getLogger(__name__)

# --- Firmware settings (contract sections 2.1 and 3) --------------------------------------
#: The five settings of protocol 3 that the core sets. The design 7.2 restore skips them.
TEE_SETTINGS = ("watch_hz", "watch_flash_div", "watch_flash_width_us", "ball_gate", "ball_hold_s")
#: Contract section 7: 19 Hz and every 2nd frame lit (105.3 ms between the watch flashes,
#: 9.5 each second). The firmware refuses exactly 10 each second (div x period >= 101000 us).
WATCH_HZ = 19
WATCH_FLASH_DIV_LIT = 2
WATCH_FLASH_WIDTH_US = 12
#: Stream mode: the largest width that the firmware permits. In the trial with the real cameras
#: (issue #527) it gave 6 grey levels in the mean of the picture. docs/safety.md section 2.3 covers
#: it (the calculation has 10 flashes of 52 us each second).
WATCH_FLASH_WIDTH_STREAM_US = 40
BALL_HOLD_S = 120
#: ``camera_sync`` of a session with cameras in stream mode. These cameras give no shutter signal
#: that the controller can use: in the trials with the real cameras (issue #527) ``strobe`` gave no
#: flash at all. With ``delay`` the flashes come at a fixed time after the camera trigger.
CAMERA_SYNC = "camera_sync"
STREAM_CAMERA_SYNC = "delay"
#: The value that cameras in trigger mode need (the default of the firmware).
TRIGGER_CAMERA_SYNC = "strobe"
STREAM_SYNC_TEXT = (
    "The cameras are in stream mode and give no shutter signal: the app uses camera_sync 'delay' "
    "for this session. With 'strobe' the strobe gives no flash."
)
STREAM_OLD_FIRMWARE = (
    "The cameras are in stream mode. Then the strobe needs camera_sync 'delay', which the app sets "
    "only with firmware 0.5.0 or later. With this firmware the strobe gives no flash. Load newer "
    "firmware."
)
#: Session end: the value from before is not in the controller.
SYNC_STAYS_TEXT = (
    "The controller possibly keeps camera_sync 'delay'. Cameras in trigger mode need 'strobe'. A "
    "restart of the controller sets the default 'strobe'."
)
#: Session start in trigger mode.
SYNC_LEFT_TEXT = (
    "The controller has camera_sync 'delay', possibly from an earlier session with cameras in "
    "stream mode that did not end normally. With 'delay' the flashes ignore the shutter signals of "
    "cameras in trigger mode. The app sets camera_sync to 'strobe'."
)
#: The time-out of ``get`` and ``set`` of the tee watcher settings. Controller link 8.1: just
#: after ``stop`` the firmware waits up to 2.5 s for IDLE before the ack of a watch ``set``.
#: The time-out of the link client for these commands (4.2 s) includes this wait.
TEE_ACK_S = ack_timeout("set watch_hz 0")

OLD_FIRMWARE = "The controller firmware is older than 0.5.0"


def firmware_plan(
    on: bool, lit: bool, mode: CameraMode, current: dict[str, Any] | None
) -> list[tuple[str, int]]:
    """The ``set`` commands of the contract (section 3), in their order.

    On: ``watch_hz 0`` (only if a change), ``watch_flash_div`` (2 if lit, else 0),
    ``watch_hz`` 19, ``watch_flash_width_us`` (12 in trigger mode, 40 in stream mode),
    ``ball_gate 1``, ``ball_hold_s 120``. Stream mode without watch flashes: ``watch_hz 0`` (the
    cameras ignore the trigger, thus only the flashes are of use). Off: ``ball_gate
    0``, ``watch_hz 0``, ``watch_flash_div 0``, each only if a change (the defaults of the
    firmware are off: a session without the tee watcher sends nothing more than ``get``).
    """
    if not on:
        return [(n, v) for n, v in off_values().items() if current is None or current.get(n) != v]
    plan: list[tuple[str, int]] = []
    if current is None or current.get("watch_hz") != 0:
        plan.append(("watch_hz", 0))
    plan += list(on_values(lit, mode).items())
    return plan


def on_values(lit: bool, mode: CameraMode) -> dict[str, int]:
    """The complete firmware settings of the tee watcher on (in the order of the contract)."""
    stream = mode == "stream"
    hz = 0 if stream and not lit else WATCH_HZ
    return {
        "watch_flash_div": WATCH_FLASH_DIV_LIT if lit and hz else 0,
        "watch_hz": hz,
        "watch_flash_width_us": WATCH_FLASH_WIDTH_STREAM_US
        if stream and lit
        else WATCH_FLASH_WIDTH_US,
        "ball_gate": 1,
        "ball_hold_s": BALL_HOLD_S,
    }


def off_values() -> dict[str, int]:
    """The firmware settings of the tee watcher off: no gate, no watch frames or flashes."""
    return {"ball_gate": 0, "watch_hz": 0, "watch_flash_div": 0}


def _matches(settings: dict[str, Any] | None, wanted: Mapping[str, object]) -> bool:
    return settings is not None and all(settings.get(k) == v for k, v in wanted.items())


@dataclass(frozen=True, slots=True)
class TeeWant:
    """What the core wants from the firmware for the next arm (made in the core thread)."""

    on: bool
    lit: bool
    mode: CameraMode
    reason: str  # why off ("" when on)
    boot_id: int | None
    #: ``camera_sync`` for cameras in stream mode; None: the app does not change it.
    sync: str | None = None
    #: The arm is only for the setup light (issue #557, ``core/watch_light.py``): the same settings
    #: as with the tee watcher on, but the gate never opens.
    light: bool = False

    @property
    def key(self) -> tuple[Any, ...]:
        """The parts that the firmware settings depend on."""
        return self.boot_id, self.on, self.lit, self.mode, self.sync, self.light


@dataclass(frozen=True, slots=True)
class TeePrep:
    """The result of the firmware settings: ``on`` is True only if the firmware has the
    complete "on" settings. ``unknown``: a ``set`` failed and the last ``get`` did not show
    the complete "on" or "off" settings (the arm must not go)."""

    want: TeeWant
    on: bool
    reason: str
    #: (name, value, ok, text, old value) for each ``set``.
    sent: tuple[tuple[str, int | str, bool, str, Any], ...] = ()
    settings: dict[str, Any] | None = None
    unknown: bool = False
    #: The job stopped before the end (a stop intention, the session end): the settings of
    #: the controller can be a mix; the core sends them again in IDLE.
    cancelled: bool = False


def _get(link: SafeLink) -> dict[str, Any] | None:
    reply = link.request("get", TEE_ACK_S)
    if not reply.ok or reply.ack.settings is None:
        return None
    return dict(reply.ack.settings)


#: ``_send_plan``: a stop came, the session ends (``stop`` is the last command), or an arm job
#: sends the settings in place of the job for IDLE.
_CANCELLED = "Cancelled: a stop or an arm came, or the session ends."


def apply_firmware_settings(
    link: SafeLink, want: TeeWant, cancel: Callable[[], bool] = lambda: False
) -> TeePrep:
    """``get``, then the ``set`` commands of ``firmware_plan`` (job thread). Never raises.
    ``cancel``: checked before each ``set`` (a stop intention, the session end: ``stop`` is
    the last command). A cancelled job gives ``cancelled`` True.

    If a ``set`` fails (refused, no ack, an error) with the tee watcher on, the core sends the
    settings for "off" (the gate must not block the shots of an arm without the tee watcher).
    Then a last ``get``: the complete "on" settings give on, the complete "off" settings give
    off, anything else (or no answer) gives ``unknown``.
    """
    sent: list[tuple[str, int | str, bool, str, Any]] = []
    current: dict[str, Any] | None = None
    reason = ""
    try:
        current = _get(link)
        if current is not None and "ball_gate" not in current:
            return TeePrep(want, False, OLD_FIRMWARE, (), current)
        plan: list[tuple[str, int | str]] = []
        if want.sync is not None and (current is None or current.get(CAMERA_SYNC) != want.sync):
            plan.append((CAMERA_SYNC, want.sync))
        plan += firmware_plan(want.on, want.lit, want.mode, current)
        failed = _send_plan(link, plan, current, sent, cancel, stop_at_refusal=True)
        if failed is None:
            return TeePrep(want, want.on, want.reason, tuple(sent), current)
        if failed == _CANCELLED:
            return TeePrep(want, False, _CANCELLED, tuple(sent), current, cancelled=True)
        reason = failed
        if want.on:
            off = firmware_plan(False, False, want.mode, current)
            if _send_plan(link, off, current, sent, cancel, stop_at_refusal=False) == _CANCELLED:
                return TeePrep(want, False, _CANCELLED, tuple(sent), current, cancelled=True)
    except Exception as exc:  # a job must not raise: the last ``get`` decides
        if not isinstance(exc, LinkError | OSError):
            log.exception("tee watcher settings")
        reason = reason or f"The tee watcher settings were not sent: {exc}"
    if cancel():
        return TeePrep(want, False, _CANCELLED, tuple(sent), current, cancelled=True)
    return _confirm(link, want, reason, sent, current)


def _send_plan(
    link: SafeLink,
    plan: Sequence[tuple[str, int | str]],
    current: dict[str, Any] | None,
    sent: list[tuple[str, int | str, bool, str, Any]],
    cancel: Callable[[], bool],
    *,
    stop_at_refusal: bool,
) -> str | None:
    """Send the ``set`` commands. None if all were done; else the reason of the first
    failure, or ``_CANCELLED``. A link error (no ack) always ends the plan."""
    failure: str | None = None
    for name, value in plan:
        if cancel():
            return _CANCELLED
        old = None if current is None else current.get(name)
        command = f"set {name} {value}"
        try:
            r = link.request(command, TEE_ACK_S)
        except (LinkError, OSError) as exc:
            sent.append((name, value, False, str(exc), old))
            return failure or f"No answer to '{command}': {exc}"
        sent.append((name, value, r.ok, r.text, old))
        if r.ok:
            if current is not None:
                current[name] = value
            continue
        failure = failure or f"The controller refused '{command}': {r.text}"
        if stop_at_refusal:
            return failure
    return failure


def _confirm(
    link: SafeLink,
    want: TeeWant,
    reason: str,
    sent: list[tuple[str, int | str, bool, str, Any]],
    current: dict[str, Any] | None,
) -> TeePrep:
    """After a failed ``set``: a last ``get`` decides (contract: nothing arms with unknown
    watch or gate settings)."""
    try:
        final = _get(link)
    except Exception as exc:  # the job must not raise
        final = None
        reason = f"{reason} The last 'get' failed: {exc}"
    if final is not None and want.sync is not None and final.get(CAMERA_SYNC) != want.sync:
        text = f"{reason} {STREAM_SYNC_TEXT} The controller does not have this value."
        text = f"{text.strip()} The app did not arm. Push R to arm again."
        return TeePrep(want, False, text, tuple(sent), final, unknown=True)
    if final is not None and want.on and _matches(final, on_values(want.lit, want.mode)):
        return TeePrep(want, True, "", tuple(sent), final)
    if final is not None and _matches(final, off_values()):
        return TeePrep(want, False, reason or want.reason, tuple(sent), final)
    text = (
        f"{reason} The watch and gate settings of the controller are not known. The app did "
        "not arm. Push R to arm again."
    )
    return TeePrep(want, False, text.strip(), tuple(sent), final or current, unknown=True)
