# How to contribute to FlopShot

[CLAUDE.md](CLAUDE.md) gives the complete rules for the work in this repository. This document is a short introduction for a person.

## Safety

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](docs/safety.md) BEFORE YOU OPERATE THE HARDWARE.**

These rules come from [CLAUDE.md](CLAUDE.md), section "Safety rules for sessions and agents". They apply when hardware can be connected to your computer:

- Do not let a test or a program open a real serial port or write firmware to a real controller, unless you decided to do that action now. The tests use the simulated controller.
- Do not change the safety logic of the strobe and of the shot in the firmware as a part of another task.
- Do not send data to a running OpenGolfSim (port 3111) from a test.
- Only one process uses the real cameras at a time. Leave each camera in its stream mode.
- A test does not read or write the real settings file of the app.
- Analysis code does not read `truth.json`.
- Stop only the programs that you started.

## Set up

The capture app is in `software/host`. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then do these commands in that folder:

    uv sync
    uv run flopshot --sim

`--sim` uses a simulated controller and test cameras: no hardware is necessary. [The README of the capture app](software/host/README.md) gives the other commands. [The README of the firmware](software/firmware/README.md) tells how to build the firmware.

## Tests

- During the work: `uv run pytest -m light` (the fast tests), `uv run ruff check` and `uv run ruff format --check`.
- Before a pull request is ready: all tests of the files that your change selects. [The tiers of the tests](software/host/README.md#the-tiers-of-the-tests) gives the command.

## Work on an issue

1. Make sure that nobody works on the issue: it has no assignee, no label `in progress`, no comment that tells that the work started, and no open pull request.
2. Mark the issue: set yourself as the assignee, add the label `in progress`, and write a comment with your branch.
3. Open a draft pull request when the first part operates. Put `Closes #<issue>` or `Part of #<issue>` in the description.
4. A change of a format or of a behaviour changes the document in the same pull request. A change that a user of the app can see adds a line to [the changelog](software/host/CHANGELOG.md).
5. Remove the label when the pull request is merged or closed. If you stop before that, also remove the assignee and write a comment.

[CLAUDE.md](CLAUDE.md), section "Before the work", gives these steps in full.

Do not write personal data in an issue, a pull request or a commit: no e-mail address and no paths of a user folder.
