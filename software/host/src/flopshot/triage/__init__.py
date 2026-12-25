"""The acceptance and triage report of a session (issue #420, command ``flopshot-triage``).

``model``: the data model (the contract between the parts). ``records``: the first failed step
of each record. ``conditions``: the "complete when" lines of critical path stages 3, 4 and 5.
``thumbs``: the small images. ``html``: the report file. ``cli``: the command.

No module of this package reads ``truth.json`` or writes into a session folder.
"""
