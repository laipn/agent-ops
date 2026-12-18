# agent-ops

Agent-operations rules, kept next to the code they govern.

- `AGENTS.md`: the rules for working on the computer and the shared box. Each rule is marked as policy or as enforced by code. It also holds the policy for logging section use in large docs.
- `runner/job_runner.py`: the hidden job runner (v6.0.4) that runs computer jobs. Its gpu lane finds each job kind's worker count by trying: it adds one worker while the card has room and removes workers on overload. The ceiling is 32.
- Ceiling lock (v6.0.4): an overload locks the kind's ceiling, so the kind stops probing. The signal picks the resource that has to ease before the runner raises the worker count.
  - After swapping, available system memory has to rise by 2 gigabytes (GB).
  - After a shared-memory spill, shared graphics memory has to fall to half the spill line.
  - After a graphics-card out-of-memory signal, or an Ollama spill, free graphics memory has to rise by 2 GB.
  - The ceiling also unlocks after 30m idle. The 1h limit unlocks it only when the runner has no reading for that resource.
- Saturation trim (v6.0.2): a kind whose graphics-card use stays at or above 95% for 60s lowers `num_workers` by 1 without killing a job, never below 1. A probe that returns to the trimmed count locks further saturation trims until the same 30m idle or 1h unlock.
- `runner/templates/bp_unpack.py`: unpacks and verifies a staged zip.
- `runner/templates/bp_push.py`: skeleton of a push job that pushes serially and fast-forward only.
- `runner/tests/`: tests for the gpu lane of runner v6.0.4 (`test_gpu_v600.py`): the start at one worker, probing one more worker, the overload signals, killing and requeueing the newest worker, locking and unlocking the ceiling, passive trimming on graphics-card saturation, the one-worker floor, one kind at a time, and the Goose hold. They use fake graphics-card readings and need only the standard library: `python runner/tests/test_gpu_v600.py`, or `python -m pytest runner/tests`.

## Local config

The runner folder is `%RUNNER_HOME%`. Machine-specific values live in `%RUNNER_HOME%\runner_local.json`, which is never committed. Its keys are:

- `notify_url`: the completion webhook.
- `job_cwd`, `build_path`, `vod_work`: Windows paths the runner uses.
- `lane_prefixes`: what each job-name prefix means.

The runner reads this file at startup. Without it, the runner sends no webhook call and uses generic paths based on the runner folder and the user profile. The webhook signing secret stays in its own file beside the runner and is never part of this repo.

## Dependencies

- [laipn/editing-docs](https://github.com/laipn/editing-docs), branch `main`: its doc checks run on `README.md` and `AGENTS.md`, fetched at the latest commit (HEAD).
