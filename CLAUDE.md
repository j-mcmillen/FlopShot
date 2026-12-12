# Instructions for Claude Code in this repository

## Development flow for planned feature work

Use this flow for planned features (the tasks of a milestone). The owner gave it on 10 December 2026
and confirmed it on 11 December 2026. A small correction or a documentation change does not need it.

1. **Interview.** Before the work starts, ask the owner the questions that you need. Usual subjects:
   the scope, open design decisions, and work of other contributors in the same area.
2. **Build.** Opus agents build the features. Each feature has its own branch. An agent pushes its
   branch after each working part, not only at the end. A lost session must not lose more than one part.
3. **Pull request.** Open one pull request for each feature on GitHub when the first working part
   is pushed, as a draft. Do not wait until the feature is complete. If a feature depends on a
   feature that is not merged, stack the branches and the pull requests. When the build agent is
   done, put its report in the pull request description.
4. **Review.** A new Opus agent reviews each pull request. The reviewer is never the agent that built
   the feature. The reviewer runs the code and tries to find faults. Post the findings of the
   reviewer as a comment on the pull request.
5. **Check of the review.** The main session (the most capable model, at this time Fable) examines
   each finding of the review. It does the important findings again itself. It decides which findings
   get a correction.
6. **Corrections.** Opus agents make the corrections on the same branch. Post the report of the fix
   agent as a comment on the pull request: each finding, what was changed, and what was not changed.
7. **Final check.** The main session runs the tests and the checks of the reviewer on the corrected
   branch.
8. **Report.** There is one round of corrections. If the final check finds a fault after that round,
   do not start a second round. Write the fault in the pull request description and tell the owner.

## Rules that go with the flow

- The pull request on GitHub is the record of the work. Keep the branch and the pull request up to
  date during the work, not only at the end. The owner must be able to read on GitHub, in this
  sequence: the report of the build agent (the description), the findings of the reviewer (a
  comment), the decision of the main session on each finding (a comment), the report of the fix
  agent (a comment), and the result of the final check (a comment).
- A comment tells who wrote it: the build agent, the reviewer, the fix agent or the main session.
- When the final check is done, remove the draft status of the pull request.

- Claude does not merge pull requests. Claude reviews and the author merges. The owner merges the
  pull requests of Claude.
- The pull request description has these parts: what is in the pull request, the checks done with
  their numbers, what is not done, and the decisions for the owner.
- A report tells which numbers the main session measured itself and which numbers come from an agent.
- A fault outside the scope of the pull request gets no correction there. Write it in the description.
- Before work on an issue starts, check the issue assignees. When work on an issue starts, write
  a comment on the issue and assign the issue to the GitHub account of the person working on it
  (with an agent, the active GitHub account, `@me`, for example
  `gh issue edit <number> --add-assignee @me`). If work stops before a pull request opens, remove
  the assignee (`gh issue edit <number> --remove-assignee @me`).
- Documents and code comments use simplified technical English, like the documents in `software/docs`.
