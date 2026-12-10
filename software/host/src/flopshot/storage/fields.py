"""Data keys of the records that are also console command words of the controller.

The word ``flash`` is a firmware console command that fires the emitters (firmware main.c;
controller-link.md section 7.1 gives its acknowledgement time). It is also a data key of the
records:

- the ``flash`` object of the controller shot record (controller-link.md section 4.3), which
  ``shot.json`` keeps in ``controller_record`` (shot-record-format.md section 5.1);
- the flash index of an image label (shot-record-format.md section 5.9.3) and of
  ``truth.json`` (shot-record-format.md sections 13.2 and 13.4), the flash number of the
  analysis result objects, and the column of the benchmark file ``centres.csv`` that uses
  the same number.

The source scan of the safety tests (tests/test_core_safety.py) finds each arm command text
outside the arm manager. This module is the only module that has the text of the data key:
the other modules import the constant. Owner decision of 10 December 2026.

Rules for this module (the safety test checks them): text constants only. No import (except
``__future__``), no function, no class, no call. Thus it cannot send a line to a controller.
"""

from __future__ import annotations

FLASH_KEY = "flash"
"""The data key ``flash`` (see the module text). It is NOT a command: never send it."""
