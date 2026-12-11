"""The analysis of one shot record (vision-design.md section 12).

Vision 4 builds this package. At this time it contains:

- ``errors``: the formulas of the error model (vision-design.md section 9), which the camera
  geometry study (task V2-T6, issue #74) and the tests use.
- ``types``: the constants of section 6.2 and the data types of the detector (sections 6.4 and
  7.2). Task V4-T1 (issue #83).
- ``calibration``: the calibration values that the analysis uses (sections 6.5, 6.6) and the
  range of the ball radius (sections 11.2, 11.3). Task V4-T1.
- ``detect``: the detector interface and the first detector (section 7). Task V4-T1.

The other steps (sections 8 to 10) and ``analyse_record`` (section 12.2) come with the later
tasks of Vision 4. The package does not import Qt (vision-design.md section 4.3).
"""
