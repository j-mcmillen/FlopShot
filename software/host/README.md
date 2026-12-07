# FlopShot capture app

The program on the capture computer. It records the shots of FlopShot and shows if each capture was successful. Later it becomes the main FlopShot program.

**Status: milestone 1.** The project structure exists. The app has no functions at this time.

| Document | Contents |
| --- | --- |
| [Capture app design](../docs/capture-app-design.md) | The design |
| [Shot record format](../docs/shot-record-format.md) | How the app stores the shots |
| [Controller link](../docs/controller-link.md) | The records from the controller |

## Install (Windows)

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/).
2. Open a terminal in this folder (`software\host`).
3. Do the command `uv sync`. uv installs Python 3.13 and the packages of `uv.lock` in the folder `.venv`.

## Run

    uv run flopshot --env

## Make the example session again

    uv run python ../docs/examples/shot-record/make_example.py

## Tests and checks

    uv run pytest
    uv run ruff check
    uv run ruff format --check

GitHub Actions does the same checks on Windows for each pull request that changes this folder.

## Rules for the code

- Read the design before you change the code.
- The parts `link`, `core` and `storage` must not import Qt.
- Each pull request: Claude reviews it, then the author merges it. Justin merges the pull requests that Claude writes.
