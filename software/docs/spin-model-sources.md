# Spin model: the sources of the table

Issue #194, 12 December 2026. This document is the source report of the table of the spin model
(`flopshot.analysis.spinmodel.CLUB_SPIN`, [vision design](vision-design.md) section 8.7.2).

## 1 The rule

Owner decision of 12 December 2026: the model uses amateur numbers, not tour numbers. A row uses
amateur data where a usable public source exists. The other rows keep the tour value, scaled with
the ball speed. Each row cites its source and the date of the source (`ClubSpin.source` and
`spinmodel.SOURCES`).

A usable amateur source is a public table of a launch monitor maker or of a research body that
gives, for one club and one described group of amateur players (handicap or speed), the mean ball
speed, the mean launch angle and the mean spin rate measured on the shots of these players. A
target value, an optimizer value or a value of a fitting guide is not usable. A value that is not
traced to such a table is not in the table.

The pages were read on 12 December 2026. The speeds are in mph as in the sources (1 mph =
0.44704 m/s).

## 2 The sources that were examined

| Source | Date | Clubs | Player groups | Values | Quality | Used |
| --- | --- | --- | --- | --- | --- | --- |
| TrackMan, "Trackman Combine Averages", in the TrackMan articles "Spin rate", "Ball speed" and "Launch angle" (`https://www.trackman.com/blog/golf/spin-rate`, `.../ball-speed`, `.../launch-angle`) | Articles of 23 September 2024. The date of the measurements and the number of players are not given. The same values are in a copy with the upload date January 2019 (`https://hankhaney.com/app/uploads/2019/01/ball_data.pdf`, "TrackMan Combine Averages"). | Driver only | Male amateur: scratch or better, handicap 5, 10, 14.5 ("average golfer"), bogey golfer. Female amateur: scratch or better, handicap 5, 10, 15. | Ball speed, launch angle and spin rate for each group (table 3.1) | One source of a launch monitor maker, groups by handicap. The method is not described. | Yes: the row `DR` |
| TrackMan, PGA Tour averages, the table before the update of May 2024 (`https://support.trackmangolf.com/hc/en-us/article_attachments/7349801987483` and `.../7349802113051`, a table in yards and a table in metres) | The table gives no date and no data year. The values are public since 2019 or earlier: the driver row is also in R&A report R07 "Analysis of Trackman data gathered at World Long Drive events" (November 2019, table 3). The 12 spin rates are also in Golf Monthly, "What is the average spin rate of a PGA Tour pro with every club?" (28 December 2023), which calls them the averages of 2022. The table was replaced on 2 May 2024. | Driver to pitching wedge (12 rows) | PGA Tour players | Club speed, ball speed, launch angle, spin rate and others | One controlled source, tour players. The attachments were too large to read directly; their rows were read in the text of a web search (3-wood to pitching wedge), and the driver row and the spin rates were read in the two copies. | Yes: the tour rows (`3W`, `5W`, `3H`, `3i` to `9i`, `PW`) |
| TrackMan, "Introducing updated Tour averages" (`https://www.trackman.com/blog/golf/introducing-updated-tour-averages`) | 2 May 2024 (data of 2023) | Driver to pitching wedge | PGA Tour and LPGA Tour players | Only as images. As text: the driver (171 mph, 10.4°, 2545 RPM) and the 6-iron (14.0°, 6204 RPM) in the TrackMan articles of 23 September 2024; the ball speed and the spin of each club in Golf Monthly, "How far PGA Tour players hit every club in the bag" (updated 26 February 2025), without the launch angle. | One controlled source, tour players | No: the launch angles of the woods and the irons were not available as text. Compared with the older table, the spin rates differ by 5.2 % or less (the driver −5.2 %, the 3-iron −4.9 %, the hybrid +3.4 %) and the ball speeds are 2 mph to 4 mph higher. |
| USGA and R&A, report R22-01 "Launch conditions of male and female golfers of different skill levels" (`https://www.usga.org/content/dam/usga/pdf/Equipment/R22-01%20...pdf`) | May 2019 | Driver and 6-iron | Male and female golfers by skill category | Tables of ball speed, launch angle and spin rate by group (from the search text; the numbers were not read) | Probably the best amateur source for the 6-iron | No: the page could not be read (HTTP 403 at each address that was tried). No number of it is used. |
| Golf Digest, "Worried your irons aren't spinning enough? Think again" (M. Stachura) | 29 June 2024 | 7-iron | The testers of the Hot List (not described) | Spin only: about 6000 RPM (players irons) and 5300 RPM (game improvement irons), Rapsodo MLM2 Pro | Few and mixed data, no ball speed and no launch angle | No: not usable by the rule |
| Yang et al., "The effects of different iron shaft weights on golf swing performance", Frontiers in Bioengineering and Biotechnology 12:1343530 | 6 February 2024 | 7-iron | 20 male amateurs (handicap below 10, and 16 to 36) | Ball speed and launch angle; no spin rate | Controlled study, but no spin | No: no spin rate |
| TrackMan Optimizer "standard assumptions" (in the TrackMan articles of 23 September 2024) | 23 September 2024 | Driver, 6-iron, pitching wedge | None: assumed club speeds (94, 80 and 72 mph) | Optimal values, not measurements | Model values | No: not usable by the rule (see section 3.2) |
| Fitting guides and blog tables of launch and spin ranges | Various | All clubs | Not described | Target ranges | No method and no data set | No |

## 3 Results

### 3.1 The driver

The TrackMan Combine averages of the driver against the model (`a` = 0, the reference shot is
the group "average golfer", handicap 14.5: 3275 RPM at all speeds):

| Group | Ball speed (mph) | Launch angle (°) | Spin rate (RPM) | Model / data |
| --- | --- | --- | --- | --- |
| Male, scratch or better | 161 | 11.2 | 2896 | 1.131 |
| Male, handicap 5 | 147 | 11.2 | 2987 | 1.096 |
| Male, handicap 10 | 138 | 11.9 | 3192 | 1.026 |
| Male, handicap 14.5 ("average golfer") | 133 | 12.6 | 3275 | 1.000 |
| Male, bogey golfer | 131 | 12.1 | 3127 | 1.047 |
| Female, scratch or better | 131 | 12.7 | 2831 | 1.157 |
| Female, handicap 5 | 125 | 12.0 | 3027 | 1.082 |
| Female, handicap 10 | 119 | 12.4 | 3207 | 1.021 |
| Female, handicap 15 | 111 | 13.6 | 3287 | 0.996 |
| PGA Tour, table before May 2024 | 167 | 10.9 | 2686 | 1.219 |
| PGA Tour, data of 2023 | 171 | 10.4 | 2545 | 1.287 |

The model before issue #194 (the tour row, exponent 0.25) gave 0.738 to 0.919 for the nine
amateur groups (2425 RPM to 2662 RPM).

The choice of the form:

- The spin of the amateur groups is nearly flat (2831 RPM to 3287 RPM) from 111 mph to 161 mph.
  It does not rise with the ball speed. Over the groups it falls a little as the speed rises:
  the least-squares exponent of the spin over the ball speed (logarithms) is −0.28 for the nine
  groups, −0.53 for the five male groups and −0.90 for the four female groups. A better player
  has less spin loft.
- A floor (for example 3200 RPM below 150 mph, on the tour row) is not used: it has a step at
  the floor speed, and above it the spin falls to the tour value, which is not the value of an
  amateur.
- A negative exponent is not used: there are no data below 111 mph, and the spin would rise with
  no limit at low ball speeds.
- Thus the exponent is 0: the model gives the spin of the reference group at all ball speeds and
  launch angles.
- The reference group is the male "average golfer" (handicap 14.5), the group that TrackMan gives
  as the average male amateur. The mean of the five male groups (3095 RPM) would give errors of
  −5.8 % to +9.3 % for the nine groups, against −0.4 % to +15.7 % with 3275 RPM. The difference
  is small against the uncertainty of 30 %.

### 3.2 The other clubs

No usable amateur source was found for the other clubs. Thus their speed exponents were not
checked against amateur data. Only for information (not usable by the rule): the TrackMan
Optimizer standard assumptions are 5956 RPM at 16.9° for a 6-iron at 80 mph club speed and
8408 RPM at 26.7° for a pitching wedge at 72 mph club speed. With the smash factors of the tour
table (6-iron 127 / 92, pitching wedge 102 / 83, an assumption of this report), the model gives
about 6360 RPM (+7 %) and 9100 RPM (+8 %). The statement of issue #194 that the model is 10 % to
23 % high for an amateur 6-iron could not be checked: its probable source (report R22-01) could
not be read.

### 3.3 A known limit

At amateur ball speeds the tour rows of the fairway woods, scaled with the exponent 0.5, give
about the spin of the driver or less. With the ball speed of the `3W` at the tour ratio to the
driver ball speed (158 / 167), the `3W` is 9 % below the driver at a driver ball speed of
111 mph, 3 % below at 125 mph and 0.4 % below at 133 mph (the table is in
[vision design](vision-design.md) section 8.7.2). With the same player a 3-wood usually has
more spin than a driver. No amateur data were found to correct the woods.
