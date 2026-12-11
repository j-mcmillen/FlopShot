"""The shot data ranges of the full swings for each club (task V2-T4, issue #72).

The club names are the names of shot-record-format.md section 7 (without ``PT``, the putter:
a putt is not a full swing). The ranges give random full swings with realistic shot data. They
are first values, not measured:

- Driver and 6-iron: from the USGA report R22-01 "Launch conditions of male and female golfers
  of different skill levels", tables 5 and 6. The low end is near the mean of the slowest group
  (women, category 4: driver ball speed 86.8 mph = 38.8 m/s, 6-iron 71.2 mph = 31.8 m/s). The
  high end is near the mean of the professional men plus one standard deviation (driver
  169.0 + 6.6 mph = 78.5 m/s, 6-iron 125.0 + 9.2 mph = 60.0 m/s).
- The other clubs: interpolated between these two clubs and the TrackMan PGA Tour averages
  (for example driver 167 mph ball speed and 10.9 degrees launch; 7-iron about 120 mph and
  16 degrees; pitching wedge about 102 mph and 24 degrees). The wedges GW, SW and LW are
  extrapolated. Change these values when real data (issue #138) is available.

The horizontal launch angle and the spin axis use the ranges of ``flopshot.synth.cli``
(``HLA_RANGE_DEG``, ``SPIN_AXIS_RANGE_DEG``) for all clubs.
"""

from __future__ import annotations

from collections.abc import Mapping

from flopshot.synth.cli import ClubRange

Pair = tuple[float, float]


def _c(name: str, ball: Pair, vla: Pair, spin: Pair, smash: Pair) -> ClubRange:
    return ClubRange(name, ball, vla, spin, smash)


#: Club name to the ranges of ball speed (m/s), VLA (degrees), spin rate (rpm) and smash factor
#: (ball speed / club speed). First values (see the module text).
CLUB_DATA: Mapping[str, ClubRange] = {
    c.club: c
    for c in (
        _c("DR", (38.0, 77.0), (7.0, 17.0), (1800.0, 4500.0), (1.38, 1.50)),
        _c("3W", (36.0, 72.0), (7.0, 15.0), (2500.0, 5000.0), (1.37, 1.48)),
        _c("5W", (34.0, 69.0), (8.0, 16.0), (3000.0, 5500.0), (1.36, 1.47)),
        _c("7W", (32.0, 66.0), (9.0, 17.0), (3500.0, 6000.0), (1.35, 1.46)),
        _c("2H", (33.0, 67.0), (8.0, 15.0), (3200.0, 5200.0), (1.33, 1.45)),
        _c("3H", (32.0, 66.0), (9.0, 16.0), (3400.0, 5400.0), (1.33, 1.45)),
        _c("4H", (31.0, 64.0), (10.0, 17.0), (3600.0, 5600.0), (1.32, 1.44)),
        _c("5H", (30.0, 62.0), (11.0, 18.0), (3800.0, 5800.0), (1.31, 1.43)),
        _c("6H", (29.0, 60.0), (12.0, 19.0), (4000.0, 6200.0), (1.30, 1.42)),
        _c("2i", (32.0, 66.0), (7.0, 14.0), (3500.0, 5200.0), (1.30, 1.42)),
        _c("3i", (31.0, 65.0), (8.0, 15.0), (3700.0, 5400.0), (1.29, 1.41)),
        _c("4i", (30.0, 63.0), (9.0, 15.0), (3900.0, 5700.0), (1.28, 1.40)),
        _c("5i", (29.0, 61.0), (10.0, 16.0), (4200.0, 6200.0), (1.27, 1.39)),
        _c("6i", (28.0, 58.0), (11.0, 17.0), (4500.0, 6800.0), (1.26, 1.38)),
        _c("7i", (26.0, 55.0), (13.0, 20.0), (5000.0, 7600.0), (1.24, 1.36)),
        _c("8i", (25.0, 53.0), (15.0, 22.0), (5600.0, 8400.0), (1.22, 1.34)),
        _c("9i", (24.0, 50.0), (17.0, 25.0), (6200.0, 9000.0), (1.20, 1.32)),
        _c("PW", (22.0, 47.0), (20.0, 28.0), (6800.0, 9800.0), (1.15, 1.28)),
        _c("GW", (21.0, 45.0), (22.0, 30.0), (7200.0, 10200.0), (1.12, 1.26)),
        _c("SW", (19.0, 42.0), (25.0, 33.0), (7500.0, 10500.0), (1.10, 1.24)),
        _c("LW", (17.0, 39.0), (28.0, 36.0), (7500.0, 10500.0), (1.05, 1.22)),
    )
}

#: The club groups of the full-swing sets: one set for each group. The clubs of a group come in
#: turn.
CLUB_GROUPS: Mapping[str, tuple[str, ...]] = {
    "driver": ("DR",),
    "woods": ("3W", "5W", "7W"),
    "hybrids": ("2H", "3H", "4H", "5H", "6H"),
    "irons": ("2i", "3i", "4i", "5i", "6i", "7i", "8i", "9i"),
    "wedges": ("PW", "GW", "SW", "LW"),
}

#: The clubs in turn for the sets that are not for one club group: each club shape of the club
#: model (driver, iron, wedge) and a range of speeds and launch angles.
MIXED_CLUBS: tuple[str, ...] = ("DR", "3W", "4H", "5i", "7i", "9i", "PW", "SW")

#: The clubs of the chips.
CHIP_CLUBS: tuple[str, ...] = ("PW", "GW", "SW", "LW")
