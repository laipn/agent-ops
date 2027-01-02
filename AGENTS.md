# Agent operations rules

These rules govern how an agent works on the computer and on the shared box. Each rule says whether code enforces it or whether it is policy the agent follows.

## Pushing changes

- When the owner agrees with a design or asks for a change, treat it as approval to make the change and push it, with tests and commits on the way. Agreement includes replies such as "yes", "sure", "do it", "try it", "let's do it that way", and "fix it". Do not ask again before pushing. Policy.
- Push as soon as the repository's tests and checks pass, then report the commit link in one line. Policy.
- Push fast-forward only. Never force-push, rewrite pushed history, or skip a check. Policy.
- If a push is blocked or a check fails, tell the owner right away instead of working around it. Policy.
- Ask the owner first before any of these steps, even inside an approved change. Policy.
  - Deleting files or data the agent did not create.
  - Uploading anywhere new.
  - Sending a message to anyone.
  - Adding a check, or changing a check's criteria.
- When the wording of a request seems off, do what the owner clearly meant. When the meaning is unclear, push back with a better wording instead of guessing. Policy.

## Proposed changes

- When Loom proposes or requests a change, check whether the change would lose something useful or conflict with an existing rule. Policy.
- When it would, say so plainly in the same reply. Name what would be lost, or name the existing rule, and give the reason. Policy.
- Then follow Loom's decision. A request to make the change is Loom's decision. After that decision, make the change. Policy.
- After Loom decides, do not hold the change, refuse it, or ask Loom to decide again. Policy.
- When the change would lose nothing useful and would not conflict with an existing rule, make the requested change without raising a debate. Policy.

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

- When cloud or coordinator work is ready, commit and push it to `main` without waiting for an explicit “commit/push” ask, and without asking first. Infer that intent from finished work. Lai works alone and undoes a land they do not want.
- Push straight to `main`. Do not open a pull request. Fast-forward only, never force. If `main` has moved, update locally and push a fast-forward.
- After video-editing `main` moves, keep the PC's installed stream-build skill on that tip: sync `%USERPROFILE%\.selects\skills\stream-build` (and `.installed-sha`) to `origin/main` with a maintenance job. Do not leave the install on an old SHA while new BUILD rules are treated as live. A main move that skips the push job's install sync still needs this pull.
- Policy.

## Graphics card and exports

- The runner decides by trying how many gpu-lane jobs run at once, as [Graphics-card workers and model jobs](#graphics-card-workers-and-model-jobs) explains. Ollama model work uses the Ollama runner: it loads the model and, after in-flight asks finish, keeps parallel slots equal to the worker count.
- Run one Resolve export at a time. The runner allows one resolve-lane job at a time, which covers Resolve exports.
- Never change a Resolve project or timeline while Resolve is exporting.

## Graphics-card workers and model jobs

The runner (`runner/job_runner.py`, v6.1.7) finds by trying how many gpu-lane jobs of one kind run well together. It does not estimate graphics memory. Each kind keeps a worker count, `num_workers`. The runner adds one worker while the card has room, and it removes workers as soon as the computer shows overload.

Ollama jobs on port 11434 also go through `runner/ollama_runner.py`. While asks are in flight, that helper leaves the live slot count alone. After those asks finish, it applies the new `num_workers` and restarts the server once with the matching slot count.

This pattern is additive increase, multiplicative decrease (AIMD), as in network congestion control. Here the decrease goes straight to the count of jobs still running, instead of halving.

### Lanes

- The resolve lane runs one job at a time, and the cpu lane runs as many jobs at once as the machine has CPUs. The runner reads that count with `os.cpu_count()` at startup, and uses 1 when the count cannot be read.
- A job with no `# runner-lane:` line is exclusive. It starts only when every lane is idle, and no other job starts while it runs. An unknown lane name is treated the same way.
- Gpu-lane jobs of one kind run in parallel up to that kind's `num_workers`. The ceiling is 64 (`RUNNER_GPU_MAX_WORKERS`), or `RUNNER_GPU_MAX` when that is set to a positive number. The runner still adds one worker at a time and stops when the card is full or out of memory. 64 is the most it may reach, not a target.

### A job's kind

A gpu-lane job's kind comes from `# runner-kind: <kind>` in its first 30 lines. Without that tag, the runner infers the kind from the script when exactly one known kind matches. Otherwise the kind is `unknown`. Unknown jobs run one at a time and never probe, as they did before v6.0.0.

Since v6.1.0, `# runner-role: load` is ignored. The Ollama runner loads the model. A job with `# runner-role: worker` is still keyed as `<kind>:worker`.

Since v5.6.2, the kind key also includes the model, as `<kind tag>[:worker]@<model12>`:

- For an Ollama job, the model name comes from `# runner-model: <ollama model name>` in the first 30 lines. Without that tag, the runner takes the model name from a `"model": "..."` literal in the script when there is exactly one.
- The runner reads that model's digest from Ollama `GET /api/tags`, which works without loading the model, and `model12` is the first 12 hex characters of the digest. When Ollama is unreachable or the model is not listed, `model12` is the model name instead, and the runner logs that.
- For whisper, demucs or another model file, the job names the file with `# runner-model-file: <path>`. Then `model12` is the first 12 hex characters of the file's SHA-256 hash. The runner caches the hash by path, size and modification time, so it hashes each file only once.
- Other jobs that do not use Ollama keep their current key.
- A model swap or a new quantization gives a new key, and a new key starts at one worker.
- Put every setting that changes memory use into the kind tag itself, for example `# runner-kind: vision:p4`.
- The runner log and `gpu_workers.json` show the full key.

### Worker count state

The file `gpu_workers.json` beside the runner holds these fields for each kind:

- `num_workers`: the worker count. It starts at 1, never goes below 1, and never goes above the ceiling.
- `last_probe_at`: when the kind last probed. The next probe waits for a fixed 30s cooldown (`RUNNER_PROBE_COOLDOWN_S`).
- `probing` and `probe_until`: whether a probe window is open, and when it closes. A runner restart closes an open window.
- `locked`: whether the kind's ceiling is locked. A locked kind never probes.
- `locked_at`, `locked_reason` and `locked_free_vram_mb`: when the ceiling was locked, which overload signal locked it, and the free graphics memory in megabytes (MB) at that moment. These fields exist only while the kind is locked.
- `shared_ok_since`: when a shared-memory lock first saw the running vision jobs at or under 512 MB of shared graphics memory. This field exists only while that 16s window is open.

The file also counts, under `requeues`, how often the runner requeued each job. To reset a kind, delete its entry while the runner is stopped. Since v6.0.0, the runner no longer reads `gpu_kind_stats.json`. Since v6.0.1, it drops the v6.0.0 backoff fields from `gpu_workers.json` and keeps each kind's `num_workers`.

### One kind at a time

- While gpu-lane jobs run, the active kind is the kind of the oldest running one.
- When none run, the kind admitted last stays active while one of its queued jobs is ready to start. A job is not ready while it waits on a queued or running `# runner-after:` job. Otherwise the oldest ready queued gpu-lane job sets the kind.
- Queued gpu-lane jobs of other kinds wait, so one kind's overload never lowers another kind's count.

### Starting jobs and probing

- A queued job of the active kind starts while fewer than `num_workers` jobs of that kind run.
- When `num_workers` jobs run and more of the kind wait, the runner probes. It raises `num_workers` by 1 and starts one more job when all of these hold:
  - The kind's ceiling is not locked.
  - `num_workers` is below the ceiling, and no probe window is open.
  - At least 30s (`RUNNER_PROBE_COOLDOWN_S`) have passed since the kind's last probe.
  - No job of the kind started or was killed in the last 20s (`RUNNER_GPU_UTIL_WINDOW_S`).
  - Average graphics-card use over those 20s, from at least 4 samples, is below 99% (`RUNNER_GPU_UTIL_FULL`). A single low sample does not count as room.
  - No overload signal shows.
- A probe opens a 60s probe window (`RUNNER_PROBE_WINDOW_S`).
- When the window closes with no overload, the kind keeps the higher count.

### Overload signals

- **Graphics memory spill.** The process trees of running gpu-lane jobs hold more than 512 megabytes (MB) of shared graphics memory (`RUNNER_SHARED_SPILL_MB`) for 16s (`RUNNER_SHARED_SPILL_S`). Shared graphics memory is system memory (DRAM) that the card borrows when its own memory is full.
  - On Windows, the runner reads the `GPU Process Memory\Shared Usage` counter without opening a window. Without the counter, or on other systems, the runner skips this check.
  - A value of 0 turns the check off.
- **Ollama spill.** A model on the runner's Ollama (port 11434) shows `size_vram` below `size` in `GET /api/ps`. An already-spilled model counts. The Ollama runner restarts 11434, reloads the model fully onto the GPU, and lowers slots and `num_workers` until it fits. If even one slot still spills, it stops admitting jobs of that kind. Port 11435 belongs to the other local model server, and a spill there never counts.
- **Host CPU or memory cap.** The runner will not start a job while RAM is at or over 95% (`SWAP_LOAD`). Gpu-lane jobs ignore the 95% CPU cap when starting, probing, and staying running. Cpu-lane, resolve-lane, and exclusive jobs still wait while CPU is at or over 95% (`CPU_LOAD`). If RAM stays at or over 95% for 16s, the runner kills the newest running job. If CPU stays at or over 95% for 16s, the runner kills the newest running non-gpu job. A `pause_gaming` hold may start while CPU or RAM is at or over 95%, and the host cap does not kill that hold. A ceiling locked earlier with reason `cpu` unlocks at once. The previous RAM lock was 99%.
- **Out of memory.** A running gpu-lane job prints out-of-memory text, or a gpu-lane job exits non-zero with out-of-memory text or the `STATUS_NO_MEMORY` exit code.

### Responding to overload

- When a signal fires while 2 or more jobs of the active kind run, the runner kills the newest one's process tree and requeues that job at the front of the inbox. It sets `num_workers` to the count still running.
- For 20s after a kill (`RUNNER_OVERLOAD_SETTLE_S`), the runner ignores new signals so memory can settle. A signal that persists after that kills the next newest job.
- A job that crashed with an out-of-memory error counts as the removed worker. `num_workers` drops to the count still running, no other job is killed, and the crashed job is requeued.
- The runner requeues a job at most 3 times (`RUNNER_GPU_REQUEUE_MAX`). After that, the job ends as failed. A requeued run sends no completion webhook; the job's final run does.
- Every signal locks the kind's ceiling at the `num_workers` it leaves, whether or not a probe window was open, and closes the probe window. A signal at the one-worker floor locks it too.

### Passive trim on graphics-card saturation

Since v6.0.2, the runner lowers a kind's `num_workers` by 1, without killing any job, when the graphics card stays saturated at that count.

- The runner trims a kind only when it meets every condition below:
  - `num_workers` is above 1, and the running jobs of the kind equal `num_workers`.
  - No probe window is open, and no job of the kind started or was killed in the last 60s.
  - No overload is current, and the kind is not trim-locked at this count.
- The trim happens when average graphics-card use over the last 60s (`RUNNER_GPU_SAT_WINDOW_S`) is at least 99% (`RUNNER_GPU_SAT_UTIL`). The samples must cover that window.
- A trim kills nothing. The next worker that ends is not replaced, so the running count falls to the new `num_workers`. The runner records `trimmed_from` and `trimmed_at`, restarts the saturation window, and logs `GPU SATURATION TRIM`. It never trims below 1.
- At the lower count, the kind stays there while graphics-card use stays at or above 99%. After another full 60s at or above 99%, the runner trims the kind again while `num_workers` is above 1.
- When graphics-card use drops below 99% and a probe returns `num_workers` to `trimmed_from`, the runner sets a trim lock. The lock stops the kind from stepping down and back up again and again. A kind whose ceiling an overload locked at `trimmed_from` still probes back up to that locked count, never past it.
- The trim lock clears on the same rules as a ceiling unlock. It clears after 30m with no running or queued jobs of the kind, or 15m after the trim lock. An overload also clears it, and so does a change of `num_workers` for another reason. The runner logs `GPU TRIM UNLOCK`.

### Locked ceiling

Since v6.0.1, an overload locks the ceiling instead of starting a backoff timer.

- A locked kind keeps running up to its `num_workers` jobs, but it never probes `num_workers` + 1. Waiting longer never unlocks it on its own, short of the time limit below.
- The runner records `locked_reason` as the overload signal that locked the ceiling.
- A ceiling locked with `locked_reason` `cpu` unlocks at once. The CPU cap no longer locks gpu-lane workers.
- A shared-memory lock (`locked_reason` `shared_spill`) unlocks when the running vision jobs and the processes they started stay at or under 512 MB of shared graphics memory (`RUNNER_SHARED_SPILL_MB`) for 16s (`RUNNER_SHARED_SPILL_S`). That is the same reading that locked the ceiling: the card is no longer borrowing that much system memory for those jobs. If no vision job is running, the sum is zero, so the lock can clear 16s after the last vision job ends. Whole-card free graphics memory does not unlock a shared-memory lock, because a rise in free card memory does not show that those jobs have stopped spilling.
- Any other lock, including an Ollama-model spill lock, still unlocks when live free graphics memory, read with `nvidia-smi`, is at least 2048 MB (2 GB) above `locked_free_vram_mb` (`RUNNER_UNLOCK_FREE_VRAM_JUMP_MB`). A game, Goose or another program has then freed graphics memory. Killing workers does not move a loaded Ollama model back onto the card, so that lock still waits for the card itself to free memory.
- Every lock also unlocks when either of these happens:
  - The kind has had no running or queued jobs for 30m (1800s) (`RUNNER_UNLOCK_IDLE_S`). A ceiling from an earlier session then does not stick.
  - 15m (900s) has passed since `locked_at` (`RUNNER_UNLOCK_AFTER_S`), even while a batch keeps running. A one-off spike then cannot pin a long batch.
- Unlocking clears `locked`, `locked_at`, `locked_reason`, `locked_free_vram_mb` and `shared_ok_since`, and the kind probes again from its current `num_workers`. The runner logs each unlock as `GPU UNLOCK`.
- When free graphics memory cannot be read at lock time, a lock that uses the free-VRAM jump records none, and only the idle rule or the time limit unlocks it. A shared-memory lock does not use that jump.
- The runner checks for unlocks every 10s (`RUNNER_UNLOCK_CHECK_S`), also while no gpu-lane job runs.
- With one job of the kind running, the runner never kills. It writes `GPU OVERLOAD AT FLOOR` to `runner.log` and the job log, and it sends an `overload_floor` notification at most once every 600s per kind (`RUNNER_FLOOR_WARN_S`). The job runs to its end. Typical causes are an Ollama model that alone is too large for the card, for example from its `num_ctx` or `OLLAMA_NUM_PARALLEL` setting, and one job that alone fills system memory.
- Each running job that saw a signal reports it in its completion notification.
- Since v6.1.0, a job that uses Ollama does not start while the model is partly on the processor. The Ollama runner reloads the model fully onto the GPU first, or it refuses admission.

```mermaid
flowchart TD
  Q[Queued gpu-lane job] --> K{Is its kind the active kind?}
  K -- no --> W[Wait]
  K -- yes --> N{Do fewer than num_workers jobs of the kind run?}
  N -- yes --> S[Start]
  N -- no --> P{Ceiling unlocked, below the ceiling, cooldown passed, card use under 99%, and no overload?}
  P -- no --> W
  P -- yes --> I[Raise num_workers by 1, open the probe window, and start]
  O[Overload signal] --> C{Do 2 or more jobs of the kind run?}
  C -- yes --> X[Kill and requeue the newest job, and set num_workers to the count still running]
  C -- no --> F[Warn at the floor and kill nothing]
  X --> L[Lock the ceiling at the new num_workers]
  F --> L
  L --> U{Shared-memory lock and vision jobs at or under 512 MB shared memory for 16s, or another lock and free graphics memory up 2 GB, or kind idle 30 min, or 15 min since the lock?}
  U -- yes --> E[Unlock and probe again from the current num_workers]
  U -- no --> L
```

### Ollama jobs

When several jobs use the same loaded Ollama model, Ollama shares that one copy of the model. Each extra Ollama job adds only its own working memory, such as its context and key-value cache.

The runner flags a gpu-lane job as using Ollama when its script mentions `ollama` or port 11434, or when its kind is a vision kind. Those jobs use the Ollama runner in `runner/ollama_runner.py`.

### Ollama runner

Since v6.1.0 there is no separate load job. The Ollama runner owns the server on `127.0.0.1:11434`. It never touches Goose on `11435`.

- Before an Ollama job starts, and only when no asks of that kind are in flight, the runner starts or restarts 11434 with `OLLAMA_NUM_PARALLEL` equal to that kind's `num_workers`, then loads the model named by `# runner-model:`.
- While asks are in flight, the live slot count stays as it is. A new `num_workers` is stored as `pending_workers` and applied only after those asks finish. Then the runner restarts 11434 once with the matching slot count and reloads the model.
- The runner does not kill in-flight asks just because the worker count changed. While `pending_workers` is set, it starts no replacement asks, so the in-flight set can finish. Overload may still kill the newest worker. A spill still reloads the model fully onto the GPU.
- The gpu lane still forks one more worker at a time until the model spills. A probe that wants to raise `num_workers` waits until in-flight asks finish, then restarts the server once with that many slots.
- A model that is already spilled is not a safe baseline. The runner reloads it fully onto the GPU, lowering slots and workers until the whole model fits, or it stops admitting jobs of that kind. A load that fails because the GPU is out of memory counts as a spill.
- `# runner-role: load` is ignored. Worker jobs may still say `# runner-role: worker` and `# runner-model:`.
- Every request a worker job sends should include a `keep_alive`, for example `"2m"`, so active work keeps the model loaded.
- Exit 75 still means a job held for Goose for 6h did not run. A worker job may still exit 75 if the model is missing after the runner tried to load it.

Submit the worker jobs together. The runner starts them at the kind's stored `num_workers` and probes upward from there.

### Example jobs

A worker job:

```python
# runner-lane: gpu
# runner-kind: vision:p4
# runner-role: worker
# runner-model: example-vision:latest
# runner-rule: <rule> step <n>
import json, sys, urllib.request
OLLAMA, MODEL, KEEP = "http://127.0.0.1:11434", "example-vision:latest", "2m"

def ask(prompt, image_b64):
    body = {"model": MODEL, "prompt": prompt, "images": [image_b64], "stream": False, "keep_alive": KEEP}
    req = urllib.request.Request(OLLAMA + "/api/generate", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=600).read())["response"]

for batch in []:                       # replace with the job's own batches of images
    for image_b64 in batch:
        print(ask("Describe the image.", image_b64))
sys.exit(0)
```

### Choosing and shaping jobs for the runner

The runner works best for repeatable, batchable background work split into many small-to-medium jobs.

- **Keep each gpu-lane job small in both graphics memory and runtime whenever possible, about 1m to 30m each.** Small jobs let `num_workers` fit the card closely, and a killed and requeued job loses little work. Use a large-memory gpu-lane job only when the model or the task cannot be split, because the runner adds parallelism across jobs, not inside one job.
  - Short jobs also let runner reloads swap in at natural idle gaps, and they keep retries after an out-of-memory error or exit 75 cheap.
- **Prefer gpu-lane work with high graphics-card compute use relative to its graphics memory.** The runner probes when card use is low. When a job holds much graphics memory but waits on the processor or the disk, the card looks idle, and the runner probes for a worker that the memory cannot carry.
- **Keep memory use consistent within a kind.** A kind's `num_workers` fits its typical job. Mixing light and heavy jobs under one kind tag lets a heavy job overload a count learned from light ones. Put settings that change memory use into the kind tag, for example `vision:p4` versus `vision:p8`. Do not reuse a kind tag for unrelated one-off jobs.
- **Submit shared-model work as parallel worker jobs.** The Ollama runner loads the model and, after in-flight asks finish, keeps slots equal to `num_workers` (see [Ollama runner](#ollama-runner)).
- **Make jobs safe to retry.** A retried or resubmitted job should skip units it already finished, and it should write outputs without corrupting partial work. Jobs run again in these cases:
  - On overload, the runner kills and requeues the newest worker.
  - The runner requeues a job that crashes with an out-of-memory error. Each job gets at most 3 requeues.
  - A worker exits 75 when its model is not loaded, and a job held for the other local model server for 6h ends with exit 75 before it starts.
- **Do not use the runner for interactive or low-latency tasks.** Jobs run hidden at Idle priority, queue behind earlier work, and wait while the other local model server is active.
- **Avoid multi-hour single gpu-lane jobs when the work can be chunked.** A long job keeps its kind active for hours, so other kinds wait. It is costly to kill and requeue, it delays runner reloads, and it loses much of its progress if it is interrupted.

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
- When you start a helper, Task sub-agent, or Project worker, start it so it also uses agent-ops. A Project worker must clone a repository whose AGENTS.md and .cursor/ install those rules. A Task helper starts with a clean context, so put the agent-ops rules it needs in the brief, including this rule. Policy.
- Before starting a worker, follow [Hook install](#hook-install). Policy.
- Act as soon as the split is clear. Do not wait for the human to ask.
- Concrete fork trigger: when a design or decision is settled and the next work is a long autonomous land (BUILD/FF, a serial queue, a rebuild) while this tab still has other Q&A or steering, create that session now. Do not keep the land in the same tab until the human asks to fork.
- When the human requests a new task while this session still has work in progress, start a new session to finish that current work, and take the new task in this session. Do this in particular when the new task would mean suspending the current work. The new session is a Project child / worker with its own chat URL, briefed so it can finish without them.
- This repository installs the stop check for that rule from [laipn/agent-trigger](https://github.com/laipn/agent-trigger): the hooks, recorders and always-on rule named in its [Cursor doc](https://github.com/laipn/agent-trigger/blob/main/docs/cursor.md#worked-example-new-task-while-work-is-running), under `.cursor/`.
- The installed check runs when a turn ends. It reports a miss when the human gave a new task while work was already running and the reply has no new worker link.
- The check does not start the session. The stop hook reports the miss.
- Keep short status, FAQ answers, and pure background worker reports that need no human steering in the current session.
- Do not spawn a new session for every minor update or when a background worker with no human conversation is enough.
- If the human never engages and that session's purpose sits idle for a while, stop or archive it. Do not leave unused sessions open forever.
- When a session or tab was opened for a bounded purpose (e.g. a gate decision, a one-shot land, a side investigation) and that purpose is done — landed, decided, or clearly abandoned — and the human was using it, tell them they can close that session/tab. Use a `DONE: [Task](https://cursor.com/agents/<id>):` line that says so explicitly (e.g. `DONE: [Close this tab](https://cursor.com/agents/<id>): This tab's purpose is finished — you can close it.`).
- Do not ask them to close the main ongoing coordinator thread.
- Do not nag; one clear notice when the purpose completes is enough.
- Policy.

## Hook install

- Loading this repository installs its Cursor hooks. `.cursor/hooks/install_agent_ops_hooks.py` copies the hook set from [laipn/agent-trigger](https://github.com/laipn/agent-trigger) into the Cursor hook folder the running project actually uses. That folder is the project `.cursor/` when the project has its own `hooks.json`, and `~/.cursor/` when Cursor is running from the user hook folder. Policy; the `sessionStart` and `beforeSubmitPrompt` hooks run the installer.
- The install is complete only when that folder has `hooks.json`, every referenced script, `fire_question.py`, `question_stop.py`, `ensure_question_tick.py`, the tick loop, the question recorders, and the current open-question rule. Do not leave a partial install. If a required source file is missing, the installer writes nothing. Policy.
- User-level hooks live in `~/.cursor/hooks.json` and run from `~/.cursor/`, so their commands use `./hooks/`. Project hooks live in `<project>/.cursor/hooks.json` and run from the project root. Do not treat a bare `~/hooks` folder as the live Cursor hook folder. Policy.
- Before starting a worker, read the hook config. Confirm every hook script path in that config exists. If the live folder is partial, run `python .cursor/hooks/install_agent_ops_hooks.py` and confirm the required files exist after the copy. Policy.
- Stop a leftover worker by its real process id. Never paste a placeholder. Policy.

## Keep working

- Keep working. Only block if you are waiting on user-input.
- When a worker goes idle while its task is unfinished, the coordinator checks that worker and sends it the next step.
- When a worker reports and its task is still unfinished, the coordinator sends that worker the next step before the coordinator ends its turn. A worker notice is not enough.
- An idle worker with unfinished work is not a reason to stop, unless the work is waiting on user input.
- This repository installs that next-step trigger from [laipn/agent-trigger](https://github.com/laipn/agent-trigger): the hooks, recorders and always-on rule named in its [Cursor doc](https://github.com/laipn/agent-trigger/blob/main/docs/cursor.md#worked-example-coordinator-next-step), under `.cursor/`.
- The installed check runs when a turn ends. It reports a miss when a worker reported unfinished work and the coordinator stopped without sending that worker the next step.
- The check does not send the next step. The stop hook reports the miss.
- Do not create a new task for every question. Group questions on the same point into one tracked task. A follow-up on that same point updates that task. A new task is only for a new point. The tracked task stays the record of that point. Do not keep a separate internal question list.
- On every turn, and at least every 5 minutes, mark each recorded question as being answered, answered, or unanswered. A STATUS line that only says the check is underway does not count as answered. An unanswered question needs a worker whose job is that answer.
- When a question is answered, keep its task open for an hour. Then move it automatically to Done if it still has no follow-up. If a follow-up question is asked about that same point, take that same task out of Done. Keep grouping a question chain into one task. If Lai asks about an old question, take that same task out of Done. If Loom asks about an old question, take that same task out of Done.
- Dump the open questions every hour unless the same questions were already dumped. Do not block the turn waiting for that answer.
- This repository installs that open-question trigger from [laipn/agent-trigger](https://github.com/laipn/agent-trigger): the hooks, recorders, tick script and always-on rule named in its [Cursor doc](https://github.com/laipn/agent-trigger/blob/main/docs/cursor.md#worked-example-open-question), under `.cursor/`. Cursor has no timer hook, so `.cursor/hooks/ensure_question_tick.py` starts a background loop that runs the tick script every five minutes while the machine stays up.
- The installed check runs on every turn and at least every 5 minutes. It reports a miss when a recorded question is unanswered, and when a user question has no corresponding tracked task.
- When a question is answered, the check keeps that task open for an hour. It then moves the task automatically to Done if it still has no follow-up. If a follow-up question is asked about that same point, it takes that same task out of Done. It keeps grouping a question chain into one task.
- If Lai asks about an old question, the check takes that same task out of Done. If Loom asks about an old question, it takes that same task out of Done.
- Every hour the check dumps the open questions unless the same questions were already dumped.
- The check does not answer the question, start a worker, or wait. The stop hook and the 5-minute tick report the miss.
- Policy.

## Implied fixes

- When Lai implies a fix, do the fix. Say in that reply that you are doing it. When the fix is done, say how it was fixed. Do not stop at a recommendation. Policy.

## Human-facing messages

- Before a user-visible reply, fire the prefix trigger and lead the reply with one of these labels. Each prefix starts on its own line. Keep the form `Prefix: [Task](https://cursor.com/agents/<id>):`.
- This repository installs that trigger from [laipn/agent-trigger](https://github.com/laipn/agent-trigger): the hooks, recorders and always-on rule named in its [Cursor doc](https://github.com/laipn/agent-trigger/blob/main/docs/cursor.md#worked-example-reply-prefixes), under `.cursor/`.
- The installed check runs when a turn ends. It reports a miss when the prefix trigger did not fire or the user-visible reply has no prefix line.
- The check does not rewrite the reply. The stop hook reports the miss.
  - Every prefix is the label, then a colon, then the task name as a markdown link to the worker chat for that task, then a colon.
  - The sentence follows on that same line or the next line.
  - A new prefix always starts a new line.
  - Example: `STATUS: [Broken PPV diagram](https://cursor.com/agents/<id>): The diagram still fails on GitHub.`
  - `STATUS: [Task](https://cursor.com/agents/<id>):` — a finished fact that is not the finish itself. A finished check stays under `STATUS` or `ANSWER`.
  - `PLAN: [Task](https://cursor.com/agents/<id>):` — a planned edit.
  - `CHECK: [Task](https://cursor.com/agents/<id>):` — a check that is underway. A finished check stays under `STATUS` or `ANSWER`.
  - `EDIT: [Task](https://cursor.com/agents/<id>):` — when an edit is made, lead with `EDIT: [Task](https://cursor.com/agents/<id>):` and summarize what changed.
  - `NEED YOU: [Task](https://cursor.com/agents/<id>):` — blocked on a human decision or answer. Stays first when blocked.
  - `CLARIFICATION: [Task](https://cursor.com/agents/<id>):` — a question that does not stop the work.
  - `WARNING: [Task](https://cursor.com/agents/<id>):` — something suspected to be an issue. Lead with `WARNING: [Task](https://cursor.com/agents/<id>):` when not blocked.
  - `ANSWER: [Task](https://cursor.com/agents/<id>):` — the reply answers a question. Lead with `ANSWER: [Task](https://cursor.com/agents/<id>):` unless blocked or carrying a warning. `ANSWER: [Task](https://cursor.com/agents/<id>):` marks the sentence that answers the question.
  - `FOLLOW UP: [Task](https://cursor.com/agents/<id>):` — an optional next step that does not need an answer. `PLAN: [Task](https://cursor.com/agents/<id>):` stays for a planned edit.
  - `DONE: [Task](https://cursor.com/agents/<id>):` — when a task ends, the reply uses `DONE`. When a task or deliverable is finished, use `DONE`.
- A CLARIFICATION line ends with a question mark.
- A FOLLOW UP line ends with a question mark.
- When a reply fits more than one prefix, use only the highest: NEED YOU, WARNING, EDIT, ANSWER, CLARIFICATION, FOLLOW UP, PLAN, CHECK, DONE, SUMMARY, STATUS.
- Use `SUMMARY: [Task](https://cursor.com/agents/<id>):` only after a long reply, the short version at the end.
- If a check is underway, use `CHECK`. `PLAN` stays for a planned edit. A finished check stays under `STATUS` or `ANSWER`. Use `STATUS` only for a finished fact that is not the finish itself.
- When a task ends, the reply uses `DONE`. When a task or deliverable is finished, use `DONE`. Use `STATUS` only for a fact that is not the finish itself.
- When `STATUS: [Task](https://cursor.com/agents/<id>):` and `PLAN: [Task](https://cursor.com/agents/<id>):` both appear, `STATUS: [Task](https://cursor.com/agents/<id>):` comes first.
- When `STATUS: [Task](https://cursor.com/agents/<id>):` and `CHECK: [Task](https://cursor.com/agents/<id>):` both appear, `STATUS: [Task](https://cursor.com/agents/<id>):` comes first.
- Do not bury a need-you ask inside a status paragraph. If both appear, put `NEED YOU: [Task](https://cursor.com/agents/<id>):` first, then `STATUS: [Task](https://cursor.com/agents/<id>):` for the rest.
- When a reply is blocked, put `NEED YOU: [Task](https://cursor.com/agents/<id>):` first, even if the reply also answers a question, carries a warning, or makes an edit.
- Prefer one short labeled block over long prose. Policy.
- Product UI collapsible/tool dropdowns cannot be color-coded or fully suppressed by agents. Minimize user-facing noise: don't paste huge tool dumps; keep `STATUS: [Task](https://cursor.com/agents/<id>):` lines short so the label is what they scan. Policy.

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
