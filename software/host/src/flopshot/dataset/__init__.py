"""Dataset tools (milestone 6, issues #39 and #40). This package must not import Qt.

- ``index``: the sessions of the data root and a summary of each record; ``Filter``, ``apply``.
- ``edit``: label changes of the shot browser (one record or many, undo, mark as bad).
- ``reference_index``: the reference data (reference.json) of a record for these tools.
- ``annotation_edit``: the path of a change of the image labels (annotations.json).
- ``stats``: the statistics of each session, the CSV file and the HTML report (``report``).
- ``export``: the manifest of a data set, with or without a copy of the record folders.
"""

from flopshot.dataset.edit import EditError, Editor, EditResult, LabelEdit, RunningSession
from flopshot.dataset.export import ExportError, ExportResult, SkippedRecord, export_manifest
from flopshot.dataset.index import (
    DataIndex,
    Filter,
    IndexProblem,
    RecordSummary,
    SessionSummary,
    apply,
)
from flopshot.dataset.stats import (
    SessionStats,
    session_stats,
    stats_by_session,
    write_csv,
    write_report,
)

__all__ = [
    "DataIndex",
    "EditError",
    "EditResult",
    "Editor",
    "ExportError",
    "ExportResult",
    "Filter",
    "IndexProblem",
    "LabelEdit",
    "RecordSummary",
    "RunningSession",
    "SessionStats",
    "SessionSummary",
    "SkippedRecord",
    "apply",
    "export_manifest",
    "session_stats",
    "stats_by_session",
    "write_csv",
    "write_report",
]
