"""Tee watcher settings on the UI side (issues #53 and #54). No Qt widgets.

The UI sends the tee watcher settings with ``SetTeeWatch(enabled, config)``: the page of the step
"Tee zones" and the page Settings (on/off, watch flashes, still time). Each window starts
from the same base (``base_tee_watch``):

1. the ``SetTeeWatch`` that the app sent in this session, or the kept settings that the core
   applied at the start (``AppProxy.tee_watch``), else
2. the last ``SetTeeWatch`` that the app sent in an earlier session (``AppProxy.
   remembered_tee_watch``, kept in the preference store), else
3. the default: off, no zones.

The proxy also takes the settings that the core reports (``TeeEvent.saved_config``), for
example for a session that the app opens again (review finding m5): they count as sent in this
session. They have also the zones that the core does not use now (``unused_zones_text``), thus
an edit of another value does not lose a zone.

A new session of the real unit starts with the remembered settings (issue #555, decision D7):
the factory of ui/app.py gives them to the core in ``SessionParams.tee_watch``. The core uses a
zone only after its camera connected with the same rotation and image size, and it reports the
settings with ``TeeEvent.kept``: nobody examined the zones in this session (``KeptTeeWatch``).
This does not arm. A simulated session does not get them, and it keeps its own settings
(``SimStore`` of ui/app.py). The pages Settings and Setup do not turn the tee watcher on
with zones that the core does not have (review finding m3): the user must check them on the page
Tee zones and push a button of it. The two use ``apply_options``.

The record texts: the ``tee`` object of a record (shot-record-format.md, new optional object)
and the automatic false-trigger report (history source "auto").
"""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields, replace
from typing import Any, Protocol

from flopshot.core.commands import SetTeeWatch
from flopshot.teewatch.limits import checked_config, checked_rotation, checked_size
from flopshot.teewatch.types import CameraId, TeeWatchConfig, TeeZone

log = logging.getLogger(__name__)

CAMERA_IDS: tuple[CameraId, ...] = ("a", "b")
#: The key of the remembered settings in the preference store (QSettings).
STORE_KEY = "tee_watch"
#: Still time of the page Settings (owner: 1 s). The detector uses the same range.
STILL_MIN_S = 0.5
STILL_MAX_S = 3.0
STILL_DEFAULT_S = 1.0
#: History source of the automatic false-trigger report (contract section 3).
AUTO_SOURCE = "auto"

NEXT_ARM_TEXT = "The tee watcher settings apply at the next arm."
#: In an arm that uses the tee watcher, the zones operate at once: only the firmware settings wait.
FLASH_NEXT_ARM_TEXT = "The flash settings apply at the next arm."
#: A new zone in an arm that uses the tee watcher: the detector is in the app.
ZONES_NOW_TEXT = (
    "The strobe stays armed. The app looks for the ball in the new zones at once. The gate can "
    "then open: a hit starts a shot."
)
#: With an open ball gate there are no watch frames (firmware R13): the gate stays open until a shot
#: or the end of its time.
GATE_STAYS_TEXT = (
    "The strobe stays armed, and the ball gate stays open for now: a hit starts a shot. The app "
    "looks for the ball in the new zones when the gate is closed again."
)
#: The still time is a value of the detector in the app, not of the firmware.
STILL_NOW_TEXT = "The still time operates at once, also while the strobe is armed."
STILL_LATER_TEXT = "The still time operates when the tee watcher is on."
#: The core stops the strobe when the tee watcher goes off while the present arm uses it
#: (``arm_uses_tee_watcher``): the page Setup before the click, and each window after it.
STOPS_TEXT = "This stops the strobe. Push R to arm again."
CANNOT_STOP_TEXT = "The controller is not connected: the app cannot stop the strobe now."
#: The answers of ``apply_options`` that send nothing.
NO_ZONE_TEXT = "Set a tee zone on the page Tee zones first. Nothing is sent."
REMEMBERED_ON_TEXT = (
    "The tee zones are from an earlier session. Check them on the page Tee zones and push "
    '"The zones are correct". Then turn the tee watcher on. Nothing is sent.'
)
REMEMBERED_KEPT_TEXT = (
    "Kept for the next Save of the tee zones on the page Tee zones. The tee watcher stays off."
)
NOT_SENT_TEXT = "No session: not sent."


class Store(Protocol):
    """The part of ``QSettings`` that this module uses."""

    def value(self, key: str) -> Any: ...

    def setValue(self, key: str, value: Any) -> None: ...  # noqa: N802 (Qt name)

    def sync(self) -> None: ...


# ---------------------------------------------------------------- JSON of the settings


def config_to_json(config: TeeWatchConfig) -> dict[str, Any]:
    """All fields of the config; the zones as ``{"a": {"cx": .., "cy": .., "r": ..}}``, the
    measured ball radius as ``{"a": 18.2}``, the image sizes as ``{"a": [1280, 800]}``."""
    out: dict[str, Any] = {}
    for f in fields(config):
        value = getattr(config, f.name)
        if f.name == "zones":
            out["zones"] = {
                cam: {"cx": zone.cx, "cy": zone.cy, "r": zone.r} for cam, zone in value.items()
            }
        elif f.name == "ball_r_ref_px":
            out[f.name] = {cam: float(r) for cam, r in value.items()}
        elif f.name == "image_sizes":
            out[f.name] = {cam: [int(size[0]), int(size[1])] for cam, size in value.items()}
        elif f.name == "rotations":
            out[f.name] = {cam: int(rotation) for cam, rotation in value.items()}
        else:
            out[f.name] = value
    return out


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def zone_from_json(raw: Any) -> TeeZone | None:
    """A zone with a finite centre and a radius above 0, else None."""
    if not isinstance(raw, Mapping):
        return None
    cx, cy, r = (_number(raw.get(k)) for k in ("cx", "cy", "r"))
    if cx is None or cy is None or r is None or r <= 0:
        return None
    return TeeZone(cx, cy, r)


def config_from_json(raw: Any) -> TeeWatchConfig:
    """The config of ``config_to_json``. Unknown or bad values give the default value; a
    value out of its range is clamped (``flopshot.teewatch.limits``, review finding m2)."""
    config = TeeWatchConfig()
    if not isinstance(raw, Mapping):
        return config
    changes: dict[str, Any] = {}
    zones_raw = raw.get("zones")
    if isinstance(zones_raw, Mapping):
        zones: dict[CameraId, TeeZone] = {}
        for cam in CAMERA_IDS:
            zone = zone_from_json(zones_raw.get(cam))
            if zone is not None:
                zones[cam] = zone
        changes["zones"] = zones
    refs_raw = raw.get("ball_r_ref_px")
    if isinstance(refs_raw, Mapping):
        refs: dict[CameraId, float] = {}
        for cam in CAMERA_IDS:
            r = _number(refs_raw.get(cam))
            if r is not None and r > 0:
                refs[cam] = r
        changes["ball_r_ref_px"] = refs
    sizes_raw = raw.get("image_sizes")
    if isinstance(sizes_raw, Mapping):
        sizes: dict[CameraId, tuple[int, int]] = {}
        for cam in CAMERA_IDS:
            size = checked_size(sizes_raw.get(cam))
            if size is not None:
                sizes[cam] = size
        changes["image_sizes"] = sizes
    rotations_raw = raw.get("rotations")
    if isinstance(rotations_raw, Mapping):
        rotations: dict[CameraId, int] = {}
        for cam in CAMERA_IDS:
            rotation = checked_rotation(rotations_raw.get(cam))
            if rotation is not None:
                rotations[cam] = rotation
        changes["rotations"] = rotations
    for f in fields(config):
        if f.name in ("zones", "ball_r_ref_px", "image_sizes", "rotations") or f.name not in raw:
            continue
        default = getattr(config, f.name)
        value = raw[f.name]
        if isinstance(default, bool):
            if isinstance(value, bool):
                changes[f.name] = value
        elif isinstance(default, int | float):
            number = _number(value)
            if number is not None:
                changes[f.name] = number
    checked, problems = checked_config(replace(config, **changes))
    for problem in problems:
        log.warning("remembered tee watcher settings: %s", problem)
    return checked


def tee_watch_to_text(value: SetTeeWatch) -> str:
    return json.dumps({"enabled": value.enabled, "config": config_to_json(value.config)})


def tee_watch_from_text(text: Any) -> SetTeeWatch | None:
    """The settings of ``tee_watch_to_text``, or None for an empty or damaged text."""
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        raw = json.loads(text)
    except ValueError:
        log.warning("the remembered tee watcher settings are damaged: ignored")
        return None
    if not isinstance(raw, Mapping):
        return None
    config = config_from_json(raw.get("config"))
    enabled = raw.get("enabled") is True and bool(config.zones)
    return SetTeeWatch(enabled, config)


def load_remembered(store: Store | None) -> SetTeeWatch | None:
    if store is None:
        return None
    return tee_watch_from_text(store.value(STORE_KEY))


def save_remembered(store: Store | None, value: SetTeeWatch) -> None:
    if store is None:
        return
    store.setValue(STORE_KEY, tee_watch_to_text(value))
    store.sync()


# ---------------------------------------------------------------- the base of an edit


class KeptTeeWatch(SetTeeWatch):
    """The settings of an earlier session that the core applied at the start of this session
    (``TeeEvent.kept``): nobody examined the zones in this session (issue #555). It is not equal
    to a ``SetTeeWatch`` with the same values."""


def default_tee_watch() -> SetTeeWatch:
    return SetTeeWatch(False, TeeWatchConfig())


def session_tee_watch(proxy: object) -> SetTeeWatch | None:
    """The settings of this session (sent, or kept and applied by the core), or None."""
    value = getattr(proxy, "tee_watch", None)
    return value if isinstance(value, SetTeeWatch) else None


def base_tee_watch(proxy: object) -> tuple[SetTeeWatch, str]:
    """The settings to start an edit from, and where they come from: ``"session"``,
    ``"kept"`` (``KeptTeeWatch``), ``"remembered"`` or ``"default"`` (see the module)."""
    current = session_tee_watch(proxy)
    if isinstance(current, KeptTeeWatch):
        return current, "kept"
    if current is not None:
        return current, "session"
    remembered = getattr(proxy, "remembered_tee_watch", None)
    if isinstance(remembered, SetTeeWatch):
        return remembered, "remembered"
    return default_tee_watch(), "default"


def reported_tee_watch(proxy: object) -> tuple[SetTeeWatch, str] | None:
    """The settings that the core reported last in this session, as ``base_tee_watch``, or None: no
    report yet. Never a command that went without an answer."""
    value = event_tee_watch(getattr(proxy, "tee_event", None))
    if value is None:
        return None
    return value, "kept" if isinstance(value, KeptTeeWatch) else "session"


def with_zones(
    proxy: object,
    zones: Mapping[CameraId, TeeZone | None],
    ball_r_ref_px: Mapping[CameraId, float] | None = None,
    image_sizes: Mapping[CameraId, tuple[int, int]] | None = None,
    rotations: Mapping[CameraId, int] | None = None,
    *,
    start: tuple[SetTeeWatch, str] | None = None,
) -> SetTeeWatch:
    """The ``SetTeeWatch`` that the page Tee zones sends: the base with these zones, the ball
    radius that the page measured, the image size and the rotation of each camera with a
    zone (review findings M2 and m3). ``start``: the base and its source, else
    ``base_tee_watch``.

    A camera without a measured ball keeps the radius of the base when its zone and its image size
    did not change. Else it has no reference radius: the global radius range applies.

    Saving a zone turns the tee watcher on (contract section 3: off until the owner sets a
    zone), except when the user turned it off in this session. Without a zone it is off:
    the controller would keep the ball gate closed.

    A zone of the base that did not change, of a camera without a picture (no image size),
    keeps its saved image size and rotation: nobody examined it (``zones_examined`` False).
    """
    base, source = start or base_tee_watch(proxy)
    clean: dict[CameraId, TeeZone] = {
        cam: zone for cam, zone in zones.items() if zone is not None and cam in CAMERA_IDS
    }
    refs = {cam: float(r) for cam, r in (ball_r_ref_px or {}).items() if cam in clean}
    sizes = {cam: size for cam, size in (image_sizes or {}).items() if cam in clean}
    explicitly_off = source == "session" and not base.enabled and bool(base.config.zones)
    enabled = bool(clean) and not explicitly_off
    turns = {cam: int(r) for cam, r in (rotations or {}).items() if cam in clean}
    old, examined = base.config, True
    for cam, zone in clean.items():
        if cam not in sizes and cam in old.image_sizes and zone == old.zones.get(cam):
            examined = False
            sizes[cam] = old.image_sizes[cam]
            if cam in old.rotations:
                turns[cam] = old.rotations[cam]
        size = old.image_sizes.get(cam)
        same = zone == old.zones.get(cam) and size in (None, sizes.get(cam))
        if same and cam not in refs and cam in old.ball_r_ref_px:
            refs[cam] = old.ball_r_ref_px[cam]
    config = replace(
        base.config, zones=clean, ball_r_ref_px=refs, image_sizes=sizes, rotations=turns
    )
    return SetTeeWatch(enabled, checked_config(config)[0], examined)


def save_effect(
    proxy: object,
    command: SetTeeWatch,
    *,
    armed: bool,
    light: bool = False,
    start: tuple[SetTeeWatch, str] | None = None,
) -> str:
    """What a Save of the tee zones does, for the page Tee zones before the click. ``command``: of
    ``with_zones``. ``armed``: the strobe is or can be armed. ``light``: this arm is only for the
    light of the setup, thus it does not use the tee watcher. ``start``: as in ``with_zones``. It
    never arms. The core stops the
    strobe only when the arm of now uses the tee watcher and there is no zone any more."""
    base, source = start or base_tee_watch(proxy)
    arm, event = getattr(proxy, "arm_state", None), getattr(proxy, "tee_event", None)
    before = base.enabled and source in ("session", "kept")
    if command.enabled and before:
        text = "The tee watcher stays on."
    elif command.enabled:
        text = "This switches the tee watcher on."
        if command.config.lit:
            text += " From the next arm, the strobe makes watch flashes for it."
    elif command.config.zones:
        text = "The tee watcher stays off (page Settings, Tee watcher)."
    elif before:
        text = "Without a tee zone, this switches the tee watcher off."
    else:
        text = "Without a tee zone, the tee watcher stays off."
    if not light and arm_uses_tee_watcher(arm, event):
        if command.enabled:
            now = GATE_STAYS_TEXT if event is not None and event.gate == "open" else ZONES_NOW_TEXT
            return f"{text} {now} {FLASH_NEXT_ARM_TEXT}"
        return f"{text} {STOPS_TEXT if has_link(proxy) else CANNOT_STOP_TEXT}"
    if armed:
        text += " The strobe stays armed."
        waits = (command.enabled or before) and "next arm" not in text  # else nothing changes
        return f"{text} {NEXT_ARM_TEXT}" if waits else text
    return f"{text} It does not arm the strobe."


def has_link(proxy: object) -> bool:
    """The controller is connected: a stop can go to it."""
    link = getattr(proxy, "link_status", None)
    return link is None or bool(link.connected and link.ready)


def zones_checked(proxy: object) -> bool:
    """True when the core has the zones of the base in this session: the page Tee zones saved
    them, or the core reports them (also kept zones: the core examines them). Remembered zones
    are not checked (review finding m3)."""
    return base_tee_watch(proxy)[1] in ("session", "kept")


def with_options(proxy: object, enabled: bool, lit: bool, still_s: float) -> SetTeeWatch:
    """The ``SetTeeWatch`` that the page Settings sends: the base zones with these values.
    The tee watcher goes on only with zones of this session (``zones_checked``). Nobody examined
    the zones for this command, thus the core keeps its check of the kept zones."""
    base, _source = base_tee_watch(proxy)
    still = min(max(float(still_s), STILL_MIN_S), STILL_MAX_S)
    on = bool(enabled) and zones_checked(proxy) and bool(base.config.zones)
    return SetTeeWatch(on, replace(base.config, lit=bool(lit), still_s=still), False)


def arm_uses_tee_watcher(arm: Any | None, event: Any | None) -> bool:
    """The strobe is armed (a normal arm), and this arm uses the tee watcher: then "off" stops the
    strobe (``TeeManager.set_tee_watch`` of the core, design 7.3). While the strobe is armed,
    ``TeeEvent.enabled`` tells what the firmware does for this arm, not what the switch tells."""
    return bool(
        arm is not None
        and arm.armed
        and arm.state == "armed"
        and event is not None
        and event.enabled
        and event.config_enabled
    )


@dataclass(frozen=True, slots=True)
class OptionsResult:
    """What ``apply_options`` did. ``done``: the command went to the core, or the values were
    kept. False: nothing changed, and ``text`` tells why."""

    done: bool
    text: str


def apply_options(
    proxy: Any,
    store: Store | None,
    send: Callable[[SetTeeWatch], bool],
    enabled: bool,
    lit: bool,
    still_s: float,
    *,
    armed: bool,
) -> OptionsResult:
    """The one path of the switch "Tee watcher on" (the pages Settings and Setup). It
    gives ``SetTeeWatch`` of ``with_options`` to ``send``.

    It refuses "on" without a zone, and "on" with the zones of an earlier session that the core
    does not have (review finding m3): the user must check them on the page Tee zones. With such
    zones, "off" sends nothing: the values are kept for the next Save of the zones and for the
    next session. ``armed``: the strobe is or can be armed, thus the settings wait. "Off" while
    the present arm uses the tee watcher does not wait: the core stops the strobe."""
    base, source = base_tee_watch(proxy)
    if enabled and not base.config.zones:
        return OptionsResult(False, NO_ZONE_TEXT)
    if source == "remembered" and base.config.zones:
        if enabled:
            return OptionsResult(False, REMEMBERED_ON_TEXT)
        kept = with_options(proxy, False, lit, still_s)
        proxy.remembered_tee_watch = kept
        try:
            save_remembered(store, kept)  # the next session starts with it
        except Exception as exc:
            log.exception("the tee watcher settings were not stored")
            return OptionsResult(True, f"{REMEMBERED_KEPT_TEXT} They were not stored: {exc}")
        return OptionsResult(True, REMEMBERED_KEPT_TEXT)
    command = with_options(proxy, enabled, lit, still_s)
    in_use = arm_uses_tee_watcher(
        getattr(proxy, "arm_state", None), getattr(proxy, "tee_event", None)
    )
    if not send(command):
        return OptionsResult(False, NOT_SENT_TEXT)
    text = "Sent: tee watcher " + ("on." if command.enabled else "off.")
    if in_use and not command.enabled:
        stops = STOPS_TEXT if has_link(proxy) else CANNOT_STOP_TEXT
        return OptionsResult(True, f"{text} {stops}")
    if not armed:
        return OptionsResult(True, text)
    if only_still_time(base, command):
        return OptionsResult(
            True, f"{text} {STILL_NOW_TEXT if command.enabled else STILL_LATER_TEXT}"
        )
    return OptionsResult(True, f"{text} {NEXT_ARM_TEXT}")


def only_still_time(before: SetTeeWatch | None, after: SetTeeWatch) -> bool:
    """The command changes the still time and nothing that waits for the next arm."""
    if before is None or before.enabled != after.enabled:
        return False
    old, new = before.config, after.config
    return old.still_s != new.still_s and replace(old, still_s=new.still_s) == new


def event_tee_watch(event: Any) -> SetTeeWatch | None:
    """The settings that the core reports in a ``TeeEvent`` (``saved_config``, else ``config``,
    and ``config_enabled``; a ``KeptTeeWatch`` with ``kept``), or None when the event has none
    (review finding m5)."""
    config = getattr(event, "saved_config", None) or getattr(event, "config", None)
    if not isinstance(config, TeeWatchConfig):
        return None
    kind = KeptTeeWatch if getattr(event, "kept", False) is True else SetTeeWatch
    return kind(bool(getattr(event, "config_enabled", False)), config)


def unused_zones(proxy: object) -> tuple[CameraId, ...]:
    """The cameras whose saved or kept zone the core does not use now (the last ``TeeEvent``)."""
    event = getattr(proxy, "tee_event", None)
    saved, used = getattr(event, "saved_config", None), getattr(event, "config", None)
    if not isinstance(saved, TeeWatchConfig) or not isinstance(used, TeeWatchConfig):
        return ()
    return tuple(c for c in CAMERA_IDS if c in saved.zones and c not in used.zones)


def unused_zones_text(proxy: object) -> str:
    """The zones that the core does not use now, in words, or ``""``."""
    cameras = unused_zones(proxy)
    if not cameras:
        return ""
    names = " and ".join(c.upper() for c in cameras)
    return f"Not in use now: the tee zone of camera {names}. The messages tell the reason."


def zone_text(zone: TeeZone | None) -> str:
    if zone is None:
        return "no zone"
    return f"centre {zone.cx:.0f}, {zone.cy:.0f} px, radius {zone.r:.0f} px"


def zones_text(config: TeeWatchConfig) -> str:
    """``Camera A: centre 640, 400 px, radius 80 px. Camera B: no zone.``"""
    return " ".join(
        f"Camera {cam.upper()}: {zone_text(config.zones.get(cam))}." for cam in CAMERA_IDS
    )


# ---------------------------------------------------------------- record texts


def _as_mapping(value: Any) -> Mapping[str, Any] | None:
    if isinstance(value, Mapping):
        return value
    to_json = getattr(value, "to_json", None)
    if callable(to_json):
        out = to_json()
        return out if isinstance(out, Mapping) else None
    return None


def tee_of(record: Any = None, labels: Any = None) -> Mapping[str, Any] | None:
    """The ``tee`` object of a record (shot-record-format.md), or None.

    The record can have it as a field (``record.tee``) or as an unknown field of the format
    (``record.extra["tee"]``). The core can also give the result later with the labels
    (``labels.extra["tee"]``, the labels update path): that one is newer and wins.
    """
    found: Mapping[str, Any] | None = None
    for holder in (record, labels):
        if holder is None:
            continue
        value = _as_mapping(getattr(holder, "tee", None))
        if value is None:
            extra = getattr(holder, "extra", None)
            if isinstance(extra, Mapping):
                value = _as_mapping(extra.get("tee"))
        if value is not None:
            found = value
    return found


GONE_TEXTS = {
    "gone": "Tee: ball gone",
    "still_there": "Tee: BALL STILL THERE",
    "unknown": "Tee: not known",
}


def tee_text(tee: Mapping[str, Any] | None) -> str:
    """The result of the ball-gone check for the record header, or ``""`` without a result."""
    if tee is None:
        return ""
    gone = tee.get("gone")
    if gone is None:
        return "Tee: not checked"
    return GONE_TEXTS.get(str(gone), f"Tee: {gone}")


def tee_detail(tee: Mapping[str, Any] | None) -> str:
    """A tooltip: the reason and the position of the ball when the gate opened."""
    if tee is None:
        return ""
    parts = []
    reason = tee.get("gone_reason")
    if reason:
        parts.append(str(reason))
    frames = tee.get("gone_frames")
    if isinstance(frames, int) and not isinstance(frames, bool):
        parts.append(f"{frames} frames checked.")
    dx, dy = _number(tee.get("ready_dx_mm")), _number(tee.get("ready_dy_mm"))
    if dx is not None and dy is not None:
        parts.append(f"Ball at the gate: {dx:+.1f} mm x, {dy:+.1f} mm y from the tee mark.")
    still = _number(tee.get("still_s"))
    if still is not None:
        parts.append(f"Still for {still:.1f} s.")
    return " ".join(parts)


def false_trigger_is_auto(labels: Any) -> bool:
    """True when the false-trigger report is on and its last change came from the app
    (history source "auto"), not from the user."""
    if labels is None or not getattr(labels, "false_trigger", False):
        return False
    for change in reversed(tuple(getattr(labels, "history", ()) or ())):
        if getattr(change, "field", None) == "reports.false_trigger":
            return getattr(change, "source", None) == AUTO_SOURCE
    return False
