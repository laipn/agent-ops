# agent-ops

Agent-operations rules, kept next to the code they govern.

- `AGENTS.md`: the rules for working on the computer and the shared box. Each rule is marked as policy or as enforced by code. It also holds the policy for logging section use in large docs.
- `.cursor/`: Cursor always-on rules and command hooks for reply prefixes, question tracking, keep working, coordinator next step, and new-task handoff. Cursor has no timer hook, so a background loop runs the five-minute question tick while the machine stays up.
- Loading this repository runs `.cursor/hooks/install_agent_ops_hooks.py`, which installs that full hook set from [laipn/agent-trigger](https://github.com/laipn/agent-trigger) into the Cursor hook folder the running project actually uses. The installer refuses a partial copy. Tests: `python3 tools/test_install_agent_ops_hooks.py`.
- `runner/job_runner.py`: the hidden job runner (v6.1.7) that runs computer jobs. Its gpu lane finds each job kind's worker count by trying: it adds one worker while the card has room and removes workers on overload. The ceiling is 64. The cpu lane runs as many jobs at once as the machine has CPUs (`os.cpu_count()`). The resolve lane runs one job at a time. The runner will not start a job while RAM is at or over 95%. Gpu-lane jobs ignore the 95% CPU cap when starting, probing, and staying running. Other jobs still wait on the 95% CPU cap. If RAM stays at or over 95% for 16s, the runner kills the newest running job. A `pause_gaming` hold may start at that cap, and the host cap does not kill that hold.
- `runner/ollama_runner.py`: the Ollama runner for jobs that use port 11434. It loads the model, leaves the live slot count alone while asks are in flight, applies a new `num_workers` only after those asks finish, then restarts the server once with the matching slot count, and refuses to keep running a model that is not fully on the GPU. There is no separate load job.
- Ceiling lock (v6.0.1, shared-memory unlock in v6.0.5): an overload locks the kind's ceiling, so the kind stops probing. A shared-memory lock unlocks when the running vision jobs and the processes they started stay at or under 512 MB of shared graphics memory for 16s; if no vision job is running, that sum is zero. Whole-card free graphics memory does not unlock a shared-memory lock. An Ollama-model spill lock still unlocks when free graphics memory rises by 2 gigabytes (GB). Every lock also unlocks when the kind stays idle for 30m, or when 15m passes after the lock.
- Saturation trim (v6.0.2): a kind whose graphics-card use stays at or above 99% for 60s lowers `num_workers` by 1 without killing a job, never below 1. A probe that returns to the trimmed count locks further saturation trims until the same 30m idle or 15m unlock.
- `runner/templates/bp_unpack.py`: unpacks and verifies a staged zip.
- `runner/templates/bp_push.py`: skeleton of a push job that pushes serially and fast-forward only.
- `runner/tests/`: tests for the gpu lane of runner v6.1.7 (`test_gpu_v600.py`): the start at one worker, probing one more worker, the overload signals, killing and requeueing the newest worker, locking and unlocking the ceiling, the shared-memory unlock, passive trimming on graphics-card saturation, the one-worker floor, one kind at a time, the Goose hold, the cpu-lane limit matching the machine's CPU count, the 95% RAM host cap, gpu-lane jobs ignoring the 95% CPU cap, the `pause_gaming` hold exception at that cap, and the Ollama runner leaving live slots alone while asks are in flight, then applying the new `num_workers` and restarting once. They use fake graphics-card readings and a fake Ollama, and need only the standard library: `python runner/tests/test_gpu_v600.py`, or `python -m pytest runner/tests`.

## Local config

The runner folder is `%RUNNER_HOME%`. Machine-specific values live in `%RUNNER_HOME%\runner_local.json`, which is never committed. Its keys are:

- `notify_url`: the completion webhook.
- `job_cwd`, `build_path`, `vod_work`: Windows paths the runner uses.
- `lane_prefixes`: what each job-name prefix means.

The runner reads this file at startup. Without it, the runner sends no webhook call and uses generic paths based on the runner folder and the user profile. The webhook signing secret stays in its own file beside the runner and is never part of this repo.

## Dependencies

- [laipn/editing-docs](https://github.com/laipn/editing-docs), branch `main`: its doc checks run on `README.md` and `AGENTS.md`, fetched at the latest commit (HEAD).
