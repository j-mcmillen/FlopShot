"""``flopshot-link-check``: a check of the controller link, for the board on the desk.

SAFETY: this tool sends only the commands in ``SAFE_COMMANDS`` (info, clock, get, dump,
stop). It never arms the strobe and never gives a flash. ``SafeTransport`` enforces this:
each line that goes to the port, also the lines of the link client, must pass
``check_line``.

It reports:

1. Whether opening the port resets the controller. It opens the port two times and
   compares the ``boot`` and ``now_us`` values of the ``hello`` records. A ``hello`` that
   arrives without ``info`` after the open is a start-up message, thus also a reset.
2. The ``hello`` record.
3. The round-trip time of 50 ``clock`` requests (minimum, median, maximum).
4. The result of ``get``.
5. Protocol 2: a 10 s dump with its transfer time and throughput, and the time to the ack
   of a ``stop`` that is sent in the middle of the dump.

Output: a summary on the screen and a JSON file with all numbers. All received and sent
lines go to a link.log file (shot record format, section 6.3).
"""

from __future__ import annotations

import argparse
import json
import queue
import statistics
import sys
import time
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from flopshot import __version__
from flopshot.link.client import (
    LineReceived,
    LinkClient,
    LinkError,
    RequestTimeout,
)
from flopshot.link.clock import AppClock
from flopshot.link.guard import UnsafeCommand as UnsafeCommand
from flopshot.link.guard import check_permitted
from flopshot.link.linklog import RECEIVED, SENT, LinkLog
from flopshot.link.protocol import (
    Dump,
    DumpDet,
    DumpEnd,
    DumpRadar,
    Hello,
    ParseError,
    parse_line,
)
from flopshot.link.transport import (
    SERIAL_RX_BUFFER,
    SERIAL_TX_BUFFER,
    SerialTransport,
    TcpTransport,
    Transport,
    TransportError,
)

#: The only commands that this tool sends. They do not arm and do not flash.
SAFE_COMMANDS = frozenset({"info", "clock", "get", "dump", "stop"})

CLOCK_TRIES = 50
DUMP_SECONDS = 10
DUMP_TIMEOUT_S = 60.0
LISTEN_S = 1.0  # passive listen after the port opens: a start-up hello shows a reset
HELLO_WAIT_S = 2.0
REOPEN_S = 5.0  # time to wait for a port that disappeared (USB re-enumeration)

TransportFactory = Callable[[], Transport]


def assert_safe(command: str) -> str:
    """Check a command of this tool, or a request ``@<n> <command>`` with it: its first word
    must be in ``SAFE_COMMANDS``. Raises ``UnsafeCommand``."""
    return check_permitted(command, SAFE_COMMANDS, sender="the link check")


#: The check of a line before it goes to the port. The same rule as for a command.
check_line = assert_safe


class SafeTransport(Transport):
    """A transport that refuses each line that is not permitted.

    The link check gives only this transport to its sessions and to the link client, so
    every send path goes through the check, also a later change in the client. ``permitted``,
    ``max_words`` and ``sender`` are the arguments of ``guard.check_permitted``; the defaults
    are the rule of ``check_line``. The firmware update uses a different list.
    """

    def __init__(
        self,
        inner: Transport,
        permitted: Collection[str] = SAFE_COMMANDS,
        *,
        max_words: int | None = None,
        sender: str = "the link check",
    ) -> None:
        super().__init__()
        self.inner = inner
        self._permitted = frozenset(permitted)
        self._max_words = max_words
        self._sender = sender

    def _check(self, line: str) -> str:
        return check_permitted(
            line, self._permitted, sender=self._sender, max_words=self._max_words
        )

    @property
    def name(self) -> str:
        return self.inner.name

    @property
    def is_open(self) -> bool:
        return self.inner.is_open

    @property
    def bytes_received(self) -> int:
        return self.inner.bytes_received

    def open(self) -> None:
        self.inner.open()

    def close(self) -> None:
        self.inner.close()

    def read_line(self, timeout: float) -> str | None:
        return self.inner.read_line(timeout)

    def write_line(self, line: str) -> None:
        self.inner.write_line(self._check(line))

    def _read_some(self, timeout: float) -> bytes:
        return self.inner._read_some(timeout)

    def _write_bytes(self, data: bytes) -> None:
        for line in data.decode("utf-8").split("\n"):
            if line:
                self._check(line)
        self.inner._write_bytes(data)


# --- 1. Does the port open reset the controller? -------------------------------------------


def _listen_session(factory: TransportFactory, clock: AppClock, log: LinkLog | None) -> dict:
    """Open the port, listen, send ``info``, wait for the hello, close the port."""
    result: dict[str, Any] = {"port_lost": False, "spontaneous_hello": None, "hello": None}
    transport = factory()
    deadline = time.monotonic() + REOPEN_S
    while True:
        try:
            transport.open()
            break
        except TransportError as exc:
            if time.monotonic() > deadline:
                result["error"] = str(exc)
                return result
            time.sleep(0.2)
    result["open_ns"] = clock.now_ns()

    def read_until(end: float, want_hello: bool) -> Hello | None:
        while time.monotonic() < end:
            line = transport.read_line(0.05)
            if line is None:
                continue
            t_ns = clock.now_ns()
            if log is not None:
                log.write(t_ns, RECEIVED, line)
            item = parse_line(line)
            if isinstance(item, Hello):
                result["hello_ns"] = t_ns
                return item
        return None

    try:
        hello = read_until(time.monotonic() + LISTEN_S, False)
        if hello is not None:
            result["spontaneous_hello"] = hello.raw
        command = check_line("info")
        if log is not None:
            log.write(clock.now_ns(), SENT, command)
        transport.write_line(command)
        hello = read_until(time.monotonic() + HELLO_WAIT_S, True)
        if hello is not None:
            result["hello"] = hello.raw
    except TransportError as exc:
        result["port_lost"] = True
        result["error"] = str(exc)
    finally:
        transport.close()
    return result


def reset_check(factory: TransportFactory, clock: AppClock, log: LinkLog | None) -> dict:
    first = _listen_session(factory, clock, log)
    time.sleep(0.5)
    second = _listen_session(factory, clock, log)
    out: dict[str, Any] = {"first_open": first, "second_open": second}
    h1, h2 = first.get("hello"), second.get("hello")
    spontaneous = bool(first.get("spontaneous_hello") or second.get("spontaneous_hello"))
    lost = bool(first.get("port_lost") or second.get("port_lost"))
    verdict, reason = "unknown", "no hello record on one of the two opens"
    if h1 and h2 and h1.get("boot") is not None and h2.get("boot") is not None:
        elapsed_us = (second["hello_ns"] - first["hello_ns"]) // 1000
        ctrl_us = h2["now_us"] - h1["now_us"]
        out["app_elapsed_us"] = elapsed_us
        out["controller_elapsed_us"] = ctrl_us
        if h1["boot"] != h2["boot"]:
            verdict, reason = "reset", "the boot value changed between the two opens"
        elif abs(ctrl_us - elapsed_us) > 200_000:
            verdict, reason = "reset", "now_us does not agree with the time between the opens"
        elif spontaneous:
            verdict, reason = "reset", "a hello arrived after the open without 'info'"
        else:
            verdict, reason = "no reset", "same boot value, and now_us continued"
    elif spontaneous:
        verdict, reason = "reset", "a hello arrived after the open without 'info'"
    elif h1 and h2:
        reason = "protocol 1 has no boot value, and no start-up hello arrived"
    if lost and verdict != "reset":
        verdict, reason = "reset", "the port disappeared after the open (USB re-enumeration)"
    out["verdict"], out["reason"] = verdict, reason
    return out


# --- 2 to 5 --------------------------------------------------------------------------------


def _stats_ms(values_ns: list[int]) -> dict[str, float | None]:
    if not values_ns:
        return {"min_ms": None, "median_ms": None, "max_ms": None}
    return {
        "min_ms": round(min(values_ns) / 1e6, 3),
        "median_ms": round(statistics.median(values_ns) / 1e6, 3),
        "max_ms": round(max(values_ns) / 1e6, 3),
    }


def clock_check(client: LinkClient, tries: int) -> dict:
    rtts: list[int] = []
    offsets: list[int] = []
    timeouts = 0
    for _ in range(tries):
        try:
            reply = client.request(assert_safe("clock"))
        except RequestTimeout:
            timeouts += 1
            continue
        if reply.ok and reply.ack.now_us is not None:
            rtts.append(reply.rtt_ns)
            offsets.append((reply.sent_ns + reply.received_ns) // 2 - reply.ack.now_us * 1000)
    out: dict[str, Any] = {"tries": tries, "good": len(rtts), "timeouts": timeouts}
    out["rtt"] = _stats_ms(rtts)
    if offsets:
        best = offsets[rtts.index(min(rtts))]
        out["offset_spread_us"] = round((max(offsets) - min(offsets)) / 1000, 1)
        out["offset_best_minus_median_us"] = round((best - statistics.median(offsets)) / 1000, 1)
    relation = client.measure_clock()
    out["relation"] = {
        "offset_ns": relation.offset_ns,
        "rtt_us": relation.rtt_ns // 1000,
        "error_estimate_us": relation.rtt_ns // 2000,
        "utc": relation.to_record(client.clock),
    }
    return out


def get_check(client: LinkClient) -> dict:
    reply = client.request(assert_safe("get"))
    return {
        "ok": reply.ok,
        "text": reply.text,
        "ack_ms": round(reply.rtt_ns / 1e6, 3),
        "settings": reply.ack.settings,
        "ranges": reply.ack.ranges,
    }


def _drain(q: queue.Queue) -> None:
    while True:
        try:
            q.get_nowait()
        except queue.Empty:
            return


def dump_check(client: LinkClient, seconds: int, timeout_s: float = DUMP_TIMEOUT_S) -> dict:
    """A dump of ``seconds``, with a ``stop`` when half of the radar records arrived."""
    _drain(client.items)
    reply = client.request(assert_safe(f"dump {seconds}"))
    out: dict[str, Any] = {
        "seconds": seconds,
        "ack_ok": reply.ok,
        "ack_text": reply.text,
        "ack_ms": round(reply.rtt_ns / 1e6, 3),
    }
    if not reply.ok:
        return out
    number: int | None = None
    expected = 0
    t_dump_ns = t_end_ns = 0
    text_bytes = radar_samples = radar_records = det_records = other_lines = parse_errors = 0
    seqs: set[int] = set()
    stop_result: dict[str, Any] | None = None
    end: DumpEnd | None = None
    deadline = time.monotonic() + timeout_s
    while end is None and time.monotonic() < deadline:
        try:
            item = client.items.get(timeout=0.2)
        except queue.Empty:
            continue
        if not isinstance(item, LineReceived):
            continue
        rec = item.item
        if isinstance(rec, Dump) and rec.req == reply.ack.req:
            number, t_dump_ns = rec.dump, item.t_ns
            expected = int(rec.radar.get("chunks") or 0)
            out["dump_record"] = {k: v for k, v in rec.raw.items() if k != "settings"}
        elif isinstance(rec, DumpRadar) and number is not None and rec.dump == number:
            radar_records += 1
            radar_samples += rec.n or 0
            if rec.seq is not None:
                seqs.add(rec.seq)
        elif isinstance(rec, DumpDet) and number is not None and rec.dump == number:
            det_records += 1
        elif isinstance(rec, DumpEnd) and number is not None and rec.dump == number:
            end, t_end_ns = rec, item.t_ns
        else:
            other_lines += 1
            parse_errors += isinstance(rec, ParseError)
            continue
        text_bytes += len(item.line.encode("utf-8")) + 2  # the line and its CR LF
        if stop_result is None and expected and radar_records >= expected // 2:
            stop_result = _stop_during_dump(client, radar_records, expected)
    out["stop_during_dump"] = stop_result
    out["other_lines_during_dump"] = other_lines
    out["parse_errors_during_dump"] = parse_errors
    if number is None:
        out["error"] = "no dump record arrived"
        return out
    if end is None:
        out["error"] = f"no dump_end in {timeout_s} s"
        return out
    transfer_s = (t_end_ns - reply.sent_ns) / 1e9
    stream_s = (t_end_ns - t_dump_ns) / 1e9
    radar_s = radar_samples / 48_000
    out.update(
        {
            "dump_end": end.raw,
            "complete": end.complete,
            "radar_records_received": radar_records,
            "radar_records_expected": expected,
            "radar_records_missing": sorted(set(range(expected)) - seqs),
            "det_records_received": det_records,
            "text_bytes": text_bytes,
            "transfer_s": round(transfer_s, 3),
            "stream_s": round(stream_s, 3),
            "throughput_bytes_per_s": round(text_bytes / transfer_s) if transfer_s > 0 else None,
            "radar_seconds": round(radar_s, 3),
            "radar_seconds_per_s": round(radar_s / transfer_s, 3) if transfer_s > 0 else None,
        }
    )
    return out


def _stop_during_dump(client: LinkClient, received: int, expected: int) -> dict:
    result: dict[str, Any] = {"after_radar_records": received, "of": expected}
    try:
        reply = client.request(assert_safe("stop"))
        result.update(ok=reply.ok, text=reply.text, ack_ms=round(reply.rtt_ns / 1e6, 3))
    except LinkError as exc:
        result.update(ok=False, error=str(exc))
    return result


# --- main ----------------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="flopshot-link-check",
        description="Check the link to the FlopShot controller. Sends only: "
        + ", ".join(sorted(SAFE_COMMANDS))
        + ". It never arms the strobe.",
    )
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--port", help="serial port of the controller, e.g. COM5")
    where.add_argument(
        "--tcp", metavar="HOST:PORT", help="simulated controller, e.g. 127.0.0.1:7878"
    )
    p.add_argument(
        "--dtr", type=int, choices=(0, 1), default=0, help="DTR state at the open (default 0)"
    )
    p.add_argument(
        "--rts", type=int, choices=(0, 1), default=0, help="RTS state at the open (default 0)"
    )
    p.add_argument("--json", type=Path, help="JSON result file (default link-check_<time>.json)")
    p.add_argument("--log", type=Path, help="link.log file (default link-check_<time>.log)")
    p.add_argument(
        "--clock-tries", type=int, default=CLOCK_TRIES, help="clock requests (default 50)"
    )
    p.add_argument(
        "--dump-seconds", type=int, default=DUMP_SECONDS, help="dump length (default 10)"
    )
    p.add_argument("--no-dump", action="store_true", help="do not do the dump test")
    p.add_argument("--no-reset-check", action="store_true", help="do not open the port two times")
    return p


def _factory(args: argparse.Namespace) -> TransportFactory:
    """Transports for the target. Each one is wrapped in ``SafeTransport``."""
    if args.tcp is not None:  # an empty text is refused by the rule
        spec = args.tcp
        TcpTransport.from_spec(spec)  # check the text now
        return lambda: SafeTransport(TcpTransport.from_spec(spec))
    port, dtr, rts = args.port, bool(args.dtr), bool(args.rts)
    return lambda: SafeTransport(SerialTransport(port, dtr=dtr, rts=rts))


def _stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%d_%H%M%S")


def _serial_buffer(transport: Transport) -> dict[str, Any] | None:
    """The result of the driver buffer request of a serial port, or None (TCP)."""
    inner = transport.inner if isinstance(transport, SafeTransport) else transport
    if not isinstance(inner, SerialTransport):
        return None
    return {
        "requested_rx_bytes": SERIAL_RX_BUFFER,
        "requested_tx_bytes": SERIAL_TX_BUFFER,
        "set": inner.buffer_size_set,
        "error": inner.buffer_size_error,
    }


def run_check(args: argparse.Namespace, stamp: str | None = None) -> tuple[dict, int]:
    """Do the checks. Returns the result and the exit code.

    ``stamp`` is the time text of the default file names (the .log and .json names of one
    run have the same stamp)."""
    clock = AppClock()
    factory = _factory(args)
    stamp = stamp or _stamp()
    log_path = args.log or Path(f"link-check_{stamp}.log")
    result: dict[str, Any] = {
        "tool": "flopshot-link-check",
        "app_version": __version__,
        "utc": clock.utc_text(clock.now_ns()),
        "target": args.port or f"tcp:{args.tcp}",
        "dtr": args.dtr,
        "rts": args.rts,
        "link_log": str(log_path),
        "errors": [],
    }
    with LinkLog(log_path, clock) as log:
        if not args.no_reset_check:
            result["reset_check"] = reset_check(factory, clock, log)
        code = _client_checks(args, factory, clock, log, result)
    if log.error is not None:
        result["errors"].append(f"link.log: cannot write {log_path}: {log.error}")
    if code == 0 and result["errors"]:
        code = 1
    return result, code


def _client_checks(
    args: argparse.Namespace,
    factory: TransportFactory,
    clock: AppClock,
    log: LinkLog,
    result: dict[str, Any],
) -> int:
    """Steps 2 to 5 with the link client. Returns the exit code (0, 1 or 2)."""
    # No periodic clock measurement: the clock step measures it, and extra clock requests
    # during the dump would change the numbers of the dump step. No detection of a controller
    # that does not answer: the check opens the port one time and reports what it finds.
    transport = factory()
    client = LinkClient(
        transport,
        clock=clock,
        link_log=log,
        min_proto=1,
        max_proto=None,  # report each firmware, also a later one than the app knows
        clock_interval_s=None,
        silent_after=None,
    )
    client.start()
    try:
        if not client.wait_ready(10.0):
            msg = "no hello record from the controller"
            if not client.connected:
                why = client.last_open_error or "the open did not complete"
                msg = f"cannot open the port: {why}"
            result["errors"].append(msg)
            return 1
        hello = client.hello
        assert hello is not None
        result["hello"] = hello.raw
        if (hello.proto or 0) < 2:
            result["errors"].append(
                f"protocol {hello.proto}: clock, get and dump need protocol 2 "
                "(firmware 0.4.0 or later)"
            )
            return 2
        for name, step in (
            ("clock", lambda: clock_check(client, args.clock_tries)),
            ("get", lambda: get_check(client)),
            ("dump", None if args.no_dump else lambda: dump_check(client, args.dump_seconds)),
        ):
            if step is None:
                continue
            try:
                result[name] = step()
            except LinkError as exc:
                result["errors"].append(f"{name}: {exc}")
        result["restarts_seen"] = client.restarts
        return 1 if result["errors"] else 0
    finally:
        client.stop()
        buffer = _serial_buffer(transport)
        if buffer is not None:
            result["serial_buffer"] = buffer


def summary(result: dict) -> str:
    lines = [f"FlopShot link check: {result['target']} (DTR {result['dtr']}, RTS {result['rts']})"]
    sb = result.get("serial_buffer")
    if sb:
        state = {None: "not available", True: "requested", False: "FAILED"}[sb["set"]]
        lines.append(
            f"  Driver receive buffer {sb['requested_rx_bytes']} bytes: {state}"
            + (f" ({sb['error']})" if sb.get("error") else "")
        )
    rc = result.get("reset_check")
    if rc:
        lines.append(f"  Reset at port open: {rc['verdict'].upper()} ({rc['reason']})")
    hello = result.get("hello")
    if hello:
        lines.append(f"  Hello: {json.dumps(hello, separators=(',', ':'))}")
        if hello.get("sim"):
            lines.append("  NOTE: this is the SIMULATED controller, not the firmware.")
    c = result.get("clock")
    if c:
        r = c["rtt"]
        lines.append(
            f"  Clock: {c['good']}/{c['tries']} acks, round trip min {r['min_ms']} ms, "
            f"median {r['median_ms']} ms, max {r['max_ms']} ms; "
            f"relation error approx. {c['relation']['error_estimate_us']} us"
        )
    g = result.get("get")
    if g:
        n = len(g["settings"] or {})
        lines.append(f"  Get: ok {g['ok']}, {n} settings, ack in {g['ack_ms']} ms")
    d = result.get("dump")
    if d:
        if "error" in d or not d.get("ack_ok"):
            lines.append(f"  Dump: FAILED: {d.get('error') or d.get('ack_text')}")
        else:
            lines.append(
                f"  Dump {d['seconds']} s: complete {d['complete']}, "
                f"{d['radar_records_received']}/{d['radar_records_expected']} radar records, "
                f"{d['text_bytes']} bytes in {d['transfer_s']} s = "
                f"{d['throughput_bytes_per_s']} bytes/s, "
                f"{d['radar_seconds_per_s']} s of radar data per s"
            )
        s = d.get("stop_during_dump")
        if s:
            lines.append(
                f"  Stop during the dump: ok {s.get('ok')}, ack in {s.get('ack_ms')} ms "
                f"{s.get('error') or ''}".rstrip()
            )
    for e in result["errors"]:
        lines.append(f"  ERROR: {e}")
    lines.append(f"  link.log: {result['link_log']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    stamp = _stamp()
    try:
        result, code = run_check(args, stamp)
    except ValueError as exc:
        print(f"flopshot-link-check: {exc}", file=sys.stderr)
        return 1
    json_path = args.json or Path(f"link-check_{stamp}.json")
    json_path.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(summary(result))
    print(f"  JSON: {json_path}")
    return code


if __name__ == "__main__":
    sys.exit(main())
