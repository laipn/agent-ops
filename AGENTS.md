# Agent operations rules

These rules govern how an agent works on the computer and on the shared box. Each rule says whether code enforces it or whether it is policy the agent follows.

## Working on the computer

- Do computer work only through the hidden job runner (`runner/job_runner.py`). Never use Shell on the computer, because even a listing opens a visible console. Reading and copying files (Read, CopyToBox, CopyFromBox) open no window and are allowed. Policy.
- The one exception to the no-Shell rule is a single hidden Shell call to restart a dead runner. Policy.
- Never probe whether the computer is online. Policy.
- Start background or scripted Windows processes hidden (`pythonw.exe`, `-WindowStyle Hidden`, or `CREATE_NO_WINDOW`). The runner starts every job hidden. Enforced for runner jobs; policy elsewhere.
- Run jobs at Idle priority. Push and maintenance jobs set it themselves. Policy in each job.
- Never launch Resolve. Never stop or kill Goose, its app, or its Ollama on port 11435. Never read or run the find-music folder. Policy.
- Never stop or kill a process the agent did not start. The runner kills only a job's own process tree, and only when that job is cancelled or times out. Policy; the runner follows it for its own jobs.

## Job names and lanes

- Name each job with the prefix of the work it belongs to. The local config file `%RUNNER_HOME%\runner_local.json` lists the prefixes in use and what each one means, under `lane_prefixes`. That file is never committed.
- Never submit one workstream's job under another prefix, and never touch another prefix's jobs. Policy.
- The runner also has execution lanes, set by `# runner-lane: resolve | gpu | cpu` in the job's first 30 lines. A job with no lane is exclusive. Enforced by the runner.

## Job tags

- Every job declares, in its first 30 lines, one of `# runner-rule: <rule> step <n>`, `# runner-readonly: yes`, or `# runner-maintenance: yes`. Doc pushes, repo unpacks and syncs, and runner self-updates are maintenance.
- The runner never refuses an untagged job. It starts it and records it as a hand fix in `handfixes.jsonl`. Enforced as a record, not a block.

## Waiting on jobs

- Never poll the computer with repeated reads or copies while a job runs.
- The job-finished webhook routine writes `/workspace/runner-done/<job name>.json` on the box. Wait with one blocking box Shell loop on that file, checking about every 2s, for up to about 12m.
- If the loop times out, or will not start, fall back to one check of the job's done file or log on the computer. Short jobs sometimes write no marker.
- Policy.

## Pushes

- Pushes are serial: one push job at a time, and the next waits for the previous to land or stop. Policy; the `repo-clone` lock (`# runner-lock: repo-clone`) keeps two repo jobs from running at once. Enforced only between jobs that name that lock.
- Push fast-forward only, never force. A push job fetches again before pushing and leaves its commit local if origin moved. Policy in each push job; see `runner/templates/bp_push.py`.

## Cloud agent git lands

- When cloud or coordinator work is ready, commit and push it without waiting for an explicit “commit/push” ask. Infer that intent from finished work and from the PR / Commit and Push / Changes chrome near the prompt (per Lai, 2026-12-15).
- Open or update pull requests without waiting. Batch related lands into fewer PRs when that saves usage.
- After video-editing `main` moves (merge or FF), keep the PC's installed stream-build skill on that tip: sync `%USERPROFILE%\.selects\skills\stream-build` (and `.installed-sha`) to `origin/main` with a maintenance job. Do not leave the install on an old SHA while new BUILD rules are treated as live (per Lai, 2026-12-16). Cloud PR merges that skip the push job's install sync still need this pull.
- Policy.

## Graphics card and exports

- Run one local graphics-card job and one export at a time. The runner allows one resolve-lane job at a time, which covers Resolve exports. Since v5.6.0 the runner admits gpu-lane jobs by measured graphics-memory reservation, with no default limit on their number (a limit applies only when `RUNNER_GPU_MAX` is set), a second gpu-lane job starts only while graphics-card and processor use are below 95%, and when memory errors happen while several gpu-lane jobs run, the job admitted last is blamed. So one graphics-card job at a time is policy beyond that.
- Never change a Resolve project or timeline while Resolve is exporting.
- Scale local models to free graphics memory while the computer's owner is gaming. Policy.

## Goose

- The only allowed unload of Goose's model is the runner's `keep_alive 0` request. The runner sends it only when a graphics-card job needs more graphics memory than is free and Goose has been quiet at least 5m. It also requires that no job is driving Goose. The runner enforces these conditions.
- Agents never unload, stop, or kill Goose themselves. Policy.

## Usage attribution

- Tag every helper the agent starts with a category: build-edit, check-tooling, push, media-build, research, or other.
- Append each helper to a local helpers log, `<usage log folder>/helpers.jsonl`, with the task key, the helper id, and a note. The log is never committed.
- For a usage analysis, total turns, tool calls, and run time per category from session logs, and always include the main agent's own turns as a `main` category.
- Policy.

## Parallel sessions and tabs

- When work splits into streams that should stay separate — for example the human is steering one design thread while another stream needs long autonomous work, two serial queues that must not stomp each other, or a decision-blocked land next to unrelated Q&A — create a new session (Project child / worker with its own chat URL) for one of the streams and send the human that link at once. Do not ask them to open it, and do not wait for their OK before creating it.
- The same user-visible reply that says a session was created must include its clickable chat URL (for example `https://cursor.com/agents/<id>`). Creating the session without that link in that reply is a miss; pasting the link later is only a stopgap, not the fix.
- Brief the new session in the kickoff so it can start without them.
- Act as soon as the split is clear. Do not wait for the human to ask.
- Concrete fork trigger: when a design or decision is settled and the next work is a long autonomous land (BUILD/FF, a serial queue, a rebuild) while this tab still has other Q&A or steering, create that session now. Do not keep the land in the same tab until the human asks to fork.
- Keep short status, FAQ answers, and pure background worker reports that need no human steering in the current session.
- Do not spawn a new session for every minor update or when a background worker with no human conversation is enough.
- If the human never engages and that session's purpose sits idle for a while, stop or archive it. Do not leave unused sessions open forever.
- When a session or tab was opened for a bounded purpose (e.g. a gate decision, a one-shot land, a side investigation) and that purpose is done — landed, decided, or clearly abandoned — and the human was using it, tell them they can close that session/tab. Use a `DONE:` line that says so explicitly (e.g. `DONE: this tab's purpose is finished — you can close it.`).
- Do not ask them to close the main ongoing coordinator thread.
- Do not nag; one clear notice when the purpose completes is enough.
- Policy.

## Human-facing messages

- Lead every user-visible reply with one of these labels on its own first line (or as the first words):
  - `STATUS:` — FYI only; no reply needed.
  - `NEED YOU:` — blocked on a human decision or answer; wait.
  - `DONE:` — deliverable finished; reply optional.
- Do not bury a need-you ask inside a status paragraph. If both appear, put `NEED YOU:` first, then `STATUS:` for the rest.
- Prefer one short labeled block over long prose. Policy.
- Product UI collapsible/tool dropdowns cannot be color-coded or fully suppressed by agents. Minimize user-facing noise: don't paste huge tool dumps; keep STATUS lines short so the label is what they scan. Policy.

## Section use in large docs

- When the main agent session or a helper works from a large skill or doc, over about 50,000 characters, it logs which sections it opens. A doc that size is too large to keep in context whole, so the agent reads it section by section. The log shows which sections are rarely needed.
- The main session passes this policy on in every helper brief. The log records `who`, so the tally can separate the main session from helpers.
- For each section opened, one line goes into a local usage log, `<usage log folder>/section-reads.jsonl`. The log stays local and is never committed. Each line is JSON (JavaScript Object Notation).
- Each line records these fields:
  - `ts`: the time.
  - `who`: `main`, or the helper's id.
  - `task`: the task key.
  - `work`: the work type, one of edit, build, check, or review.
  - `section`: the section anchor.
  - `kind`: one of rule, policy, recipe, diagram, changelog, glossary, editing, or other.
  - `lines`: the line range.
  - `used`: yes, no, or partly.
  - `why`: a short note.
- Logging schedule: the main session and helpers log sections on every run that reads the large doc, counting main and helper runs in the local log, until 100 such runs are logged. After that, they log only a 5% random sample of runs.
- Ongoing quality check: on 5% of real edit runs, picked at random, the main session also starts a shadow helper. The shadow helper gets the same request but works from a slimmed copy of the doc. In that copy, bulky blocks such as recipes, changelogs and diagrams are replaced by one-line pointers to the full text. The shadow result is never pushed.
- The main session scores both runs and appends the scores to a local results log, `<usage log folder>/slim-results.jsonl`, which is never committed. The scores are:
  - scripted findings on each result;
  - edit-check misses;
  - how close the shadow diff is to the real run's diff;
  - tool calls;
  - time.
- The main session tallies section use by section and by kind after the first 100 logged runs, and again at each full review. It then proposes moving rarely used material into separate files that are opened on demand. Each split proposal cites the shadow results.
- The main session only proposes splits. The doc's owner decides, because some docs keep one source file by policy.
- Policy, not enforced by code.

## Secrets

- Never commit or print secrets. The runner reads its webhook signing secret from a file next to it at send time and never logs it.
- The completion webhook address, the computer paths and the job-name prefix meanings live in `%RUNNER_HOME%\runner_local.json`. The runner reads that file at startup, and it is never committed. Without that file the runner sends no webhook call.
- Do not read the signing secret file or any key file.
- `.gitignore` covers secret files, caches, and logs.
