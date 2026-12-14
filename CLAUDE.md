# Instructions for Claude Code in this repository

These instructions are for each Claude Code session that works in this repository, for each
contributor. They do not depend on one computer, one account or one model.

## Words in this document

- **Your user**: the person who gives the tasks to your session. Each contributor has their own
  sessions.
- **The owner**: the owner of the repository on GitHub. The owner decides the design and the rules.
  Your user can be the owner or another contributor.
- **The main session**: the session that talks to your user. It uses the most capable model that
  your user has. The agents have a limit, see "The models of the sessions and of the agents".
- **An agent**: a session that the main session starts for one task (a build, a review or a
  correction). If your session cannot start agents, the main session does the build, and a new
  session that did not see the build does the review.
- **Your account**: the GitHub account that your session uses. This is the account of your user.

## Before the work: make sure that nobody does the same work

Two contributors did the same milestone two times because nothing on GitHub showed that the work
had started. Do these steps before the interview, not after it. They apply to all work on an
issue, also to work without the feature flow.

1. **Get the current state.** Fetch the remote. Read the issue again on GitHub: do not use a copy
   from earlier in the session.
2. **Look for other work.** Another person works on the issue if one of these is true:
   - it has an assignee;
   - it has the label `in progress`;
   - it has a comment that tells that the work starts, and no later comment that tells that it stopped;
   - an open pull request names the issue in its title or its description. Search for the issue
     number in the open pull requests: a pull request is shown in the "Development" part of the
     issue only if its description has a closing word.

   Do this check for each issue of the task, and for the other open issues of the same milestone.
   A pull request for one issue of a milestone frequently contains parts of the adjacent issues.
3. **If another person works on it, do not start.** Tell your user who works on it and where (the
   pull request or the branch). Your user decides with that person. Do not remove the assignee or
   the label of another person.
4. **Mark each issue that the work includes**, not only the first one:
   - set the assignee to your account (with the `gh` tool:
     `gh issue edit <number> --add-assignee @me`);
   - add the label `in progress`;
   - write the comment of the start: the person and the account, the branch, the list of the
     issues that the work includes and, after the interview, the decisions of the interview.
5. **Read the issue again after you marked it.** If another account marked it at the same time,
   the account that marked it later stops and tells its user.
6. **Open the draft pull request** when the first working part is pushed. Put `Closes #<issue>` in
   the description for an issue that the pull request completes. Put `Part of #<issue>` for an
   issue that stays open (for example when a check with the hardware remains).
7. **If the task becomes larger** during the work and includes one more issue, do steps 1 to 5 for
   that issue before you do the work.
8. **At the end**, remove the label `in progress` when the pull request is merged or closed. If the
   work stops before that, remove the label and the assignee, and write a comment with the reason
   and with the branch where the work is.

To find the issues that nobody works on, use the filter
`is:issue is:open no:assignee -label:"in progress"`.

A mark with no activity for 7 days is possibly old. Do not take the issue. Tell your user, who
asks the person.

## Development flow for planned feature work

Use this flow for planned features (the tasks of a milestone). The owner gave it on 10 December 2026
and confirmed it on 11 December 2026. A small correction or a documentation change does not need it.

1. **Interview.** Ask your user the questions that you need. Usual subjects: the scope, open design
   decisions, and work of other contributors in the same area. If a decision changes the design,
   it is a decision of the owner. If the work has 3 or more parts that can be made apart, also
   ask your user how to build it: with one build agent (the parts one after the other), or with
   more than one build agent at the same time (see "Work with more than one build agent at the
   same time"). Tell your user that the second method is faster but uses more tokens. Do not
   select the second method without the answer of your user.
2. **Build.** Agents build the features. Each feature has its own branch. An agent pushes its
   branch after each working part, not only at the end. A lost session must not lose more than one part.
3. **Pull request.** Open one pull request for each feature on GitHub when the first working part
   is pushed, as a draft. Do not wait until the feature is complete. If a feature depends on a
   feature that is not merged, stack the branches and the pull requests. When the build agent is
   done, put its report in the pull request description.
4. **Review.** A new agent reviews each pull request. The reviewer is never the agent that built
   the feature, and it does not get the conclusions of the build agent. The reviewer runs the code
   and tries to find faults. Post the findings of the reviewer as a comment on the pull request.
5. **Check of the review.** The main session examines each finding of the review. It does the
   important findings again itself. It decides which findings get a correction.
6. **Corrections.** Agents make the corrections on the same branch. Post the report of the fix
   agent as a comment on the pull request: each finding, what was changed, and what was not changed.
7. **Final check.** The main session runs the tests and the checks of the reviewer on the corrected
   branch. For the capture app, the tests are the tier "Light" and the tier "Changed" (the test
   files that the change selects), see "The tiers of the tests" in `software/host/README.md`. The
   tier "Full" runs each day on GitHub; run it by hand only when a change is wide. Before the main
   session tells that the pull request is ready, it makes sure that the branch contains the current
   `main`: a green check can be from an old base.
8. **Report.** There is one round of corrections. If the final check finds a fault after that round,
   do not start a second round. Write the fault in the pull request description and tell your user.

## Work with more than one build agent at the same time

The owner decided this on 13 December 2026, after a trial. It is an option, not the default. It
is possible when the work has 3 or more parts that can be made apart. It is faster, but it uses
more tokens: each agent reads the code again, and the join and the review of the joined state are
more work. The contributors have different subscriptions, thus your user decides in the interview
(step 1 of the flow). Without that answer, or for smaller work, use one build agent, which makes
the parts one after the other. The answer is for one task: ask again for the next task.

When your user selects it:

- Each agent has its own worktree and its own branch. The main session gives each agent a group of
  files. Two agents do not change the same file. If an agent must change a file of another group,
  it changes as little as possible and tells it in its report.
- **Contract first.** If the parts share an interface (a function, a file format, a record field),
  the main session writes that interface down before the agents start, and gives it to each agent.
- **Push after each part.** Each agent commits and pushes its branch after each working part. This
  rule has no exception: a lost session must not lose more than one part.
- The main session joins the branches into the branch of the pull request, one after the other. It
  resolves the conflicts and runs the tests of the joined state. A part that needs the work of
  another part (for example the caller of a new function) is made after the join, as a join step.
- The review is on the joined state, by one agent or by more than one agent with different angles.
  The rules of the flow do not change: a reviewer never built a part of the feature, there is one
  round of corrections, and each report is a comment that tells who wrote it.
- A time or a number that an agent measured while other agents used the computer is possibly
  wrong. The report tells the load, and the main session measures the important numbers again.

## The models of the sessions and of the agents

The owner decided this on 13 December 2026. A session with the most capable model uses much more
of the subscription of your user than a session with a model of the tier Opus. The table gives the
highest model for each step. "Opus at most" is a limit, not a necessary model: if your user does
not have a model of the tier Opus, use the most capable model below it that your user has. The
table names tiers, not versions.

| Step | Who | Model |
| --- | --- | --- |
| Marks on the issues, interview | The main session | The most capable model of your user |
| Build | Build agents | Opus at most |
| Pull request (open, keep up to date) | The session that does it | No change of model |
| Review | The reviewer | Opus at most |
| Check of the review, decisions | The main session | The most capable model of your user |
| Corrections | Fix agents | Opus at most |
| Final check, report | The main session | The most capable model of your user |
| Search and read only (find files, read logs) | Helper agents | Sonnet or Haiku is sufficient |

- When the main session starts an agent, it sets the model of the agent. Do not let an agent get
  the model of the main session by default when that model is above the limit of the table.
- A session that works alone on a task (a cloud session or a background session) obeys the same
  table. The agents that it starts for a build, a review or a correction use Opus at most.
- When your session starts such a session for a build, it starts it with Opus at most. Your user
  can ask for a different model for one task.
- If your user starts such a session with a more capable model, the limits for its agents stay.
- Only your user changes a limit, and only for one task. The pull request description tells it.

## Rules that go with the flow

- The pull request on GitHub is the record of the work. Keep the branch and the pull request up to
  date during the work, not only at the end. A person must be able to read on GitHub, in this
  sequence: the report of the build agent (the description), the findings of the reviewer (a
  comment), the decision of the main session on each finding (a comment), the report of the fix
  agent (a comment), and the result of the final check (a comment).
- A comment tells who wrote it: the build agent, the reviewer, the fix agent or the main session.
  All the sessions of one contributor write with the same account, so the account does not tell this.
- When the final check is done, remove the draft status of the pull request.
- Claude does not merge pull requests. Claude reviews, and a person merges. Your user merges the
  pull requests of your sessions.
- A pull request of another contributor: review it only when your user asks. Do not push to its
  branch. Do not post on it before your user agrees.
- The pull request description has these parts: what is in the pull request, the checks done with
  their numbers, what is not done, and the decisions for the owner.
- A report tells which numbers the main session measured itself and which numbers come from an agent.
- A fault outside the scope of the pull request gets no correction there. Write it in the description.
- The documents in `software/docs` are the specification. A change of a format or of a behaviour
  changes the document in the same pull request.
- Documents and code comments use simplified technical English, like the documents in `software/docs`.
- Do not write personal data in an issue, a pull request or a commit: no e-mail address and no
  paths of a user folder.

## Safety rules for sessions and agents

Hardware can be connected to the computer of your user. Give these rules to each agent that you start.

- Do not open a real serial port and do not write firmware to a real controller, unless your user
  asks for that action in the same conversation. The tests use the simulated controller.
- Do not change the safety logic of the strobe and of the shot in the firmware as a part of another
  task.
- Do not send data to a running OpenGolfSim (port 3111) from a test or an agent.
- Only one process uses the real cameras at a time. Leave each camera in its stream mode. An agent
  opens the real cameras only when its task tells it to.
- A test does not read or write the real settings file of the app.
- Analysis code does not read `truth.json`.
- Stop only the programs that your session started.
