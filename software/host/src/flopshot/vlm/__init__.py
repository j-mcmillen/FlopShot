"""VLM labeller (task V10-T1, issue #111): image labels from a vision language model.

- ``interface``: the ``Labeller`` protocol, the request and the result, ``to_command``.
- ``prompt``: the one request text of all backends (``PROMPT_VERSION``), the JSON answer schema
  and the parser of the answer.
- ``factory``: ``make_labeller(settings)``; the function is off by default.
- One module for each backend: ``claude_api``, ``gemini_api``, ``claude_cli``, ``gemini_cli``.
  The factory imports a backend only when it is selected, so the owner can remove a backend
  module and its entry in ``factory.BACKENDS``.

The SDKs are optional (``uv sync --extra vlm``). API keys come only from the environment.
This package does not write files of a record: ``to_command`` gives a command of the image
label store (``flopshot.storage.annotations``), and the caller writes it.
"""
