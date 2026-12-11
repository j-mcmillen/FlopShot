"""The benchmark: measure the analysis against the truth of synthetic sessions, in the same way
each time (task V2-T5, issue #73; vision-design.md section 12.5).

- ``targets``: the first targets of each value, in one table (vision-plan.md, section 5).
- ``interface``: the analysis as the benchmark sees it: the input, the result interface, the
  empty analysis and the search for ``flopshot.analysis.analyse_record`` at run time.
- ``compare``: the comparison with ``truth.json`` and the statistics.
- ``resultfile``: the JSON object of ``analysis.json`` with the origin ``benchmark``. The
  file name rule is in ``flopshot.storage.results``.
- ``runner``: read the sessions, run the analysis, take the session lock and write results.
- ``report``: the CSV files and the HTML file.
- ``cli``: the command ``flopshot-benchmark``.

The package does not import Qt (vision-design.md section 4.3).
"""

from flopshot.benchmark.interface import Analysis, empty_analysis, resolve_analysis
from flopshot.benchmark.report import write_report
from flopshot.benchmark.runner import BenchmarkError, BenchmarkRun, run_benchmark
from flopshot.benchmark.targets import SHOT_KEYS, TARGETS, Target

__all__ = [
    "SHOT_KEYS",
    "TARGETS",
    "Analysis",
    "BenchmarkError",
    "BenchmarkRun",
    "Target",
    "empty_analysis",
    "resolve_analysis",
    "run_benchmark",
    "write_report",
]
