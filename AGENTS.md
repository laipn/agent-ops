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

- Run one local graphics-card job and one export at a time. The runner allows one resolve-lane job at a time, which covers Resolve exports. The runner admits gpu-lane jobs by measured graphics memory, as [Graphics-card admission and model jobs](#graphics-card-admission-and-model-jobs) explains. So one graphics-card job at a time is policy beyond that.
- Never change a Resolve project or timeline while Resolve is exporting.
- Scale local models to free graphics memory while the computer's owner is gaming. Policy.

## Graphics-card admission and model jobs

The runner (`runner/job_runner.py`, v5.6.1) decides how many gpu-lane jobs run together from measured graphics memory.

### Lanes and parallel gpu-lane jobs

- The resolve lane runs one job at a time, and the cpu lane runs up to two.
- A job with no `# runner-lane:` line is exclusive. It starts only when every lane is idle, and no other job starts while it runs. An unknown lane name is treated the same way.
- Gpu-lane jobs run in parallel when each new job's reservation fits. There is no limit on how many run together unless `RUNNER_GPU_MAX` is set to a positive number.
- While another gpu-lane job runs, a queued gpu-lane job starts only while graphics-card use and processor use are both below 95%.

### A job's kind and its reservation

A gpu-lane job's kind comes from `# runner-kind: <kind>` in its first 30 lines. Without that tag, the runner infers the kind from the script when exactly one known kind matches. Otherwise the kind is unknown. The runner keeps each kind's measurements in `gpu_kind_stats.json` beside the runner.

When a gpu-lane job ends, the runner records the job's peak graphics-memory increase over the level at its start, and its peak system-memory increase. Since v5.6.1, the record of a job that uses Ollama is the same increase, with nothing added for a model that was already loaded.

A clean solo run is a run with no other gpu-lane or resolve-lane job, exit 0, and no out-of-memory, spill, or swap error. A kind is unmeasured until it has one.

For a measured kind, the reservation is the 95th percentile of its last 20 clean solo runs, plus any error bump (see [Errors, blame, and bumps](#errors-blame-and-bumps)). The graphics-memory reservation is at least 256 megabytes (MB).

### When a gpu-lane job starts

- An unmeasured or unknown kind runs alone. It waits until no other gpu-lane job runs, and other gpu-lane jobs wait while it runs. A job requeued to run alone after an out-of-memory error does the same.
- A measured kind starts beside running gpu-lane jobs when free graphics memory, minus what running gpu-lane jobs were promised but have not used yet, covers its reservation plus a 1.5 gigabyte (GB) margin.
- Free system memory must also cover the kind's system-memory reservation plus a 2 GB margin. The system-memory check holds the job back only while another gpu-lane job runs.
- A gpu-lane job that has waited 10m holds back later gpu-lane jobs until it starts.

```mermaid
flowchart TD
  Q[Queued gpu-lane job] --> K{Kind measured, and not marked to run alone?}
  K -- no --> A[Wait until no gpu-lane job runs, then run alone]
  K -- yes --> B{Another gpu-lane job runs, and the card or processor is at 95% or more?}
  B -- yes --> W[Wait]
  B -- no --> F{Free graphics memory minus promised memory covers the reservation plus 1.5 GB?}
  F -- no --> W
  F -- yes --> S[Start beside the running gpu-lane jobs]
```

### Errors, blame, and bumps

- When an out-of-memory error, an Ollama spill to the processor, or heavy swapping is flagged while gpu-lane jobs run, the runner blames the gpu-lane job admitted last. A job running alone blames itself.
- The blamed job's kind gets a reservation bump of at least 2 GB, or half its current reservation if that is larger.
- A gpu-lane job that ends with a non-zero exit and an out-of-memory error is requeued once. The retry runs alone only when the crashed job is itself the blamed job. When a newer gpu-lane job is blamed, the retry runs normally, not alone.
- A kind is marked suspect when it got two or more blame bumps within its last 10 runs, or when its clean solo peaks spread widely (largest above 1.5 times the median). The flag is a report that suggests splitting the kind tag. The flag does not change scheduling by itself.
- After each clean solo run, a kind's bump drops by 10% of its size right after it was last raised, so the bump is gone after 10 clean solo runs. A new bump resets the fade. A fade never clears a suspect flag.

### Ollama jobs

A loaded Ollama model already uses graphics memory, so the free graphics memory the runner reads already excludes it. When several jobs use the same loaded model, Ollama shares that one copy of the model. Each extra Ollama job adds only its own working memory, such as its context and key-value cache.

The runner flags a gpu-lane job as using Ollama when its script mentions `ollama` or port 11434, or when its kind is a vision kind.

### Load jobs and worker jobs

- A load job loads the model first, before any worker job needs it. The load job gives the model a short keep-alive (time to live), so Ollama unloads the model by itself soon after the worker jobs stop. The load job has its own kind, so its measurement captures the model's size.
- Worker jobs use the model that the load job loaded, and they never load it themselves. Before each batch, a worker job checks that its model is loaded. When the model is not loaded, the worker job does nothing and exits cleanly (a no-op).
- Worker jobs have their own kind, separate from the load job. Each kind's measurements then stay separate.
- Splitting jobs into a load job and worker jobs is a convention for how jobs are written. The runner does not enforce it.

### Fixed in v5.6.1: the model size counted twice

Before v5.6.1, `gj_end` in `runner/job_runner.py` added the size of the Ollama model loaded on port 11434 at the job's start to the recorded increase of any job the runner flagged as using Ollama. The addition was meant to make a warm run count like a cold load.

A worker job starts with the model already loaded, so its increase is only its own working memory. The addition put the model's size on top of that, and at admission the worker kind reserved the model's memory again, although free graphics memory already excludes the loaded model.

Since v5.6.1, `gj_end` records only the job's own increase. Each record still keeps the model size loaded at the start, as `ollama_loaded_at_start_mb`, for information only.

Records written before v5.6.1 keep their old values. A kind whose earlier records include the model size keeps a larger reservation until newer runs replace those records in its last 20 clean solo runs, or until the kind gets a new name.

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
