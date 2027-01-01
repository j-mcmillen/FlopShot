"""The analysis of one shot record (vision-design.md section 12).

Vision 4 builds this package. At this time it contains:

- ``errors``: the formulas of the error model (vision-design.md section 9), which the camera
  geometry study (task V2-T6, issue #74) and the tests use.
- ``types``: the constants of section 6.2 and the data types of sections 6 to 8 and 12.2.
  Task V4-T1 (issue #83) to task V4-T4 (issue #86).
- ``calibration``: the calibration values that the analysis uses (sections 6.5, 6.6), the range
  of the ball radius (sections 11.2, 11.3), ``MovementStatus`` (section 6.7), and the provider
  interface of the calibration input (``CalibrationProvider``, task V4-T4).
- ``settings``: ``AnalysisSettings``, the thresholds of the analysis (section 12.1). Task V4-T2.
- ``geometry``: the projection of camera points, the image of a sphere and the epipolar check.
- ``detect``: the detector interface and the first detector (section 7). Task V4-T1.
- ``flight``: steps 2 to 4, one path of the ball to all the pictures of the shot: the flash
  numbers, the positions, the velocity and the launch time (sections 8.2 to 8.4). Issue #627.
- ``flashes``, ``lenses``: the flashes of a record and the lenses of the two cameras.
- ``checks``: the comparison of the fit with the microphone and the radar (section 8.4).
- ``reference``: step 5, the launch angles (section 8.5). Task V4-T4.
- ``quality``: step 8, first version: the values and their status (sections 8.8, 10.2 to
  10.4). Task V4-T4; task V4-T5 adds the flags.
- ``spinmodel``: step 7 until Vision 8, the spin rate from a model (section 8.7.2). Task V4-T8
  (issue #150).
- ``pipeline``: ``analyse_record`` (section 12.2) and ``record_input`` (section 12.5). Task
  V4-T4.
- ``result``: the JSON object of ``analysis.json`` (section 8.9). Task V4-T6 (issue #88).
- ``cli``: the command ``flopshot-analyse`` (section 12.4). Task V4-T6.

The club step (V6-T1) and the measured spin (Vision 8) come later. The package does not import
Qt (vision-design.md section 4.3).
"""

from flopshot.analysis.pipeline import ANALYSIS_VERSION, analyse_record, record_input
from flopshot.analysis.settings import SETTINGS_VERSION
from flopshot.analysis.types import AnalysisInput, AnalysisResult

__all__ = [
    "ANALYSIS_VERSION",
    "SETTINGS_VERSION",
    "AnalysisInput",
    "AnalysisResult",
    "analyse_record",
    "record_input",
]
