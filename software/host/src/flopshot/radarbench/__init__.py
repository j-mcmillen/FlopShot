"""Test bench for the radar club detection of the firmware (issue #413).

The bench runs the C code of the detectors (``software/firmware/main/radar_detector.h``) on the
computer, on radar I/Q data from a generator, from shot records and from missed-shot dumps.
``software/docs/radar-detector-bench.md`` is the specification.

THE DATA OF THE GENERATOR IS A MODEL. It is not a measurement of a real swing. A result of the
bench does not prove that a detector operates on the board.

This package must not import Qt.
"""
