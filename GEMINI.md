# Instructions for Antigravity in this repository

Every Antigravity session in this repository obeys the instructions in `CLAUDE.md`.
`CLAUDE.md` is the single source of truth for the pre-work checks, the development flow, the pull request record, the writing rules and the hardware safety rules.
Where `CLAUDE.md` says "Claude" or "Claude Code", the rule applies to Antigravity in the same way.

@[CLAUDE.md](CLAUDE.md)

## Antigravity mapping

Use these tool and model settings to follow `CLAUDE.md` in Antigravity:

- **Subagents:** Start a build agent, a reviewer or a fix agent with `invoke_subagent` (type `self`). The reviewer is always a new subagent that did not see the build. Start search and read-only helper agents with type `research`. Give the hardware safety rules of `CLAUDE.md` to each subagent.
- **Parallel build agents:** Use more than one build agent at the same time only when your user selects that option in the interview. Give each build agent its own branch and isolated workspace (`Workspace` set to `share` or `branch`, or a dedicated git worktree) so two agents do not change the same file.
- **Role labels on GitHub:** Each issue comment and each pull request comment tells the role and the tool, for example `Main session (Antigravity)`, `Build agent (Antigravity)`, `Reviewer (Antigravity)` or `Fix agent (Antigravity)`.
- **Pull requests:** Antigravity never merges pull requests. Your user merges them.
- **GitHub CLI on Windows:** If `gh` is not on the default shell `PATH`, look for it in the standard GitHub CLI installation folder.

## Model settings for Antigravity subagents

In Antigravity, the main session uses the model that your user selected in the UI.
The `invoke_subagent` tool selects the model of a subagent by tier (`inherit`, `pro`, `flash`, `flash_lite`).
The table maps the model table of `CLAUDE.md` to these tiers:

| Step | Who | Antigravity model setting |
| --- | --- | --- |
| Marks on the issues, interview | The main session | The model selected by your user in the UI |
| Build | Build agents (`self`) | `pro` at most (`Model="pro"`) |
| Pull request (open, keep up to date) | The session that does it | No change of model |
| Review | The reviewer (`self`) | `pro` at most (`Model="pro"`) |
| Check of the review, decisions | The main session | The model selected by your user in the UI |
| Corrections | Fix agents (`self`) | `pro` at most (`Model="pro"`) |
| Final check, report | The main session | The model selected by your user in the UI |
| Search and read only (find files, read logs) | Helper agents (`research`) | `flash` or `flash_lite` |

- Always set `Model` explicitly when you start a subagent. Do not leave `Model` as `inherit` when the main session uses a model above `pro`.
- Only your user changes a limit, and only for one task. The pull request description tells it.
