#!/bin/sh
# FlopShot firmware: unit tests of the pure code on a computer (gcc, Linux or a POSIX shell with gcc).
# Usage: sh software/firmware/test/run_host_tests.sh
# The script compiles the pure files of main/ with test_host.c, runs the tests, and checks that every
# record line is correct JSON (if python3 is installed).
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
MAIN="$HERE/../main"
OUT=$(mktemp -d)
trap 'rm -rf "$OUT"' EXIT
CC=${CC:-gcc}
$CC -std=gnu17 -O1 -g -Wall -Wextra -Werror -Wno-unused-parameter \
    -I"$HERE/stubs" -I"$MAIN" \
    "$HERE/test_host.c" \
    "$MAIN/strobe_logic.c" "$MAIN/jsonw.c" "$MAIN/evring.c" "$MAIN/cmdreq.c" "$MAIN/link_fmt.c" \
    "$MAIN/settings_logic.c" "$MAIN/radar_dsp.c" "$MAIN/radar_ring.c" "$MAIN/shot_logic.c" "$MAIN/watch_logic.c" \
    "$MAIN/blank_logic.c" "$MAIN/cal_logic.c" "$MAIN/club_logic.c" "$MAIN/radar_detector.c" "$MAIN/radar_det_v1.c" \
    "$MAIN/radar_run.c" \
    "$MAIN/radar_speed.c" "$MAIN/radar_curve.c" \
    -lm -o "$OUT/test_host"
"$OUT/test_host" "$OUT/lines.txt"
if command -v python3 >/dev/null 2>&1; then
    python3 - "$OUT/lines.txt" <<'PY'
import json, sys
n = 0
for line in open(sys.argv[1], encoding="utf-8"):
    line = line.rstrip("\n")
    assert line.startswith("@"), line[:40]
    obj = json.loads(line[1:])
    assert isinstance(obj, dict) and "t" in obj
    n += 1
print(f"JSON check: {n} record lines are correct JSON objects")
PY
else
    echo "JSON check: skipped (no python3)"
fi
