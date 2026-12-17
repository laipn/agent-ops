# agent-ops

Agent-operations rules, kept next to the code they govern.

- `AGENTS.md`: the rules for working on the computer and the shared box. Each rule is marked as policy or as enforced by code. It also holds the policy for logging section use in large docs.
- `runner/job_runner.py`: the hidden job runner (v5.6.5) that runs computer jobs.
- `runner/templates/bp_unpack.py`: unpacks and verifies a staged zip.
- `runner/templates/bp_push.py`: skeleton of a push job that pushes serially and fast-forward only.
- `runner/tests/`: dry-run tests for the gpu-lane admission of runner v5.6.0 (no count cap, the 95% busy gate, blame on the job admitted last, and suspect kinds), and of measuring unmeasured kinds beside running jobs in v5.6.3, and of the measurement expiry in v5.6.4 (`test_gpu_v563.py`), and the spill warnings in v5.6.5 (`test_gpu_v565.py`). They use fake graphics memory and need only the standard library: `python runner/tests/test_gpu_cap.py`.

## Local config

The runner folder is `%RUNNER_HOME%`. Machine-specific values live in `%RUNNER_HOME%\runner_local.json`, which is never committed. Its keys are:

- `notify_url`: the completion webhook.
- `job_cwd`, `build_path`, `vod_work`: Windows paths the runner uses.
- `lane_prefixes`: what each job-name prefix means.

The runner reads this file at startup. Without it, the runner sends no webhook call and uses generic paths based on the runner folder and the user profile. The webhook signing secret stays in its own file beside the runner and is never part of this repo.

## Dependencies

- [laipn/editing-docs](https://github.com/laipn/editing-docs), branch `main`: its doc checks run on `README.md` and `AGENTS.md`, fetched at the latest commit (HEAD).
