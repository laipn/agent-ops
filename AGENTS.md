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

- The runner's admission decides how many gpu-lane jobs run at once, as [Graphics-card admission and model jobs](#graphics-card-admission-and-model-jobs) explains. A load job followed by parallel worker jobs is the intended pattern for model work.
- Run one Resolve export at a time. The runner allows one resolve-lane job at a time, which covers Resolve exports.
- Never change a Resolve project or timeline while Resolve is exporting.
- Scale local models to free graphics memory while the computer's owner is gaming, with 1 or 2 workers. Policy.

## Graphics-card admission and model jobs

The runner (`runner/job_runner.py`, v5.6.5) decides how many gpu-lane jobs run together from measured graphics memory.

The design builds on a simple manual check: compare graphics-memory use before and after starting an application, and the difference is what it needs. The runner does this check by itself. It records each job's peak rise over the card's level at the job's start, counts only clean runs in which nothing else started or stopped, and resets estimates that drift too high.

### Lanes and parallel gpu-lane jobs

- The resolve lane runs one job at a time, and the cpu lane runs up to two.
- A job with no `# runner-lane:` line is exclusive. It starts only when every lane is idle, and no other job starts while it runs. An unknown lane name is treated the same way.
- Gpu-lane jobs run in parallel when each new job's reservation fits. There is no limit on how many run together unless `RUNNER_GPU_MAX` is set to a positive number.
- While another gpu-lane job runs, a queued gpu-lane job starts only while graphics-card use and processor use are both below 95%.

### A job's kind and its reservation

A gpu-lane job's kind comes from `# runner-kind: <kind>` in its first 30 lines. Without that tag, the runner infers the kind from the script when exactly one known kind matches. Otherwise the kind is unknown. The runner keeps each kind's measurements in `gpu_kind_stats.json` beside the runner.

Since v5.6.2, a job with `# runner-role: load` or `# runner-role: worker` in its first 30 lines is keyed as `<kind>:<role>`, so a load job and a worker job that share a kind tag keep separate measurements.

Since v5.6.2, the kind key also includes the model, as `<kind tag>[:<role>]`<model12>`:

- For an Ollama job, the model name comes from `# runner-model: <ollama model name>` in the first 30 lines. Without that tag, the runner takes the model name from a `"model": "..."` literal in the script when there is exactly one.
- The runner reads that model's digest from Ollama `GET /api/tags`, which works without loading the model, and `model12` is the first 12 hex characters of the digest. When Ollama is unreachable or the model is not listed, `model12` is the model name instead, and the runner logs that.
- For whisper, demucs or another model file, the job names the file with `# runner-model-file: <path>`. Then `model12` is the first 12 hex characters of the file's SHA-256 hash. The runner caches the hash by path, size and modification time, so it hashes each file only once.
- Other jobs that do not use Ollama keep their current key.
- The kind key includes the model digest, so a model swap or a new quantization starts fresh measurements. A new key starts unmeasured, so its first run follows the rules for unmeasured jobs in [When a gpu-lane job starts](#when-a-gpu-lane-job-starts).
- Put every setting that changes memory use into the kind tag itself, for example `# runner-kind: vision:p4`.
- The runner log and `gpu_kind_stats.json` show the full key. Older stats entries stay in the file, but the runner no longer uses them.

When a gpu-lane job ends, the runner records the job's peak graphics-memory increase over the level at its start, and its peak system-memory increase. Since v5.6.1, the record of a job that uses Ollama is the same increase, with nothing added for a model that was already loaded.

A clean run of a measured kind is a solo run: no other gpu-lane or resolve-lane job runs at any time during it, the job exits 0, and no out-of-memory, spill, or swap error occurs.

Since v5.6.3, a run of an unmeasured kind counts as clean when all of these hold:

- The job exits 0, and no out-of-memory, spill, or swap error occurs.
- No other gpu-lane or resolve-lane job starts or finishes during the run. Jobs that were already running when it started and keep running do not spoil it.
- No graphics-card (GPU) process outside the runner starts during the run. At the start of the run, the runner records the process ids (pids) that use the graphics card, from `nvidia-smi`, and checks them again every 2s. A new pid that does not belong to a runner job's process tree makes the run unclean, with the reason `outside GPU process <name>/<pid>` in the record. Without `nvidia-smi`, the runner skips this check and logs that.

A kind is unmeasured until it has one clean run.

For a measured kind, the reservation is the 95th percentile of its last 20 clean runs, plus any error bump (see [Errors, blame, and bumps](#errors-blame-and-bumps)). Since v5.6.2, each record counts with the job's own increase, `vram_delta_mb`, when the record stores it, and with `vram_mb` otherwise. The graphics-memory reservation is at least 256 megabytes (MB).

### Measurement expiry

Since v5.6.4, a kind whose newest clean sample, after any reset marker, is older than `RUNNER_MEASURE_MAX_AGE_S` (86400s, 24 hours) becomes unmeasured. The runner puts a reset marker after its records, so the old samples do not count in the next reservation. A value of 0 turns the expiry off. Since v5.6.5, this expiry is the only automatic way the runner measures a kind again.

### When a gpu-lane job starts

- Since v5.6.3, nothing new starts while an unmeasured or unknown job runs. No gpu-lane or resolve-lane job starts until it ends, so at most one unmeasured job runs at a time.
- An unmeasured or unknown job starts beside jobs that are already running when the usual checks pass: the card and processor are below 95% busy, and free graphics memory covers its requested graphics memory plus the 1.5 gigabyte (GB) margin.
- A job requeued to run alone after an out-of-memory error still runs alone. It waits until no other gpu-lane job runs, and other gpu-lane jobs wait while it runs.
- A measured kind starts beside running gpu-lane jobs when free graphics memory, minus what running gpu-lane jobs were promised but have not used yet, covers its reservation plus a 1.5 gigabyte (GB) margin.
- Free system memory must also cover the kind's system-memory reservation plus a 2 GB margin. The system-memory check holds the job back only while another gpu-lane job runs.
- A gpu-lane job that has waited 10m holds back later gpu-lane jobs until it starts.

```mermaid
flowchart TD
  Q[Queued gpu-lane job] --> U{An unmeasured job runs, or this job is marked to run alone and another gpu-lane job runs?}
  U -- yes --> W[Wait]
  U -- no --> K{Kind measured?}
  K -- no --> B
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

Since v5.6.5, the runner also gives two warnings. A warning does not stop the job, does not blame any job, and does not bump a reservation. Each warning is written once per job as `WARNING (runner): ...` in `runner.log` and in the job log, and the runner sends a notification.

- **Ollama model already spilled.** When a job that uses Ollama starts and a model on the runner's Ollama (port 11434) is already partly on the processor, the runner warns: `WARNING (runner): Ollama model already spilled to CPU/RAM when job started: ...`. A spill on the other local model server's Ollama (port 11435) does not warn. A model that spills after the job starts is still an error, with the usual blame.
- **Shared graphics memory.** On Windows, the runner reads the `GPU Process Memory\Shared Usage` counter for the process tree of each running gpu-lane job, without opening a window. If the tree holds more than `RUNNER_SHARED_SPILL_MB` (512 MB) of shared graphics memory, which is system memory (DRAM), for `RUNNER_SHARED_SPILL_S` (16s), the runner warns: `WARNING (runner): GPU job spilling to shared memory (DRAM+CPU): <X> MB shared GPU memory for <16>s`. A value of 0 turns this check off. Without the counter, or on other systems, the runner skips the check.

### Ollama jobs

A loaded Ollama model already uses graphics memory, so the free graphics memory the runner reads already excludes it. When several jobs use the same loaded model, Ollama shares that one copy of the model. Each extra Ollama job adds only its own working memory, such as its context and key-value cache.

The runner flags a gpu-lane job as using Ollama when its script mentions `ollama` or port 11434, or when its kind is a vision kind.

### Load jobs and worker jobs

The load job watches the model like this:

- It polls Ollama `GET /api/ps` on port 11434 every few seconds. An `expires_at` that moved forward since the last poll means a worker job used the model.
- While the model is in use, it re-sends the short `keep_alive`, so the model never expires in the middle of a wave.
- After a set idle time with no use, for example 2m, it unloads the model with `keep_alive: 0` and exits 0. A startup grace period comes first, so the worker jobs have time to start.
- The model therefore stays loaded exactly as long as worker jobs use it, with no gap where it expires early.
- If the load job dies, the short `keep_alive` lets the model expire soon after. Worker jobs then exit 75, as in step 3.

The role tags and exit code 75 are conventions for how jobs are written. The runner applies the role to the stats key, but it does not check that a job follows its role.

Exit 75 has two uses: a worker job whose model is missing exits 75, and the runner ends a job held for Goose for 6h (Defer to Goose) with exit code 75 before it starts. Both mean the job didn't run and should be resubmitted. The runner gives exit 75 no special status.

Follow this sequence for model work on Ollama:

1. Submit a load job with `# runner-role: load` in its first 30 lines. It loads the model with a short `keep_alive` (time to live), then stays running and keeps the model loaded until it sees that no worker job uses the model. Its measurement captures the model's size under its own key, so the model size is never counted twice. While it runs, the load job holds the model's memory as its own reservation, which is the correct accounting.
2. Once the model is loaded, submit the worker jobs with `# runner-role: worker` in their first 30 lines. Do not chain them with `# runner-after:` on the load job, because the load job ends only after the worker jobs are done.
   - The worker jobs use the model the load job loaded and never load it themselves.
   - Each worker job has its own kind, or the same kind with its distinct role, so its measurements stay separate from the load job.
   - Every request a worker job sends to Ollama includes the same short `keep_alive` as the load job. Each request resets the model's `expires_at`, so the worker job's use shows up, and Ollama's default keep-alive does not override the short one.
   - Before each batch, a worker job checks that its model is loaded.
3. A worker job that finds its model not loaded exits with code 75 and does nothing else. The runner never uses a run with a non-zero exit as a measurement, and reports it as failed. A no-op run therefore cannot shrink the kind's reservation to a tiny value, and the skip is never silent.
4. When worker jobs fail with code 75, run the load job again, then resubmit those worker jobs, so their work is not lost.
5. Submit the worker jobs together. The runner's admission decides how many of them run in parallel, from their measured reservations.

Since v5.6.3, a new worker kind gets measured without a deadlock. On the first wave, the new load job runs alone and is measured. The new worker waits while that unmeasured load job runs, then starts after it ends, finds no model, and exits 75. On the next wave, the load job is measured, so the unmeasured worker starts beside it while the model stays loaded, and that run measures the worker.

### Example jobs

A load job:

```python
# runner-lane: gpu
# runner-kind: vision-load
# runner-role: load
# runner-model: example-vision:latest
# runner-rule: <rule> step <n>
import json, sys, time, urllib.request
OLLAMA, MODEL, KEEP = "http://127.0.0.1:11434", "example-vision:latest", "2m"
POLL_S, IDLE_S, GRACE_S = 5, 120, 180

def post(path, body):
    req = urllib.request.Request(OLLAMA + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=600).read()

def expires_at():
    models = json.loads(urllib.request.urlopen(OLLAMA + "/api/ps", timeout=10).read()).get("models") or []
    for m in models:
        if MODEL in (m.get("name"), m.get("model")): return m.get("expires_at")
    return None

post("/api/generate", {"model": MODEL, "keep_alive": KEEP})   # load only, no prompt
print("MODEL LOADED", flush=True)
start = last_used = time.time(); seen = expires_at()
while True:
    time.sleep(POLL_S)
    now, cur = time.time(), expires_at()
    if cur is None: sys.exit(1)                               # the model is gone
    if seen is not None and cur > seen:                       # a worker request moved expires_at forward
        last_used = now
        post("/api/generate", {"model": MODEL, "keep_alive": KEEP})
        cur = expires_at()
    seen = cur
    if now - start > GRACE_S and now - last_used > IDLE_S:
        post("/api/generate", {"model": MODEL, "keep_alive": 0})   # unload
        sys.exit(0)
```

A worker job:

```python
# runner-lane: gpu
# runner-kind: vision:p4
# runner-role: worker
# runner-model: example-vision:latest
# runner-rule: <rule> step <n>
import json, sys, urllib.request
OLLAMA, MODEL, KEEP = "http://127.0.0.1:11434", "example-vision:latest", "2m"

def model_loaded():
    models = json.loads(urllib.request.urlopen(OLLAMA + "/api/ps", timeout=10).read()).get("models") or []
    return any(MODEL in (m.get("name"), m.get("model")) for m in models)

def ask(prompt, image_b64):
    body = {"model": MODEL, "prompt": prompt, "images": [image_b64], "stream": False, "keep_alive": KEEP}
    req = urllib.request.Request(OLLAMA + "/api/generate", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=600).read())["response"]

for batch in []:                       # replace with the job's own batches of images
    if not model_loaded(): sys.exit(75)   # no model: do nothing else, the submitter reloads and resubmits
    for image_b64 in batch:
        print(ask("Describe the image.", image_b64))
sys.exit(0)
```

### Choosing and shaping jobs for the runner

The runner works best for repeatable, batchable background work split into many small-to-medium jobs.

- **Keep each gpu-lane job small in both graphics memory and runtime whenever possible, about 1m to 30m each.** Split the work into small-memory, short workers, so the runner can pack the card tightly without large gaps that no queued job can fill. Use a large-memory gpu-lane job only when the model or the task cannot be split. The runner adds parallelism across jobs, not inside one job. Short jobs also keep unmeasured runs and 24-hour re-measurements brief, because nothing new starts while an unmeasured job runs. They let runner reloads swap in at natural idle gaps, and they keep retries after an out-of-memory error or exit 75 cheap.
- **Prefer gpu-lane work with high graphics-card compute use relative to its graphics memory.** Each running job should keep the card busy, rather than hold a large amount of graphics memory while it waits on the processor or on disk input and output.
- **Keep memory use consistent within a kind.** A reservation comes from the 95th percentile of the kind's clean peaks. Mixing light and heavy jobs under one kind tag over-reserves for the light ones and can trip the suspect flag. Put settings that change memory use into the kind tag, for example `vision:p4` versus `vision:p8`. Do not reuse a measured kind tag for unrelated one-off jobs.
- **Split shared-model work into one load job plus many parallel workers.** Use `# runner-role: load` to hold the model's memory once, and `# runner-role: worker` for the batch jobs, so each worker reserves only its own working memory (see [Load jobs and worker jobs](#load-jobs-and-worker-jobs)).
- **Make jobs safe to retry.** The runner requeues a job that crashes with an out-of-memory error once. A worker exits 75 when its model is not loaded, and a job held for the other local model server for 6h ends with exit 75 before it starts. A retried or resubmitted job should skip units it already finished, and it should write outputs without corrupting partial work.
- **Do not use the runner for interactive or low-latency tasks.** Jobs run hidden at Idle priority, queue behind earlier work, and wait while the computer's owner plays a game or while the other local model server is active.
- **Avoid multi-hour single gpu-lane jobs when the work can be chunked.** An unmeasured job that runs for 4 hours blocks every new gpu-lane start for those 4 hours. A long job also delays runner reloads and loses much of its progress if it is interrupted.

### Measurement FAQ

**What if a model load overlaps an unmeasured job's run, and the job records the model's memory as its own?**

The load can come from a load job or another application.

- A concurrent load can only overestimate the kind's memory need, never underestimate it. An overestimate cannot cause an out-of-memory error. At worst, the runner schedules fewer jobs in parallel for a while.
- Measurements expire after 24 hours (see [Measurement expiry](#measurement-expiry)), so a stale estimate refreshes on its own.
- In normal use, submitting the worker jobs after the model is loaded already avoids the overlap (step 2 of [Load jobs and worker jobs](#load-jobs-and-worker-jobs)). The worst case is temporary caution that corrects itself, so the runner adds no wait for the model to be ready and no model-server hooks.
- To reset a kind at once, clear its entry in `gpu_kind_stats.json` while the runner is stopped.

### Fixed in v5.6.1: the model size counted twice

Before v5.6.1, `gj_end` in `runner/job_runner.py` added the size of the Ollama model loaded on port 11434 at the job's start to the recorded increase of any job the runner flagged as using Ollama. The addition was meant to make a warm run count like a cold load.

A worker job starts with the model already loaded, so its increase is only its own working memory. The addition put the model's size on top of that, and at admission the worker kind reserved the model's memory again, although free graphics memory already excludes the loaded model.

Since v5.6.1, `gj_end` records only the job's own increase. Each record still keeps the model size loaded at the start, as `ollama_loaded_at_start_mb`, for information only.

Records written before v5.6.1 still hold the model size in `vram_mb`, but they also store the job's own increase in `vram_delta_mb`. Since v5.6.2, the reservation uses `vram_delta_mb` whenever a record has it, so old records such as the 7.87 GB sample of `vision:p4` no longer inflate a reservation.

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
