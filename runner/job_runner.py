# Hidden lane-based job runner v6.1.7.
# v6.1.7: LOCK TIME LIMIT 15 MINUTES. RUNNER_UNLOCK_AFTER_S defaults to 900 s. The 30-minute idle unlock and the
#    2 GB free-VRAM jump stay. A one-off spike then cannot pin a long batch for a full hour.
# v6.1.6: GPU JOBS IGNORE THE CPU CAP. Gpu-lane jobs start, probe, and stay running while system CPU is at or over
#    95%. They still wait and can still be stopped when system RAM is at or over 95%. Cpu-lane, resolve-lane, and
#    exclusive jobs still use the 95% CPU cap. A pause_gaming hold still starts and stays at either cap.
#    A ceiling locked with locked_reason cpu unlocks at once, so a kind cut by the old CPU signal may probe up again.
# v6.1.5: PAUSE GAMING HOLD AT THE HOST CAP. A job whose name contains pause_gaming may start while CPU or RAM is
#    at or over 95%, and the host cap does not kill that hold. Other jobs still wait and can still be stopped at 95%.
#    SWAP_LOAD and CPU_LOAD stay 95.0.
# v6.1.4: HOST LOAD CAP 95%. SWAP_LOAD and CPU_LOAD are 95.0. The runner will not start a job while CPU or RAM is
#    at or over 95%. If either stays at or over 95% for 16 s it kills the newest running job. The previous RAM lock
#    was 99%.
# v6.1.3: DEFER SLOT CHANGES WHILE ASKS ARE IN FLIGHT. While Ollama asks of a kind are running, the live 11434 slot
#    count stays as it is. A new num_workers is stored as pending_workers and applied only after those asks finish.
#    Then 11434 is restarted once with the matching slot count. In-flight asks are not killed just because the
#    worker count changed. A spill still reloads the model fully onto the GPU.
# v6.1.2: LOAD OOM IS A SPILL. If 11434 cannot load the model at the current slot count because the GPU is out of memory,
#    the Ollama runner treats that as a spill and binary-searches down until the model is fully on the GPU, or stops admitting.
# v6.1.1: LIVE SLOT COUNT. live_slots reads llama-server -np, then the runner's own ollama-serve.log. It does not read the
#    stale default Ollama server.log, which still named an old parallel count and made every 11434 restart look like a mismatch.
# v6.1.0: OLLAMA JOB RUNNER. Gpu jobs that use the runner's Ollama (port 11434) no longer need a separate load job.
#    The runner starts that server itself, loads the named model, and keeps OLLAMA_NUM_PARALLEL equal to the kind's
#    num_workers. When num_workers changes, it restarts 11434 with the matching slot count and reloads the model
#    before more requests run. The existing probe still forks one more worker at a time until the model spills.
#    A model that is already spilled is not a safe baseline: the runner reloads it fully onto the GPU, lowering
#    slots and workers until it fits, or it stops admitting jobs of that kind. Goose on 11435 is never touched.
#    "# runner-role: load" is ignored. Worker jobs keep "# runner-role: worker" only as a kind-key tag.
# v6.0.8: RAM overload lock triggers at 99% instead of 96%. The 16 s hold stays.
# v6.0.7: GPU worker ceiling 64. RUNNER_GPU_MAX_WORKERS defaults to 64. GPU use ceiling stays 99%.
# v6.0.6: GPU USE CEILING 99%. Probe +1 while average GPU use is below RUNNER_GPU_UTIL_FULL (99%).
#    Passive saturation trim waits until average GPU use is >= RUNNER_GPU_SAT_UTIL (99%).
# v6.0.5: SHARED-MEMORY LOCK UNLOCK. A ceiling locked by shared GPU memory (the gpu jobs' process trees held more than
#    RUNNER_SHARED_SPILL_MB (512) MB of shared GPU memory for RUNNER_SHARED_SPILL_S (16) s) unlocks when the running vision jobs
#    and the processes they started stay at or under that same 512 MB for 16 s. If no vision job is running, the sum is zero.
#    Whole-card free VRAM does not unlock a shared-memory lock. The 30-minute idle unlock and the one-hour unlock stay.
#    An Ollama-model spill lock still unlocks on a 2 GB free-VRAM jump, 30 minutes idle, or 15 minutes after the lock.
# v6.0.4: CPU LANE MATCHES THE MACHINE. The cpu lane runs as many jobs at once as the machine has CPUs, read with
#    os.cpu_count() at startup (1 when that count cannot be read). The resolve lane stays at 1. The old cpu limit was 2.
# v6.0.3: GPU worker ceiling 32. RUNNER_GPU_MAX_WORKERS defaults to 32. The probe still adds one worker at a time and
#    stops at overload or saturation, so 32 is the most it may reach, not a target.
# v6.0.0: ADAPTIVE GPU WORKERS. The gpu lane no longer estimates graphics memory. Each gpu job kind keeps its own worker count,
#    num_workers, and the runner finds it by trying: it adds one worker while there is room and takes workers away as soon as the
#    computer shows overload (additive increase; the decrease goes straight to the worker count that is still running).
# v6.0.2: PASSIVE GPU-SATURATION STEP-DOWN. VRAM caps how many workers fit; GPU use decides how many are useful. When a kind runs
#    num_workers > 1 jobs, none of them in a probe window, nothing of the kind started or was killed in the last RUNNER_GPU_SAT_WINDOW_S
#    (60 s), and the average GPU use over that window (at least half of its 2 s samples) is >= RUNNER_GPU_SAT_UTIL (99%), the runner
#    lowers num_workers by 1 without killing anything: the next worker that ends is simply not replaced. It records trimmed_from and
#    trimmed_at, and starts a fresh window. It never trims below 1.
#    ANTI-OSCILLATION: when GPU use later drops below RUNNER_GPU_UTIL_FULL (99%) and a probe raises num_workers back to trimmed_from,
#    the kind gets trim_locked with trim_locked_at, so it does not trim that count again. The trim lock clears after
#    RUNNER_UNLOCK_IDLE_S (1800 s) with no running or queued jobs of the kind, RUNNER_UNLOCK_AFTER_S (900 s) after trim_locked_at, or
#    when num_workers changes for another reason (an overload, or a probe above trimmed_from).
#    VRAM LOCK AND TRIMS: a VRAM lock also stores locked_workers, the num_workers at lock time. After a passive trim below it, the kind
#    may probe back up to locked_workers, never past it. An overload clears trimmed_from and the trim lock.
# v6.0.1: LOCK THE CEILING replaces the v6.0.0 exponential probe backoff.
#    STATE: gpu_workers.json beside the runner. Per kind: num_workers (starts at 1, floor 1, ceiling RUNNER_GPU_MAX when set, else
#    RUNNER_GPU_MAX_WORKERS, default 64), last_probe_at, probing and probe_until, and when the ceiling is locked: locked, locked_at
#    and locked_free_vram_mb (live free VRAM in MB when it was locked).
#    "requeues" counts how often the runner requeued each job. A restart closes any open probe window.
#    KIND: the key from "# runner-kind:", "# runner-role:" and the model, as since v5.6.2 (notes below). A gpu job without a kind tag
#    that matches no known kind is "unknown". Unknown jobs run one at a time, as they did in v5.6.x, and never probe.
#    ONE ACTIVE KIND: while gpu jobs run, the active kind is the oldest running gpu job's kind. With none running, the kind admitted
#    last stays active while a queued job of it is ready to start (not waiting on a queued or running "# runner-after:" job); otherwise
#    the oldest queued gpu job that is ready picks the kind. Queued gpu jobs of other kinds wait, so one kind's overload never lowers
#    another kind's count.
#    ADMIT: a queued job of the active kind starts while fewer than num_workers jobs of that kind run.
#    PROBE (+1): when num_workers jobs run and more of the kind wait, the runner raises num_workers by 1 and starts one more job if all
#    of these hold: the kind's ceiling is not locked; num_workers is below the ceiling; no probe window is open;
#    RUNNER_PROBE_COOLDOWN_S (30 s) has passed since the kind's last probe; nothing started or was killed for that kind in the last
#    RUNNER_GPU_UTIL_WINDOW_S (20 s); the average GPU use over that window, from at least 4 samples, is below RUNNER_GPU_UTIL_FULL
#    (99%); and no overload signal shows. The probe opens a RUNNER_PROBE_WINDOW_S (60 s) window. A window that closes with no
#    overload keeps the higher count.
#    OVERLOAD SIGNALS: (a) VRAM spill: the gpu jobs' process trees hold more than RUNNER_SHARED_SPILL_MB (512) MB of shared GPU memory
#    (the Windows counter GPU Process Memory\Shared Usage, read through PDH without a window) for RUNNER_SHARED_SPILL_S (16) s, or a
#    model on the runner's Ollama (port 11434, GET /api/ps) shows size_vram below size; (b) RAM swap: system RAM at 99% or more
#    for 16 s; (c) CUDA OOM: out-of-memory text in a running gpu job's output, or a gpu job that exits non-zero with out-of-memory
#    text or STATUS_NO_MEMORY. A spill on port 11435 (Goose) is not a signal. An Ollama spill, including one already present when
#    the batch started, makes the Ollama runner restart 11434 with fewer slots until the model is fully on the GPU, or stop admitting.
#    KILL NEWEST: on a signal while 2 or more jobs of the active kind run, the runner kills the newest one's process tree, requeues it
#    at the front of the inbox, and sets num_workers to the count still running. For RUNNER_OVERLOAD_SETTLE_S (20 s) after a kill it
#    ignores new signals so memory can settle; a signal that persists after that kills the next newest job. A job that crashed with an
#    OOM counts as the removed worker: num_workers drops to the count still running, nothing else is killed, and the job is requeued.
#    A job is requeued at most RUNNER_GPU_REQUEUE_MAX (3) times; after that it ends as failed. A requeued run sends no webhook.
#    LOCK: every overload signal locks the kind's ceiling at the num_workers it leaves, whether or not a probe window was open, and
#    closes the probe window. A locked kind never probes num_workers + 1; it keeps running up to num_workers jobs. The lock records
#    locked_reason (the overload signal). A shared-memory lock (locked_reason shared_spill) unlocks when the running vision jobs and
#    the processes they started stay at or under RUNNER_SHARED_SPILL_MB (512) MB of shared GPU memory for RUNNER_SHARED_SPILL_S (16) s.
#    If no vision job is running, that sum is zero. Whole-card free VRAM does not unlock a shared-memory lock. Any other lock,
#    including an Ollama-model spill, still unlocks when live free VRAM (nvidia-smi) is at least
#    RUNNER_UNLOCK_FREE_VRAM_JUMP_MB (2048) MB above locked_free_vram_mb. Every lock also unlocks when the kind has had no running
#    or queued jobs for RUNNER_UNLOCK_IDLE_S (1800 s), or RUNNER_UNLOCK_AFTER_S (900 s) after locked_at, even while a batch keeps
#    running. Unlocking clears the lock fields. When free VRAM is unreadable at lock time, a lock that uses the free-VRAM jump
#    records no free VRAM and only the idle rule or the time limit unlocks it. The runner checks unlocks every
#    RUNNER_UNLOCK_CHECK_S (10 s), also while no gpu job runs. num_workers itself never halves.
#    FLOOR: with one job of the kind running the runner never kills. It writes "GPU OVERLOAD AT FLOOR" to runner.log and the job log
#    and notifies ("overload_floor") at most once per RUNNER_FLOOR_WARN_S (600 s) per kind, for example when the Ollama model itself
#    spilled or one worker swaps, and lets the job finish. A hard OOM exit still ends and is requeued as above.
#    REMOVED: VRAM reservations, p95 estimates, clean and disturbed measurements, unmeasured runs alone, the 24 h measurement expiry,
#    blame bumps and their fade, KIND SUSPECT, the GPU/CPU busy gate, the 10 min starvation bound, and gpu_kind_stats.json (left on
#    disk, no longer read).
#    KEPT: lanes, hidden execution, cancel files, chains, locks, the Goose hold and preempt, notify, rule tags, local config, self-reload.
# v5.6.2 notes kept: ROLE TAG "# runner-role: worker" keys a job as "<kind>:worker"; "load" is ignored (the Ollama runner loads the
#    model). Any other value is ignored and logged.
#    MODEL IN THE KEY: "<kind tag>[:worker]@<model12>". model12 is the first 12 hex of the Ollama model digest (GET /api/tags, read only)
#    for the model named by "# runner-model:" or by exactly one "model": "..." literal, or the first 12 hex of the sha256 of the file
#    named by "# runner-model-file: <path>". When Ollama is unreachable or the model is not listed, it is the model name, and runner.log
#    says so. The Ollama runner loads the model before a worker job starts, so a worker no longer needs a prior load job.
# --- v5.5.3 notes below ---
# v5.5.3: LOCAL CONFIG. Machine-specific values live in runner_local.json next to this file (never committed):
#    notify_url (completion webhook), job_cwd, build_path, vod_work, and lane_prefixes (job-name prefix meanings, documentation only).
#    Read once at startup. Without the file (or without notify_url) the runner sends no webhook call; paths fall back to the runner folder,
#    the user profile and generic defaults. Environment variables still override. No user name or webhook URL is hardcoded.
# v5.5.2 (per Lai 2026-12-15 06:58 PT): "# runner-maintenance: yes" (doc pushes, repo unpacks and syncs, runner self-updates) is
#    an accepted tag and is not a hand fix.
# v5.5.0 (per Lai 2026-12-15 05:08): RULE TAGS (hand-fix detection). Every job declares, in its first 30 lines, one of:
#    "# runner-rule: <BUILD rule heading or anchor> step <n>" (the job runs that BUILD rule and step as written),
#    "# runner-readonly: yes" (the job changes no timeline, project or build record; exempt), or "# runner-handfix: <one-line reason>"
#    (a deliberate hand fix). A job with none of these, a runner-rule with an empty rule or no step number, or a runner-rule naming a
#    rule that is not a heading or anchor of the live BUILD copy (the installed BUILD copy, override
#    RUNNER_BUILD_PATH), is a hand fix by definition. The runner never refuses or holds such a job: it starts it as before, and just
#    after it starts appends one JSON line to <project run folder>\handfixes.jsonl when the project folder can be read off the job,
#    else to jobs\handfixes.jsonl. Fields: id, time, job, lane, sha256 (of the job file), reason (untagged | unknown rule |
#    bad rule tag | declared hand fix), detail, project. The project folder comes from "# runner-project: <folder under VOD-work>"
#    or from exactly one VOD-work folder named in the job. verify_build.py fails "ready" while a record has no root-cause note in
#    root-causes.jsonl. Tagging is read only after jobs\runner.log shows v5.5.0 started.
# --- v5.3.1 notes below ---
# v5.3.1 (per the streamer 2026-12-15 03:51): GOOSE PREEMPT. When a gpu-lane job, or a heavy resolve-lane job, needs more VRAM
#    ("# runner-vram-gb", default 4) than is free, and Goose's Ollama (GET /api/ps on 11435) lists a model, Goose has been quiet for at
#    least GOOSE_IDLE_MIN minutes (the same expires_at minus keep-alive reading Defer to Goose uses; never below 5), no "# runner-goose:
#    owner" job is running and the job is not itself a Goose owner, the runner unloads that model with POST /api/generate
#    {"model": <name>, "keep_alive": 0} on the same Ollama, waits up to 30 s for /api/ps to stop listing it, re-reads free VRAM and logs
#    "GOOSE PREEMPT: unloaded <model>, idle <N>m, free <before>-><after> GB" in runner.log and the job's log. It never stops or kills the
#    Goose app or its Ollama, never changes Goose settings, and never touches the job Ollama on 11434. If the unload fails it logs that and
#    still starts the job (v6.0.0). A failed attempt is not retried for the same job for 60 s.
# --- v5.3.0 notes below ---
# v5.3.0 (per the streamer 2026-12-15 03:47): COMPLETION NOTIFY. When a job's run ends (done, failed, timeout or cancelled) and it ran for
#    NOTIFY_MIN_S seconds or more (default 120, env RUNNER_NOTIFY_MIN_S), or its first 30 lines carry "# runner-notify: always", the runner
#    POSTs JSON {job, lane, exit, status, duration_s, log, finished_at} to NOTIFY_URL (env RUNNER_NOTIFY_URL). "# runner-notify: never"
#    suppresses it. The body is signed Stripe-style: X-Runner-Signature: t=<unix s>,v1=<hex HMAC-SHA256(secret, "<t>.<raw body>")>, with
#    the secret read at send time from runner_webhook_secret next to this file (never logged). Sent on a daemon thread, 10 s timeout,
#    2 retries; the outcome is one line in runner.log and never affects job handling or the runner loop. Standard library only.
# --- v5.2.1 notes below ---
# v5.2.1 (per the streamer 2026-12-14 13:54): the Goose hold ends once Goose has been quiet for a while, not only when its model unloads after the
#    30 minute keep-alive. A loaded model holds gpu and resolve jobs only while its last activity was less than GOOSE_IDLE_MIN minutes ago
#    (default 5; 0 = never hold for a loaded model). Last activity = the model's expires_at from /api/ps minus the 30 minute keep-alive
#    Goose uses (GOOSE_KEEPALIVE_MIN, default 30), the same reading as gpu_free_gate_1321. When expires_at is missing or unreadable, a
#    loaded model counts as active (hold). A running "# runner-goose: owner" job still holds as before.
# --- v5.2 notes below ---
# v5.2 adds DEFER TO GOOSE (per the streamer 2026-12-14, BUILD #quirk-defer-goose). Goose and BUILD's GPU work share one card. Before it starts a
#    gpu-lane job, or a resolve-lane job unless that job says "# runner-heavy: no", the runner asks Goose's Ollama (GET
#    http://127.0.0.1:11435/api/ps, override with RUNNER_GOOSE_PS_URL) what is loaded. While a model is loaded, or while a running job that
#    carries "# runner-goose: owner" (a job that drives Goose itself) is in progress, the job stays in the inbox, takes no place in its lane
#    and holds back no job in another lane. The check is repeated every 20 s (RUNNER_GOOSE_POLL), a hold is logged in jobs\runner.log and
#    in the job's log, and the job starts by itself once the model is gone. A job held for 6 h (RUNNER_GOOSE_MAX_HOLD) is not started: its log
#    says why, it ends with EXIT CODE 75 and moves to jobs\done, so a "# runner-after:" chain stops behind it. A job with
#    "# runner-goose: owner" is exempt from the hold. The runner only ever sends GET /api/ps to Goose's Ollama: it never unloads, stops or
#    kills Goose's model, its Ollama or the Goose app. If the Ollama on 11435 does not answer, nothing is held (the check fails open).
#    Cancel files and timeouts work on held jobs as before.
# --- v5.1 notes below ---
# v5.1 adds NAMED LOCKS: "# runner-lock: <name>" (for example repo-clone) in a job's first 30 lines. A job that names a lock starts only
#    when no running job holds that lock, in whatever lane. While the lock is held the job stays in the inbox and takes no place in its
#    lane, and it holds back no other job except an untagged job queued after it. The runner holds the lock for the job from the moment it
#    starts until its run ends, however it ends (done, failed, timeout or cancelled), so a lock is never left behind by a job that stopped.
#    A lock file jobs\locks\runner-<name>.lock shows who holds it (pid of the job's runner, job name); a file left by a runner that is gone
#    is stale and is removed when the lock is next checked.
# --- v5 notes below ---
# v5 adds CHAINS: "# runner-after: <job file name>" in a job's first 30 lines. The job waits in the inbox while that job is queued or
#    running, then starts (in its own lane, as usual) only if that job's latest run ended with EXIT CODE 0. If it ended any other way,
#    was cancelled, or never ran, the waiting job is moved to jobs\held with the reason in its log and in runner.log, so a broken chain
#    stops instead of running on stale results. Submit the chain together, the earlier job first. A waiting job holds back no other job,
#    not even when it is untagged. (per the streamer 2026-12-14, BUILD "Job lanes on the editor's PC")
# --- v4 notes below ---
# Hidden lane-based job runner v4. Scans jobs\inbox for *.py / *.ps1 and runs jobs in PARALLEL LANES (shared queue of jobs).
# .py jobs run under the venv's python.exe with CREATE_NO_WINDOW and the jobs\site sitecustomize guard; .ps1 jobs in hidden powershell.
# v4 adds LANES, picked by a header line in the job's first 30 lines:   # runner-lane: resolve | gpu | cpu
#    resolve : anything driving the Resolve scripting API; one at a time.
#    gpu     : CUDA work (whisper, pyannote, demucs, ollama, vision). Since v6.0.0 how many run at once is the active kind's adaptive
#              num_workers (see v6.0.0). "# runner-vram-gb: N" (default 4) is used only for the Goose preempt check.
#    cpu     : ffmpeg analysis, downloads, file ops; as many at a time as the machine has CPUs (os.cpu_count()).
#    (none)  : "exclusive": starts only when it is first in the queue and every lane is idle, and blocks all other jobs while it runs,
#              so untagged jobs behave exactly as under v3.
#  Different lanes run at the same time. Inside a lane jobs start in file-time order. An exclusive job is a barrier: jobs queued after it
#  wait for it, jobs queued before it start first. Per-job "# runner-timeout: <s>" (default 7200, 0 = none) and cancel files still work.
#  Log format is unchanged (jobs\logs\<job>.log ends with "EXIT CODE n"); runner.log start/done lines end with "lane=<lane>".
# v3 features kept:
#  * cancel: create jobs\cancel\<job name> (with or without extension). A running job gets its whole process tree killed
#    (taskkill /T /F, hidden); a job still waiting in inbox is skipped. The cancel file is consumed.
#  * self-reload: drop %RUNNER_HOME%\job_runner_next.py. The runner stops starting new jobs, waits until gpu and resolve
#    lanes are idle so in-flight asks can finish writing, compiles it, installs it as job_runner.py (old copy kept as
#    job_runner_prev.py), starts it hidden with --handoff and exits once the new one holds the lock. A cpu-lane feeder
#    may keep running. Jobs still in inbox are picked up by the new runner.
import os,sys,time,shutil,subprocess,traceback,re,py_compile,threading,json,urllib.request,datetime,hmac,hashlib
IS_NT=(os.name=="nt")
if IS_NT: import ctypes
RS=os.environ.get("RUNNER_HOME") or os.path.dirname(os.path.abspath(__file__)); ROOT=os.path.join(RS,"jobs")
HELD=os.path.join(ROOT,"held"); INBOX=os.path.join(ROOT,"inbox"); RUNNING=os.path.join(ROOT,"running"); DONE=os.path.join(ROOT,"done"); LOGS=os.path.join(ROOT,"logs"); SITE=os.path.join(ROOT,"site"); CANCEL=os.path.join(ROOT,"cancel")
for d in (ROOT,INBOX,RUNNING,DONE,LOGS,SITE,CANCEL,HELD): os.makedirs(d,exist_ok=True)
RL=os.path.join(ROOT,"runner.log"); LOCK=os.path.join(ROOT,"runner.lock"); SELF=os.path.join(RS,"job_runner.py"); NEXT=os.path.join(RS,"job_runner_next.py"); PREV=os.path.join(RS,"job_runner_prev.py")
CNW=0x08000000 if IS_NT else 0; NPG=0x00000200 if IS_NT else 0
PY=os.path.join(RS,".venv","Scripts","python.exe") if IS_NT else sys.executable
PSH=r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
LOCAL_CONFIG=os.path.join(RS,"runner_local.json")
def _load_local():
    try:
        with open(LOCAL_CONFIG,encoding="utf-8-sig") as f: d=json.load(f)
        return d if isinstance(d,dict) else {}
    except Exception: return {}
LOCAL=_load_local()
def _cfg(key,env,default):
    v=os.environ.get(env)
    if v: return v
    v=LOCAL.get(key)
    return v if isinstance(v,str) and v.strip() else default
HOME_DIR=os.path.expanduser("~")
JOBCWD=_cfg("job_cwd","RUNNER_JOB_CWD",HOME_DIR if IS_NT else RS)
DEFAULT_TIMEOUT=7200
VER="v6.1.7"
NOTIFY_URL=_cfg("notify_url","RUNNER_NOTIFY_URL","")   # empty: no webhook call
NOTIFY_MIN_S=float(os.environ.get("RUNNER_NOTIFY_MIN_S") or 120)
NOTIFY_SECRET=os.path.join(RS,"runner_webhook_secret")
LOCKS=os.path.join(ROOT,"locks"); os.makedirs(LOCKS,exist_ok=True)
HELDLOCK={}   # lock name -> job name holding it (this runner)
LOCKJOB={}    # job name -> lock name
def _gpu_cap():
    """Optional gpu-lane count cap from RUNNER_GPU_MAX. None (no cap) when unset, empty, 0, negative or not a number."""
    v=(os.environ.get("RUNNER_GPU_MAX") or "").strip()
    try: n=int(v)
    except Exception: return None
    return n if n>0 else None
def _cpu_cap():
    """cpu-lane job count: as many as the machine has CPUs. 1 when os.cpu_count() cannot read a positive count."""
    n=os.cpu_count()
    return n if n and n>0 else 1
LANE_LIMITS={"resolve":1,"gpu":_gpu_cap(),"cpu":_cpu_cap()}
# v5.5.0 rule tags
BUILD_PATH=_cfg("build_path","RUNNER_BUILD_PATH",os.path.join(HOME_DIR,".selects","skills","stream-build","BUILD.md"))
VOD_WORK=_cfg("vod_work","RUNNER_VOD_WORK",os.path.join(HOME_DIR,"VOD-work"))
# DRAFT (not deployed), BUILD "Executing a rule": shared kept-script cache beside the installed BUILD copy
RULE_SCRIPTS=os.environ.get("RUNNER_RULE_SCRIPTS") or os.path.join(os.path.dirname(BUILD_PATH),"rule-scripts")
RULE_SCRIPT_ENFORCE=os.environ.get("RUNNER_RULE_SCRIPT_ENFORCE")=="1"  # off while the section is work in progress: shadow log only
HF_GLOBAL=os.path.join(ROOT,"handfixes.jsonl")
HFLOCK=threading.Lock()
DEFAULT_VRAM_GB=4.0
HANDOFF="--handoff" in sys.argv
RLOCK=threading.Lock(); STATE=threading.Lock()
RUN={}   # job name -> lane, for jobs currently running
RPID={}  # job name -> pid of the job process
GOOSE_OWN=set()   # names of running jobs that carry "# runner-goose: owner"
GOOSE_PS=os.environ.get("RUNNER_GOOSE_PS_URL") or "http://127.0.0.1:11435/api/ps"
GOOSE_POLL=float(os.environ.get("RUNNER_GOOSE_POLL") or 20)
GOOSE_MAX_HOLD=float(os.environ.get("RUNNER_GOOSE_MAX_HOLD") or 6*3600)
GOOSE_IDLE_MIN=float(os.environ.get("GOOSE_IDLE_MIN") or 5) if os.environ.get("GOOSE_IDLE_MIN") not in (None,"") else 5.0
GOOSE_KEEPALIVE_MIN=float(os.environ.get("GOOSE_KEEPALIVE_MIN") or 30)
GOOSE_CACHE={"t":0.0,"models":[],"err":None,"errlogged":None,"idle":None}
HOLD0={}   # job name -> time it was first held for Goose
def rlog(m):
    with RLOCK:
        with open(RL,"a",encoding="utf-8") as f: f.write(time.strftime("%Y-%m-%d %H:%M:%S ")+m+"\n")
def alive(pid):
    if IS_NT:
        h=ctypes.windll.kernel32.OpenProcess(0x1000,False,pid)
        if not h: return False
        code=ctypes.c_ulong(); ctypes.windll.kernel32.GetExitCodeProcess(h,ctypes.byref(code)); ctypes.windll.kernel32.CloseHandle(h)
        return code.value==259
    try: os.kill(pid,0); return True
    except Exception: return False
def lockpid():
    try: return open(LOCK).read().strip()
    except Exception: return ""
oldpid=None
if os.path.exists(LOCK):
    try: oldpid=int(lockpid())
    except Exception: pass
    if oldpid and oldpid!=os.getpid() and alive(oldpid) and not HANDOFF: rlog("another runner alive pid %d; exiting"%oldpid); sys.exit(0)
open(LOCK,"w").write(str(os.getpid())); rlog("runner %s started pid %d exe %s handoff=%s (old pid %s) lanes=%s"%(VER,os.getpid(),sys.executable,HANDOFF,oldpid,LANE_LIMITS))
rlog("local config %s: %s; lane prefixes %d"%(LOCAL_CONFIG,"loaded" if LOCAL else "missing (no webhook unless RUNNER_NOTIFY_URL is set)",len(LOCAL.get("lane_prefixes") or {}) if isinstance(LOCAL.get("lane_prefixes"),dict) else 0))
if NOTIFY_URL: rlog("notify on: jobs running >= %g s or tagged '# runner-notify: always' POST to the bot webhook (signed; secret file %s)"%(NOTIFY_MIN_S,"present" if os.path.exists(NOTIFY_SECRET) else "MISSING"))
else: rlog("notify off: no notify_url in local config")
if HANDOFF and oldpid and oldpid!=os.getpid():
    for _ in range(40):
        if not alive(oldpid): break
        time.sleep(3)
    rlog("handoff complete; old runner pid %s alive=%s; %s now live"%(oldpid,alive(oldpid),VER))
env=dict(os.environ); env["PYTHONPATH"]=SITE+(os.pathsep+env["PYTHONPATH"] if env.get("PYTHONPATH") else ""); env["GIT_PAGER"]="cat"; env["PYTHONUNBUFFERED"]="1"; env["PYTHONUTF8"]="1"; env["GIT_TERMINAL_PROMPT"]="0"; env["GCM_INTERACTIVE"]="never"
def header(path):
    """Return (timeout, lane, vram_gb, bad_lane, after, lock, goose, heavy) from the first 30 lines."""
    to=DEFAULT_TIMEOUT; lane="exclusive"; vram=DEFAULT_VRAM_GB; bad=None; after=None; lock=None; goose=None; heavy=None
    try:
        with open(path,encoding="utf-8",errors="replace") as f:
            for i,l in enumerate(f):
                if i>=30: break
                m=re.match(r"\s*#\s*runner-timeout\s*:\s*(\d+)",l)
                if m: to=int(m.group(1))
                m=re.match(r"\s*#\s*runner-lane\s*:\s*([A-Za-z]+)",l)
                if m:
                    v=m.group(1).lower()
                    if v in LANE_LIMITS or v=="exclusive": lane=v
                    else: bad=v
                m=re.match(r"\s*#\s*runner-after\s*:\s*(\S+)",l)
                if m: after=m.group(1).strip()
                m=re.match(r"\s*#\s*runner-lock\s*:\s*([A-Za-z0-9_.-]+)",l)
                if m: lock=m.group(1).strip()
                m=re.match(r"\s*#\s*runner-goose\s*:\s*([A-Za-z]+)",l)
                if m: goose=m.group(1).lower()
                m=re.match(r"\s*#\s*runner-heavy\s*:\s*([A-Za-z]+)",l)
                if m: heavy=m.group(1).lower()
                m=re.match(r"\s*#\s*runner-vram-gb\s*:\s*([0-9.]+)",l)
                if m:
                    try: vram=float(m.group(1))
                    except Exception: pass
    except Exception: pass
    return to,lane,vram,bad,after,lock,goose,heavy
# ---- v5.5.0 rule tags (hand-fix detection) ----
def _slug(h):
    return re.sub(r'[^a-z0-9 -]','',h.strip().lower()).replace(' ','-')
def _norm(x):
    return " ".join(re.sub(r'[^a-z0-9]+',' ',(x or "").lower()).split())
def build_rules():
    """Set of normalized names (heading text, heading slug, anchor ids) of the live BUILD copy, or None when it can't be read."""
    try:
        with open(BUILD_PATH,encoding="utf-8",errors="replace") as f: t=f.read()
    except Exception: return None
    names=set()
    for l in t.splitlines():
        m=re.match(r'^#{1,6} (.*)',l)
        if m:
            h=re.sub(r'<[^>]+>','',m.group(1)).strip()
            names.add(_norm(h)); names.add(_norm(_slug(h)))
    for a in re.findall(r'<a id="([^"]+)"',t): names.add(_norm(a))
    names.discard("")
    return names
def rule_tags(path):
    """(rule, step, readonly, handfix, saw runner-rule, maintenance) from the first 30 lines of the job."""
    rule=None; step=None; ro=False; hf=None; seen_rule=False; mt=False
    try:
        with open(path,encoding="utf-8",errors="replace") as f:
            for i,l in enumerate(f):
                if i>=30: break
                m=re.match(r"\s*#\s*runner-rule\s*:(.*)$",l)
                if m and not seen_rule:
                    seen_rule=True; v=m.group(1).strip()
                    ms=re.search(r"\s+step\s+(\d+)\s*$",v,re.I)
                    if ms: step=int(ms.group(1)); v=v[:ms.start()].strip()
                    rule=v.strip('"\'` ')
                m=re.match(r"\s*#\s*runner-readonly\s*:\s*([A-Za-z]+)",l)
                if m and m.group(1).lower() in ("yes","true"): ro=True
                m=re.match(r"\s*#\s*runner-handfix\s*:(.*)$",l)
                if m and hf is None: hf=m.group(1).strip()
                m=re.match(r"\s*#\s*runner-maintenance\s*:\s*([A-Za-z]+)",l)
                if m and m.group(1).lower() in ("yes","true"): mt=True
    except Exception: pass
    return rule,step,ro,hf,seen_rule,mt
def job_project(path):
    """The project run folder name under VOD-work that the job names, or None."""
    try:
        with open(path,encoding="utf-8",errors="replace") as f: t=f.read()
    except Exception: return None
    m=re.search(r"(?m)^\s*#\s*runner-project\s*:\s*(.+?)\s*$","\n".join(t.splitlines()[:30]))
    if m: return os.path.basename(m.group(1).strip().strip('"\'').rstrip("\\/"))
    found=set()
    for mm in re.finditer(r"VOD-work[\\\\/]+([^\\\\/\"'\r\n]+)",t):
        n=mm.group(1).strip()
        if n and os.path.isdir(os.path.join(VOD_WORK,n)): found.add(n)
    return found.pop() if len(found)==1 else None
def classify(path):
    """None when the job is tagged properly or read-only, else (reason, detail)."""
    rule,step,ro,hf,seen,mt=rule_tags(path)
    if hf: return ("declared hand fix",hf)
    if ro or mt: return None
    if not seen: return ("untagged","no runner-rule, runner-readonly, runner-maintenance or runner-handfix line in the first 30 lines")
    if not rule or step is None: return ("bad rule tag","runner-rule %r has %s"%(rule,"no rule name" if not rule else "no step number"))
    names=build_rules()
    if names is None: return ("unknown rule","runner-rule %r step %d: the live BUILD copy %s could not be read"%(rule,step,BUILD_PATH))
    if _norm(rule) not in names: return ("unknown rule","runner-rule %r step %d names no heading or anchor of %s"%(rule,step,BUILD_PATH))
    return None
def log_handfix(name,path,lane):
    """Append a hand-fix record when the job is not tagged properly. Never raises and never stops the job."""
    try:
        c=classify(path)
        if c is None: return
        reason,detail=c
        h=hashlib.sha256(open(path,"rb").read()).hexdigest()
        proj=job_project(path)
        folder=os.path.join(VOD_WORK,proj) if proj else None
        if folder and os.path.isdir(folder): dest=os.path.join(folder,"handfixes.jsonl")
        else: dest=HF_GLOBAL
        now=datetime.datetime.now().astimezone()
        rid="hf-%s-%s-%s"%(now.strftime("%Y%m%d%H%M%S"),h[:8],os.path.splitext(name)[0][:40])
        rec={"id":rid,"time":now.isoformat(timespec="seconds"),"job":name,"lane":lane,"sha256":h,"reason":reason,"detail":detail,"project":proj,"runner":VER}
        with HFLOCK:
            with open(dest,"a",encoding="utf-8") as f: f.write(json.dumps(rec,ensure_ascii=False)+"\n")
        rlog("hand fix %s: %s (%s) id=%s logged to %s lane=%s"%(name,reason,detail,rid,dest,lane))
    except Exception as e:
        try: rlog("hand-fix logging failed for %s: %s: %s"%(name,type(e).__name__,e))
        except Exception: pass
def check_rule_script(name,path,lane):
    r"""DRAFT: a job tagged runner-rule must be the kept, validated script for its rule's current section hash.
    Reasons: no kept script | script differs from kept script | kept script not validated | kept script changed on disk.
    Never raises and never stops the job. Shadow mode (default) writes jobs\rule-script-shadow.jsonl;
    enforce mode writes the project's handfixes.jsonl, so verify_build's hand fix gate sees it."""
    try:
        sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
        import rule_script_cache as rsc
        rule,step,ro,hf,seen,_mt=rule_tags(path)
        if ro or hf or not seen or not rule: return
        try:
            with open(BUILD_PATH,encoding="utf-8",errors="replace") as f: bt=f.read()
        except Exception: return
        c=rsc.check_job(path,rule,bt,RULE_SCRIPTS)
        if c is None: return
        reason,detail=c
        h=hashlib.sha256(open(path,"rb").read()).hexdigest()
        proj=job_project(path)
        now=datetime.datetime.now().astimezone()
        rec={"id":"rs-%s-%s"%(now.strftime("%Y%m%d%H%M%S"),h[:8]),"time":now.isoformat(timespec="seconds"),"job":name,"lane":lane,"sha256":h,"reason":reason,"detail":detail,"rule":rule,"project":proj,"runner":VER}
        if RULE_SCRIPT_ENFORCE:
            folder=os.path.join(VOD_WORK,proj) if proj else None
            dest=os.path.join(folder,"handfixes.jsonl") if folder and os.path.isdir(folder) else HF_GLOBAL
        else: dest=os.path.join(ROOT,"rule-script-shadow.jsonl")
        with HFLOCK:
            with open(dest,"a",encoding="utf-8") as f: f.write(json.dumps(rec,ensure_ascii=False)+"\n")
        rlog("rule script %s: %s (%s) logged to %s"%(name,reason,detail,dest))
    except Exception as e:
        try: rlog("rule script check failed for %s: %s: %s"%(name,type(e).__name__,e))
        except Exception: pass
def lock_free(lock):
    """True when no running job holds <lock>. A lock file whose runner is gone is stale and removed."""
    with STATE:
        if lock in HELDLOCK: return False, HELDLOCK[lock]
    lf=os.path.join(LOCKS,"runner-%s.lock"%lock)
    if os.path.exists(lf):
        try: parts=open(lf,encoding="utf-8").read().strip().split("|"); pid=int(parts[0]); who=parts[1] if len(parts)>1 else "?"
        except Exception: pid=0; who="?"
        if pid and pid!=os.getpid() and alive(pid): return False, who
        try: os.remove(lf); rlog("removed stale lock %s left by %s (runner pid %s is gone)"%(lock,who,pid))
        except Exception: pass
    return True, None
def take_lock(lock,name):
    with STATE: HELDLOCK[lock]=name; LOCKJOB[name]=lock
    try: open(os.path.join(LOCKS,"runner-%s.lock"%lock),"w",encoding="utf-8").write("%d|%s"%(os.getpid(),name))
    except Exception: pass
def free_lock(name):
    with STATE: lock=LOCKJOB.pop(name,None); HELDLOCK.pop(lock,None) if lock else None
    if lock:
        try: os.remove(os.path.join(LOCKS,"runner-%s.lock"%lock))
        except Exception: pass
        rlog("lock %s released by %s"%(lock,name))
def jbase(n):
    n=os.path.basename(n.strip().strip('"').strip("'"))
    return n[:-3] if n.lower().endswith(".py") else (n[:-4] if n.lower().endswith(".ps1") else n)
def last_exit(base):
    """The way the latest run of a job ended, from its log: '0', another code, 'cancelled', or None when it never ran."""
    lp=os.path.join(LOGS,base+".log")
    if not os.path.exists(lp): return None
    try:
        with open(lp,"rb") as f:
            sz=os.path.getsize(lp); f.seek(max(0,sz-20000)); t=f.read().decode("utf-8","replace")
    except Exception: return None
    res=None
    for l in t.splitlines():
        m=re.search(r"EXIT CODE (.*)$",l)
        if m: res=m.group(1).strip()
        elif "CANCELLED before start" in l: res="cancelled"
    return res
def hold(name,src,lp,why):
    dst=os.path.join(HELD,name)
    if os.path.exists(dst): os.remove(dst)
    shutil.move(src,dst)
    with open(lp,"a",encoding="utf-8") as lf: lf.write(time.strftime("%H:%M:%S ")+"HELD before start (runner-after): %s; moved to jobs\\held\n"%why)
    rlog("held %s: %s"%(name,why))
def cancel_hit(name):
    base=os.path.splitext(name)[0]
    for c in (name,base,name+".txt",base+".txt"):
        cp=os.path.join(CANCEL,c)
        if os.path.exists(cp):
            try: os.remove(cp)
            except Exception: pass
            return True
    return False
def kill_tree(pid):
    if not IS_NT:
        try:
            import signal; os.killpg(pid,signal.SIGKILL); return (0,"killpg")
        except Exception as e: return (1,str(e))
    r=subprocess.run(["taskkill","/T","/F","/PID",str(pid)],capture_output=True,text=True,creationflags=CNW,stdin=subprocess.DEVNULL)
    return (r.returncode,(r.stdout+r.stderr).strip().replace("\r","").replace("\n"," | ")[-600:])
def smi_path():
    for p in (shutil.which("nvidia-smi"),r"C:\Windows\System32\nvidia-smi.exe",r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe"):
        if p and os.path.exists(p): return p
    return None
def vram_mb():
    """(free_mb, total_mb) of the GPU with most free memory, or None when it can't be read."""
    fake=os.environ.get("RUNNER_FAKE_VRAM_FREE_MB")
    if fake: return (float(fake),float(os.environ.get("RUNNER_FAKE_VRAM_TOTAL_MB","24000")))
    p=smi_path()
    if not p: return None
    try:
        r=subprocess.run([p,"--query-gpu=memory.free,memory.total","--format=csv,noheader,nounits"],capture_output=True,text=True,timeout=20,creationflags=CNW,stdin=subprocess.DEVNULL)
        best=None
        for l in r.stdout.strip().splitlines():
            a=[x.strip() for x in l.split(",")]
            if len(a)>=2:
                v=(float(a[0]),float(a[1]))
                if best is None or v[0]>best[0]: best=v
        return best
    except Exception: return None
def goose_models():
    """Names of the models loaded on Goose's Ollama, from GET /api/ps (read only), cached for GOOSE_POLL seconds. [] when Ollama is not answering (fail open)."""
    c=GOOSE_CACHE; now=time.time()
    if now-c["t"]<GOOSE_POLL: return c["models"]
    models=[]; err=None
    try:
        raw=urllib.request.urlopen(urllib.request.Request(GOOSE_PS,method="GET"),timeout=5).read()
        ms=json.loads(raw).get("models") or []
        models=[str(m.get("name") or m.get("model") or "?") for m in ms]
        idles=[]
        for m in ms:
            try:
                exp=datetime.datetime.fromisoformat(str(m.get("expires_at")).replace("Z","+00:00"))
                if exp.tzinfo is None: exp=exp.astimezone()
                last=exp-datetime.timedelta(minutes=GOOSE_KEEPALIVE_MIN); idles.append(max(0.0,(datetime.datetime.now(exp.tzinfo)-last).total_seconds()/60.0))
            except Exception: idles.append(None)   # unreadable -> counts as active
        idle=0.0 if any(v is None for v in idles) else (min(idles) if idles else None)
    except Exception as e: err="%s: %s"%(type(e).__name__,str(e)[:120]); idle=None
    c["t"]=now; c["models"]=models; c["err"]=err; c["idle"]=idle
    if err and c["errlogged"]!=err: c["errlogged"]=err; rlog("goose check: %s did not answer (%s); holding nothing for Goose until it does"%(GOOSE_PS,err))
    if not err and c["errlogged"]: c["errlogged"]=None; rlog("goose check: %s answers again"%GOOSE_PS)
    return models
def goose_hold_reason(name):
    """Why a gpu or heavy resolve job must wait for Goose right now, or None."""
    with STATE: owners=[k for k in GOOSE_OWN if k!=name]
    if owners: return "a Goose run started by %s is in progress"%", ".join(owners)
    ms=goose_models()
    if ms:
        idle=GOOSE_CACHE.get("idle")
        if idle is None or idle<GOOSE_IDLE_MIN:
            return "Goose's Ollama on 11435 has a model loaded (%s) and Goose was active %s (quiet window %g min)"%(", ".join(ms),("%.1f min ago"%idle) if idle is not None else "at an unknown time",GOOSE_IDLE_MIN)
    return None
def notify_pref(path):
    """'always', 'never' or None from a "# runner-notify:" line in the job's first 30 lines."""
    try:
        with open(path,encoding="utf-8",errors="replace") as f:
            for i,l in enumerate(f):
                if i>=30: break
                m=re.match(r"\s*#\s*runner-notify\s*:\s*([A-Za-z]+)",l)
                if m: return m.group(1).lower()
    except Exception: pass
    return None
def _notify_send(name,body):
    if not NOTIFY_URL: return
    try:
        try:
            with open(NOTIFY_SECRET,encoding="utf-8") as f: key=f.read().strip().encode("utf-8")
        except Exception as e: rlog("notify %s: secret file unreadable (%s); not sent"%(name,type(e).__name__)); return
        if not key: rlog("notify %s: secret file empty; not sent"%name); return
        last=None
        for attempt in range(3):
            if attempt: time.sleep(3*attempt)
            try:
                t=str(int(time.time()))
                sig=hmac.new(key,(t+".").encode("utf-8")+body,hashlib.sha256).hexdigest()
                req=urllib.request.Request(NOTIFY_URL,data=body,method="POST",headers={"Content-Type":"application/json","X-Runner-Signature":"t=%s,v1=%s"%(t,sig),"User-Agent":"job-runner/"+VER})
                with urllib.request.urlopen(req,timeout=10) as r: st=r.status
                if 200<=st<300: rlog("notify %s: POST ok HTTP %s (attempt %d)"%(name,st,attempt+1)); return
                last="HTTP %s"%st
            except urllib.error.HTTPError as e: last="HTTP %s"%e.code
            except Exception as e: last="%s: %s"%(type(e).__name__,str(e)[:120])
        rlog("notify %s: POST failed after 3 attempts (%s)"%(name,last))
    except Exception as e:
        try: rlog("notify %s: error %s"%(name,type(e).__name__))
        except Exception: pass
def notify(name,lane,code,why,dur,lp,pref,errs=None,kind=None):
    try:
        errs=errs or {}
        if not errs and pref=="never": return
        if not errs and pref!="always" and dur<NOTIFY_MIN_S: return
        if errs: status=([s for s in ("oom","spill","shared_spill","swap") if s in errs] or sorted(errs))[0]
        elif code==0: status="done"
        elif why and why.startswith("timeout"): status="timeout"
        elif why: status="cancelled"
        else: status="failed"
        ex=code if isinstance(code,int) else str(code)
        payload={"job":name,"lane":lane,"exit":ex,"status":status,"duration_s":round(dur,1),"log":lp,"finished_at":datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
        if errs: payload["error"]=" | ".join("%s: %s"%(k,v) for k,v in sorted(errs.items()))
        if kind: payload["kind"]=kind
        body=json.dumps(payload,separators=(",",":")).encode("utf-8")
        threading.Thread(target=_notify_send,args=(name,body),daemon=True).start()
    except Exception as e:
        try: rlog("notify %s: error %s"%(name,type(e).__name__))
        except Exception: pass
def goose_preempt(name,lp,need_mb,vm):
    """Unload Goose's idle model(s) on 11435 so <name> fits. Returns the new (free_mb,total_mb) on success, else None."""
    try:
        now=time.time()
        if WAITLOG.get(name+"|preempt",0)+60>now: return None
        with STATE: owners=[k for k in GOOSE_OWN if k!=name]
        if owners: return None
        GOOSE_CACHE["t"]=0.0; ms=goose_models()
        if not ms or GOOSE_CACHE.get("err"): return None
        idle=GOOSE_CACHE.get("idle")
        if idle is None or idle<max(GOOSE_IDLE_MIN,5.0): return None
        WAITLOG[name+"|preempt"]=now
        gen=GOOSE_PS.rsplit("/api/",1)[0]+"/api/generate"
        for m in ms:
            body=json.dumps({"model":m,"keep_alive":0}).encode("utf-8")
            req=urllib.request.Request(gen,data=body,method="POST",headers={"Content-Type":"application/json"})
            with urllib.request.urlopen(req,timeout=30) as r: r.read()
        gone=False
        for _ in range(15):
            time.sleep(2); GOOSE_CACHE["t"]=0.0
            left=[x for x in goose_models() if x in ms]
            if not left and not GOOSE_CACHE.get("err"): gone=True; break
        vm2=vram_mb()
        before="%.1f"%(vm[0]/1024); after=("%.1f"%(vm2[0]/1024)) if vm2 else "?"
        if not gone:
            msg="GOOSE PREEMPT failed: %s still listed 30 s after keep_alive 0, idle %.0fm, free %s->%s GB; waiting as before"%(", ".join(ms),idle,before,after)
            rlog(msg+" (job %s)"%name)
            with open(lp,"a",encoding="utf-8") as lf: lf.write(time.strftime("%H:%M:%S ")+msg+"\n")
            return None
        msg="GOOSE PREEMPT: unloaded %s, idle %.0fm, free %s->%s GB"%(", ".join(ms),idle,before,after)
        rlog(msg+" (job %s, needs %.1f GB)"%(name,need_mb/1024))
        with open(lp,"a",encoding="utf-8") as lf: lf.write(time.strftime("%H:%M:%S ")+msg+"\n")
        return vm2
    except Exception as e:
        msg="GOOSE PREEMPT failed: %s: %s; waiting as before"%(type(e).__name__,str(e)[:160])
        try:
            rlog(msg+" (job %s)"%name)
            with open(lp,"a",encoding="utf-8") as lf: lf.write(time.strftime("%H:%M:%S ")+msg+"\n")
        except Exception: pass
        return None
# ---- v6.0.0 gpu lane: per-kind adaptive num_workers ----
SAMPLE_S=2.0
_RUNNER_DIR=os.path.dirname(os.path.abspath(__file__))
if _RUNNER_DIR not in sys.path: sys.path.insert(0,_RUNNER_DIR)
import ollama_runner as OL
OLLAMA_PS=("http://127.0.0.1:11434/api/ps","http://127.0.0.1:11435/api/ps")   # read only (GET)
KIND_RE=re.compile(r"\s*#\s*runner-kind\s*:\s*([A-Za-z0-9:._-]+)")
ROLE_RE=re.compile(r"\s*#\s*runner-role\s*:\s*(\S+)")   # v5.6.2
MODEL_RE=re.compile(r"\s*#\s*runner-model\s*:\s*(\S+)")   # v5.6.2
MODEL_LIT_RE=re.compile(r"""["']model["']\s*:\s*["']([^"'\s]+)["']""")   # v5.6.2: a model literal in the script
MODELFILE_RE=re.compile(r"\s*#\s*runner-model-file\s*:\s*(.+?)\s*$")   # v5.6.2
OLLAMA_TAGS=os.environ.get("RUNNER_OLLAMA_TAGS_URL") or "http://127.0.0.1:11434/api/tags"   # read only (GET)
INFER=[("vision",re.compile(r"qwen[0-9.]*-?vl|llava|minicpm-v|moondream",re.I)),
       ("whisper",re.compile(r"faster_whisper|WhisperModel\s*\(|whisperx",re.I)),
       ("parakeet",re.compile(r"parakeet",re.I)),
       ("demucs",re.compile(r"\bdemucs\b",re.I)),
       ("diarization",re.compile(r"pyannote|diarization",re.I))]
OOM_RE=re.compile(r"CUDA out of memory|OutOfMemoryError|\bout of memory\b|CUBLAS_STATUS_ALLOC_FAILED|cudaErrorMemoryAllocation|cudaMalloc failed|requires more system memory|\bMemoryError\b",re.I)
OOM_CODES=(3221225495,-1073741801)   # 0xC0000017 STATUS_NO_MEMORY
def _envf(name,default):
    try: return float(os.environ.get(name) or default)
    except Exception: return float(default)
GPU_MAX_WORKERS=max(1,_gpu_cap() or int(_envf("RUNNER_GPU_MAX_WORKERS",64)))
PROBE_COOLDOWN_S=_envf("RUNNER_PROBE_COOLDOWN_S",30)
UNLOCK_JUMP_MB=_envf("RUNNER_UNLOCK_FREE_VRAM_JUMP_MB",2048)
UNLOCK_IDLE_S=_envf("RUNNER_UNLOCK_IDLE_S",1800)
UNLOCK_CHECK_S=_envf("RUNNER_UNLOCK_CHECK_S",10)
UNLOCK_AFTER_S=_envf("RUNNER_UNLOCK_AFTER_S",900)
SAT_UTIL=_envf("RUNNER_GPU_SAT_UTIL",99)
SAT_WINDOW_S=_envf("RUNNER_GPU_SAT_WINDOW_S",60)
PROBE_WINDOW_S=_envf("RUNNER_PROBE_WINDOW_S",60)
UTIL_FULL=_envf("RUNNER_GPU_UTIL_FULL",99)
UTIL_WINDOW_S=_envf("RUNNER_GPU_UTIL_WINDOW_S",20)
UTIL_MIN_SAMPLES=4
SETTLE_S=_envf("RUNNER_OVERLOAD_SETTLE_S",20)
SWAP_LOAD=95.0; SWAP_S=16.0
CPU_LOAD=95.0
SHARED_MB=_envf("RUNNER_SHARED_SPILL_MB",512)
SHARED_S=_envf("RUNNER_SHARED_SPILL_S",16)
OL_EVERY_S=10.0
REQUEUE_MAX=int(_envf("RUNNER_GPU_REQUEUE_MAX",3))
FLOOR_WARN_S=_envf("RUNNER_FLOOR_WARN_S",600)
WSTATE=os.path.join(RS,"gpu_workers.json")
CTRL=threading.RLock()   # num_workers state; take it before STATE, never inside STATE
GJ={}        # running gpu job -> {"kind","src","ollama","t0","prespill"}
JERR={}      # running job -> {status: message} flagged while it runs
LOGOFF={}    # running job -> byte offset in its log where this run's output starts
KILLREQ={}   # running gpu job -> why the runner kills it (overload, newest worker)
CHANGED={}   # kind -> last time a job of it started or was killed
FLOORLOG={}  # kind -> last floor warning time
GPU_SAMPLES=[]
SIG={"swap_since":None,"ram_load":None,"cpu_since":None,"cpu_load":None,"shared_since":None,"shared_mb":0.0,"shared_per":{},"ol_base":set(),"ol_new":None,"ol_t":0.0,"settle_until":0.0}
CPU_PREV={"idle":None,"total":None}
CPU_CACHE={"t":0.0,"load":None}
SHARED_LOGGED=[False]
def load_wstate():
    try:
        with open(WSTATE,encoding="utf-8") as f: s=json.load(f)
        if not isinstance(s,dict): raise ValueError("not a dict")
    except Exception: s={}
    if not isinstance(s.get("kinds"),dict): s["kinds"]={}
    if not isinstance(s.get("requeues"),dict): s["requeues"]={}
    for k in s["kinds"].values():
        if isinstance(k,dict):
            k["probing"]=False; k["probe_until"]=0.0
            for f in ("probe_backoff_s","next_probe_at"): k.pop(f,None)   # v6.0.0 backoff fields
    return s
WS=load_wstate()
def save_wstate():
    try:
        with CTRL:
            tmp=WSTATE+".tmp"
            with open(tmp,"w",encoding="utf-8") as f: json.dump(WS,f,indent=1)
            os.replace(tmp,WSTATE)
    except Exception as e: rlog("gpu workers: could not save %s (%s)"%(WSTATE,type(e).__name__))
def gpu_sample():
    """{'used','free','total','util'} in MB/% for the largest GPU, or None."""
    fake=os.environ.get("RUNNER_FAKE_VRAM_FREE_MB")
    if fake:
        tot=float(os.environ.get("RUNNER_FAKE_VRAM_TOTAL_MB","24000")); return {"used":tot-float(fake),"free":float(fake),"total":tot,"util":0.0}
    p=smi_path()
    if not p: return None
    try:
        r=subprocess.run([p,"--query-gpu=memory.used,memory.free,memory.total,utilization.gpu","--format=csv,noheader,nounits"],capture_output=True,text=True,timeout=20,creationflags=CNW,stdin=subprocess.DEVNULL)
        best=None
        for l in r.stdout.strip().splitlines():
            a=[x.strip() for x in l.split(",")]
            if len(a)>=3:
                try: u=float(a[3]) if len(a)>=4 else 0.0
                except Exception: u=0.0
                v={"used":float(a[0]),"free":float(a[1]),"total":float(a[2]),"util":u}
                if best is None or v["total"]>best["total"]: best=v
        return best
    except Exception: return None
def mem_status():
    """System RAM: {'load' %, 'avail' MB, 'total' MB}, or None."""
    fake=os.environ.get("RUNNER_FAKE_RAM_LOAD")
    if fake not in (None,""):
        try:
            load=float(fake); tot=float(os.environ.get("RUNNER_FAKE_RAM_TOTAL_MB","32000"))
            return {"load":load,"avail":tot*(1.0-load/100.0),"total":tot}
        except Exception: pass
    try:
        if IS_NT:
            class MS(ctypes.Structure):
                _fields_=[("dwLength",ctypes.c_ulong),("dwMemoryLoad",ctypes.c_ulong),("ullTotalPhys",ctypes.c_ulonglong),("ullAvailPhys",ctypes.c_ulonglong),("ullTotalPageFile",ctypes.c_ulonglong),("ullAvailPageFile",ctypes.c_ulonglong),("ullTotalVirtual",ctypes.c_ulonglong),("ullAvailVirtual",ctypes.c_ulonglong),("ullAvailExtendedVirtual",ctypes.c_ulonglong)]
            m=MS(); m.dwLength=ctypes.sizeof(MS)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)): return None
            return {"load":float(m.dwMemoryLoad),"avail":m.ullAvailPhys/1048576.0,"total":m.ullTotalPhys/1048576.0}
        d={}
        for l in open("/proc/meminfo"):
            k,v=l.split(":",1); d[k]=float(v.split()[0])/1024.0
        return {"load":100.0*(1-d["MemAvailable"]/d["MemTotal"]),"avail":d["MemAvailable"],"total":d["MemTotal"]}
    except Exception: return None
def cpu_status():
    """System CPU use in percent, or None until two samples exist or when it cannot be read."""
    fake=os.environ.get("RUNNER_FAKE_CPU_LOAD")
    if fake not in (None,""):
        try: return float(fake)
        except Exception: pass
    now=time.time()
    if CPU_CACHE["load"] is not None and now-CPU_CACHE["t"]<1.0: return CPU_CACHE["load"]
    try:
        if IS_NT:
            class FT(ctypes.Structure):
                _fields_=[("dwLowDateTime",ctypes.c_ulong),("dwHighDateTime",ctypes.c_ulong)]
            idle,kern,user=FT(),FT(),FT()
            if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle),ctypes.byref(kern),ctypes.byref(user)): return None
            def q(ft): return (int(ft.dwHighDateTime)<<32)|int(ft.dwLowDateTime)
            idle_v=float(q(idle)); total=float(q(kern)+q(user))   # kernel time includes idle
        else:
            parts=open("/proc/stat").readline().split()
            nums=[float(x) for x in parts[1:]]
            idle_v=nums[3]+(nums[4] if len(nums)>4 else 0.0); total=sum(nums)
        prev_idle,prev_total=CPU_PREV["idle"],CPU_PREV["total"]
        CPU_PREV["idle"]=idle_v; CPU_PREV["total"]=total
        if prev_total is None: return None
        dt=total-prev_total; di=idle_v-prev_idle
        if dt<=0: return CPU_CACHE["load"]
        load=max(0.0,min(100.0,100.0*(1.0-di/dt)))
        CPU_CACHE["t"]=now; CPU_CACHE["load"]=load
        return load
    except Exception: return None
def host_cap_reason(lane=None):
    """Why a job must not start because RAM, or for a non-gpu job CPU, is at or over the 95% cap, or None."""
    bits=[]
    m=mem_status()
    if m and m["load"]>=SWAP_LOAD: bits.append("system RAM at %.0f%%"%m["load"])
    if lane!="gpu":
        c=cpu_status()
        if c is not None and c>=CPU_LOAD: bits.append("CPU at %.0f%%"%c)
    return "; ".join(bits) if bits else None
def is_pause_gaming_hold(name):
    """True for a gaming-pause hold. These may start at the 95% host cap, and the cap does not kill them."""
    return "pause_gaming" in (name or "").lower()
def _job_kind_base(path):
    """(kind key, 'tag'|'inferred'|'none', uses_ollama). Tag '# runner-kind: vision:p4' wins; else inferred from the script when exactly one kind matches; else 'unknown'."""
    kind=None
    try:
        with open(path,encoding="utf-8",errors="replace") as f: txt=f.read(400000)
    except Exception: txt=""
    for l in txt.splitlines()[:30]:
        m=KIND_RE.match(l)
        if m: kind=m.group(1).lower(); break
    ol=bool(re.search(r"11434|ollama",txt,re.I))
    role=None
    for l in txt.splitlines()[:30]:
        m=ROLE_RE.match(l)
        if m:
            role=m.group(1).lower()
            if role=="load":
                rlog("runner-role 'load' in %s ignored; the Ollama runner loads the model"%(os.path.basename(path))); role=None
            elif role!="worker":
                rlog("runner-role '%s' in %s ignored; use worker"%(role[:40],os.path.basename(path))); role=None
            break
    def keyed(k,src,o):
        if role and k!="unknown": return "%s:%s"%(k,role),src+"+role",o
        return k,src,o
    if kind: return keyed(kind,"tag",(ol or kind.split(":")[0]=="vision"))
    hits=[k for k,rx in INFER if rx.search(txt)]
    if len(hits)==1: return keyed(hits[0],"inferred",(ol or hits[0]=="vision"))
    return "unknown","none",ol
JOBMODEL={}   # v5.6.2: job path -> model name or None, filled by job_kind
def job_model(txt):
    """Model name from '# runner-model: <name>' in the first 30 lines, else from exactly one distinct "model": "..." literal in the script, else None."""
    for l in txt.splitlines()[:30]:
        m=MODEL_RE.match(l)
        if m: return m.group(1)
    lits=sorted(set(MODEL_LIT_RE.findall(txt)))
    return lits[0] if len(lits)==1 else None
def model_suffix(model):
    """'@<first 12 hex of the digest>' from Ollama GET /api/tags; '@<model name>' (logged) when Ollama is unreachable or the model is not listed."""
    try:
        ms=json.loads(urllib.request.urlopen(urllib.request.Request(OLLAMA_TAGS,method="GET"),timeout=3).read()).get("models") or []
    except Exception as e:
        rlog("gpu model key: Ollama /api/tags unreachable (%s); key uses the model name %s"%(type(e).__name__,model)); return "@"+model.lower()
    want=model.lower(); wants={want, want+":latest"} if ":" not in want.split("/")[-1] else {want}
    for m in ms:
        names={str(m.get("name") or "").lower(), str(m.get("model") or "").lower()}
        if names & wants:
            d=str(m.get("digest") or "").split(":")[-1].lower()
            if re.fullmatch(r"[0-9a-f]{12,}",d): return "@"+d[:12]
            break
    rlog("gpu model key: model %s not found in Ollama /api/tags (or has no digest); key uses the model name"%model); return "@"+model.lower()
FILEHASH={}   # v5.6.2: (path, size, mtime_ns) -> first 12 hex of the file's sha256
def model_file_suffix(path,txt):
    """'@<first 12 hex of sha256>' of the file named by '# runner-model-file: <path>' (first 30 lines), or '' when absent or unreadable (logged).
    A relative path is taken from the job's folder. The hash is cached by path, size and mtime."""
    mf=None
    for l in txt.splitlines()[:30]:
        m=MODELFILE_RE.match(l)
        if m: mf=m.group(1).strip().strip('"').strip("'"); break
    if not mf: return ""
    fp=mf if os.path.isabs(mf) else os.path.join(os.path.dirname(os.path.abspath(path)),mf)
    try:
        st=os.stat(fp); ck=(fp,st.st_size,st.st_mtime_ns)
        if ck not in FILEHASH:
            h=hashlib.sha256()
            with open(fp,"rb") as f:
                for chunk in iter(lambda:f.read(1<<20),b""): h.update(chunk)
            FILEHASH[ck]=h.hexdigest()[:12]
        return "@"+FILEHASH[ck]
    except Exception as e:
        rlog("gpu model key: runner-model-file %s unreadable (%s); key has no model part"%(mf,type(e).__name__)); return ""
def with_model(path,res,txt):
    k=res[0]
    if k=="unknown": return res
    fs=model_file_suffix(path,txt)
    if fs: return (k+fs,)+tuple(res[1:])
    model=JOBMODEL.get(path)
    tagged=any(MODEL_RE.match(l) for l in txt.splitlines()[:30])
    if not (res[2] or tagged) or not model: return res
    return (k+model_suffix(model),)+tuple(res[1:])
def job_kind(path):
    """v5.6.2: the base kind (with role), plus '@<model12>': the Ollama model digest (or its name) for an Ollama job, or the model file hash."""
    try:
        with open(path,encoding="utf-8",errors="replace") as f: txt=f.read(400000)
    except Exception: txt=""
    JOBMODEL[path]=job_model(txt)
    return with_model(path,_job_kind_base(path),txt)
OLLAMA_HOLD={"on":False,"why":""}   # while True, Ollama gpu jobs wait so a slot restart can finish
OLLAMA_FIT={}   # kind -> last fit message
def job_uses_ollama(kind,ol):
    return bool(ol) or str(kind or "").startswith("vision")
def ollama_model_for(path,kind):
    model=JOBMODEL.get(path)
    if model: return model
    try:
        with open(path,encoding="utf-8",errors="replace") as f: txt=f.read(400000)
    except Exception: txt=""
    return job_model(txt)
def ollama_serve_log():
    return os.path.join(RS,"ollama-serve.log")
def ollama_requeue_running(kind,why):
    """Ask running jobs of <kind> to stop so they can be requeued after a slot restart."""
    for name,_g in gpu_running(kind):
        with STATE: KILLREQ[name]=why
        job_log_line(name,"RUNNER OLLAMA: %s; this job is requeued after the server restart"%why)
def ollama_asks_in_flight(kind):
    """True when Ollama asks of <kind> are still running."""
    return bool(gpu_running(kind))
def ollama_pending_workers(kind):
    with CTRL:
        p=kstate(kind).get("pending_workers")
    try: return max(1,int(p)) if p not in (None,"") else None
    except Exception: return None
def ollama_set_pending(kind,want,now=None):
    """Remember <want> and leave live slots and num_workers alone while asks run."""
    want=max(1,int(want)); now=time.time() if now is None else now
    with CTRL:
        k=kstate(kind); old=k["num_workers"]; prev=k.get("pending_workers")
        k["pending_workers"]=want
        save_wstate()
    if prev!=want:
        rlog("OLLAMA DEFER kind=%s: live slots stay; pending num_workers %s -> %d after in-flight asks finish (now %d) lane=gpu"%(kind,old if prev in (None,"") else prev,want,old))
    return want
def ollama_clear_pending(kind):
    with CTRL:
        k=kstate(kind)
        if "pending_workers" in k:
            k.pop("pending_workers",None); save_wstate()
def ollama_apply_fit(kind,model,want,now=None):
    """Keep 11434 slots equal to <want> and the model fully on the GPU. Lowers num_workers when the model spills.
    Returns (ok, fitted, message). Never raises."""
    now=time.time() if now is None else now
    want=max(1,int(want))
    OLLAMA_HOLD["on"]=True; OLLAMA_HOLD["why"]="fitting %s at %d slots"%(model,want)
    try:
        ok,fitted,msg=OL.fit_slots(model,want,log_path=ollama_serve_log())
        OLLAMA_FIT[kind]=msg
        with CTRL:
            k=kstate(kind)
            if fitted!=k["num_workers"]:
                old=k["num_workers"]; k["num_workers"]=max(1,int(fitted))
                if fitted<old:
                    k["locked"]=True; k["locked_at"]=now; k["locked_reason"]="spill"; k["locked_workers"]=k["num_workers"]
                    smp=gpu_sample(); k["locked_free_vram_mb"]=(float(smp["free"]) if smp else None)
                    k["probing"]=False; k["probe_until"]=0.0
                save_wstate()
                rlog("OLLAMA FIT kind=%s: num_workers %d -> %d; %s lane=gpu"%(kind,old,k["num_workers"],msg))
            elif ok:
                rlog("OLLAMA READY kind=%s: %s lane=gpu"%(kind,msg))
            else:
                rlog("OLLAMA HOLD kind=%s: %s lane=gpu"%(kind,msg))
        if not ok:
            return False,fitted,msg
        have=OL.live_slots()
        with CTRL: nw=kstate(kind)["num_workers"]
        if have!=nw:
            return False,fitted,"slots %s != num_workers %d"%(have,nw)
        if not OL.model_fully_on_gpu(model):
            return False,fitted,"model %s is not fully on the GPU"%model
        return True,fitted,msg
    except Exception as e:
        msg="%s: %s"%(type(e).__name__,str(e)[:160])
        try: rlog("OLLAMA FIT failed kind=%s: %s lane=gpu"%(kind,msg))
        except Exception: pass
        return False,want,msg
    finally:
        OLLAMA_HOLD["on"]=False; OLLAMA_HOLD["why"]=""
def ollama_model_for_kind(kind):
    model=None
    for name,g in gpu_running(kind):
        src=os.path.join(RUNNING,name)
        model=ollama_model_for(src,kind) or model
        if model: break
    if model: return model
    try:
        for f in os.listdir(INBOX):
            p=os.path.join(INBOX,f)
            if job_kind_cached(p)[0]==kind:
                model=ollama_model_for(p,kind)
                if model: break
    except Exception: pass
    return model
def ollama_kind_uses_server(kind):
    """True when this kind has running or queued jobs that use the runner's Ollama."""
    if any(g.get("ollama") for _,g in gpu_running(kind)): return True
    try:
        for f in os.listdir(INBOX):
            p=os.path.join(INBOX,f)
            if f.lower().endswith((".py",".ps1")) and job_kind_cached(p)[0]==kind and job_kind_cached(p)[2]:
                return True
    except Exception: pass
    return False
def ollama_apply_pending(kind,now=None):
    """After in-flight asks finish, apply pending num_workers and restart 11434 once."""
    now=time.time() if now is None else now
    pending=ollama_pending_workers(kind)
    if pending is None: return True,""
    if ollama_asks_in_flight(kind):
        have=OL.live_slots() if OL.port_up() else None
        return False,"live slots stay %s until in-flight asks finish; then num_workers becomes %d"%(have,pending)
    with CTRL:
        k=kstate(kind); old=k["num_workers"]; k["num_workers"]=max(1,min(kmax(kind),pending)); k.pop("pending_workers",None)
        if k["num_workers"]>old:
            k["probing"]=True; k["probe_until"]=now+PROBE_WINDOW_S
        save_wstate(); want=k["num_workers"]
    if want!=old:
        rlog("OLLAMA APPLY kind=%s: num_workers %d -> %d after in-flight asks finished lane=gpu"%(kind,old,want))
    model=ollama_model_for_kind(kind)
    if not model: return True,""
    ok,fitted,msg=ollama_apply_fit(kind,model,want,now)
    return ok,msg
def ollama_prepare_admit(name,src,kind,ol,now=None):
    """Before an Ollama job starts: slots == num_workers and the model fully on the GPU, or refuse.
    While asks are in flight, leave the live slot count alone and do not kill those asks."""
    if not job_uses_ollama(kind,ol): return True,""
    if OLLAMA_HOLD["on"]: return False,"Ollama server is restarting (%s)"%OLLAMA_HOLD["why"]
    model=ollama_model_for(src,kind)
    if not model: return False,"Ollama job %s names no model"%name
    pending=ollama_pending_workers(kind)
    if pending is not None:
        ok,msg=ollama_apply_pending(kind,now)
        if not ok: return False,msg
    with CTRL: want=kstate(kind)["num_workers"]
    have=OL.live_slots() if OL.port_up() else None
    ready=have==want and OL.model_fully_on_gpu(model)
    if ready: return True,"slots %d; %s fully on GPU"%(want,model)
    if ollama_asks_in_flight(kind):
        if have!=want: ollama_set_pending(kind,want,now)
        return False,"waiting; live slots stay %s until in-flight asks finish"%have
    ok,fitted,msg=ollama_apply_fit(kind,model,want,now)
    if not ok: return False,msg
    return True,msg
def ollama_after_count_change(kind,now=None):
    """When an Ollama kind's worker count changes, leave live slots alone while asks run.
    Apply the new count and restart 11434 once after those asks finish. Never kill asks just
    because the worker count changed."""
    if not ollama_kind_uses_server(kind): return
    with CTRL: want=int(kstate(kind).get("pending_workers") or kstate(kind)["num_workers"])
    if ollama_asks_in_flight(kind):
        ollama_set_pending(kind,want,now)
        have=OL.live_slots() if OL.port_up() else None
        if have:
            with CTRL:
                k=kstate(kind); k["num_workers"]=max(1,int(have)); save_wstate()
        return
    ollama_apply_pending(kind,now)
    with CTRL: want=kstate(kind)["num_workers"]
    model=ollama_model_for_kind(kind)
    if not model: return
    have=OL.live_slots() if OL.port_up() else None
    if have==want and OL.model_fully_on_gpu(model): return
    ollama_apply_fit(kind,model,want,now)
def ollama_apply_pending_idle(now=None):
    """Apply any deferred Ollama worker counts whose asks have finished."""
    now=time.time() if now is None else now
    kinds=[]
    with CTRL:
        kinds=[kd for kd,k in WS["kinds"].items() if isinstance(k,dict) and k.get("pending_workers") not in (None,"")]
    for kind in kinds:
        if ollama_asks_in_flight(kind): continue
        ollama_apply_pending(kind,now)
def ollama_spills():
    """Models on either Ollama whose size_vram < size (part of the model is on the CPU). Read only."""
    out=set()
    for u in OLLAMA_PS:
        try:
            ms=json.loads(urllib.request.urlopen(urllib.request.Request(u,method="GET"),timeout=3).read()).get("models") or []
            for m in ms:
                sz=float(m.get("size") or 0); sv=float(m.get("size_vram") or 0)
                if sz>0 and sz-sv>max(256*1048576.0,0.02*sz): out.add("%s on :%s (%.1f of %.1f GB on GPU)"%(m.get("name") or m.get("model"),u.split(":")[2].split("/")[0],sv/1e9,sz/1e9))
        except Exception: pass
    return out
def notify_now(name,lane,status,msg):
    """Immediate error ping while the job still runs (always sent)."""
    try:
        payload={"job":name,"lane":lane,"exit":None,"status":status,"running":True,"error":msg,"finished_at":None,"at":datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
        threading.Thread(target=_notify_send,args=(name,json.dumps(payload,separators=(",",":")).encode("utf-8")),daemon=True).start()
    except Exception: pass
def flag(name,lane,status,msg):
    """Record an error on a running job once per status; it is reported when the job ends."""
    with STATE:
        d=JERR.setdefault(name,{})
        if status in d: return False
        d[status]=msg
    rlog("ERROR %s %s: %s lane=%s"%(status.upper(),name,msg,lane))
    return True
def kmax(kind):
    return 1 if kind=="unknown" else GPU_MAX_WORKERS
def kstate(kind):
    """The num_workers record of <kind>, created with the defaults when missing."""
    with CTRL:
        k=WS["kinds"].get(kind); fresh=not isinstance(k,dict)
        if fresh: k={}; WS["kinds"][kind]=k
        k.setdefault("num_workers",1); k.setdefault("last_probe_at",0.0); k.setdefault("locked",False)
        k.setdefault("probing",False); k.setdefault("probe_until",0.0)
        try: n=int(k["num_workers"])
        except Exception: n=1
        k["num_workers"]=max(1,min(kmax(kind),n))
        if fresh: save_wstate()
        return k
def gpu_running(kind=None):
    """[(job, record)] of running gpu jobs, oldest first, without jobs the runner is killing."""
    with STATE: items=[(k,dict(g)) for k,g in GJ.items() if k not in KILLREQ]
    if kind is not None: items=[x for x in items if x[1]["kind"]==kind]
    return sorted(items,key=lambda kg:(kg[1]["t0"],kg[0]))
def active_kind():
    r=gpu_running()
    return r[0][1]["kind"] if r else None
def util_avg(now):
    xs=[s["util"] for s in GPU_SAMPLES if s.get("util") is not None and s["t"]>now-UTIL_WINDOW_S]
    return ((sum(xs)/len(xs)) if xs else None),len(xs)
def overload_now():
    """Why the computer looks overloaded right now (no sustain needed), or None. Probes never start while this is set."""
    if SIG.get("swap_since") is not None: return "system RAM at %.0f%%"%(SIG.get("ram_load") or 0)
    cap=host_cap_reason("gpu")
    if cap: return cap
    if SHARED_MB>0 and SIG.get("shared_mb",0)>SHARED_MB: return "%.0f MB shared GPU memory in use by gpu jobs"%SIG["shared_mb"]
    if SIG.get("ol_new"): return "Ollama spilled: "+"; ".join(SIG["ol_new"])
    return None
def probe_ok(kind,k,n,now):
    """(True, note) when the active kind may probe num_workers + 1 now, else (False, why not)."""
    if k["num_workers"]>=kmax(kind): return False,("an unknown kind runs one job at a time" if kind=="unknown" else "at the ceiling of %d workers"%kmax(kind))
    if k.get("locked") and k["num_workers"]>=int(k.get("locked_workers") or k["num_workers"]): return False,"ceiling locked at %d since %s%s"%(k["num_workers"],time.strftime("%H:%M:%S",time.localtime(float(k.get("locked_at") or 0))),
        lock_wait_note(k))
    if k.get("pending_workers") not in (None,""): return False,"waiting to apply pending num_workers %s after in-flight asks finish"%k.get("pending_workers")
    if k.get("probing"): return False,"probe window open for %.0fs more"%max(0.0,float(k.get("probe_until") or 0)-now)
    lp_=float(k.get("last_probe_at") or 0)
    if lp_ and now-lp_<PROBE_COOLDOWN_S: return False,"next probe in %.0fs (fixed cooldown %gs)"%(PROBE_COOLDOWN_S-(now-lp_),PROBE_COOLDOWN_S)
    if now<SIG.get("settle_until",0.0): return False,"settling after an overload kill"
    ov=overload_now()
    if ov: return False,"overloaded: "+ov
    if now-CHANGED.get(kind,0.0)<UTIL_WINDOW_S: return False,"waiting %gs after the last start or kill before reading GPU use"%UTIL_WINDOW_S
    u,c=util_avg(now)
    if c<UTIL_MIN_SAMPLES: return False,"GPU use unreadable (%d samples in %gs)"%(c,UTIL_WINDOW_S)
    if u>=UTIL_FULL: return False,"GPU use %.0f%% over %gs is full (>= %g%%)"%(u,UTIL_WINDOW_S,UTIL_FULL)
    return True,"GPU use %.0f%% over %gs"%(u,UTIL_WINDOW_S)
def clear_trim(k):
    for f in ("trimmed_from","trimmed_at","trim_locked","trim_locked_at","trim_idle_since"): k.pop(f,None)
SAT_FROM={}   # kind -> start of the current saturation window (after a trim, a start or a kill)
def sat_avg(kind,now):
    t0=max(now-SAT_WINDOW_S,SAT_FROM.get(kind,0.0),CHANGED.get(kind,0.0))
    xs=[s for s in GPU_SAMPLES if s.get("util") is not None and s["t"]>t0]
    full=t0<=now-SAT_WINDOW_S+SAMPLE_S and bool(xs) and min(x["t"] for x in xs)<=now-SAT_WINDOW_S+2*SAMPLE_S
    return ((sum(x["util"] for x in xs)/len(xs)) if xs else None),len(xs),full
def trim_tick(now=None):
    """v6.0.2: passively lower num_workers by 1 when the GPU stays saturated. Never kills. Never raises."""
    now=time.time() if now is None else now
    try:
        kind=active_kind()
        if kind is None or kind=="unknown": return None
        logs=[]
        with CTRL:
            k=kstate(kind); nw=k["num_workers"]
            if nw<=1 or len(gpu_running(kind))!=nw: return None
            if k.get("pending_workers") not in (None,""): return None
            if k.get("probing") and now<float(k.get("probe_until") or 0): return None
            if k.get("trim_locked"): return None
            if now-CHANGED.get(kind,0.0)<SAT_WINDOW_S or now-SAT_FROM.get(kind,0.0)<SAT_WINDOW_S: return None
            if overload_now(): return None
            u,c,full=sat_avg(kind,now)
            if not full or c<max(UTIL_MIN_SAMPLES,int(SAT_WINDOW_S/SAMPLE_S/2)) or u is None or u<SAT_UTIL: return None
            if ollama_kind_uses_server(kind) and ollama_asks_in_flight(kind):
                k["pending_workers"]=nw-1; k["trimmed_from"]=nw; k["trimmed_at"]=now; SAT_FROM[kind]=now
                save_wstate()
                logs.append("GPU SATURATION TRIM kind=%s: GPU use %.0f%% over %gs (>= %g%%) with %d workers; pending num_workers %d -> %d after in-flight asks finish, live slots stay, no job killed lane=gpu"%(kind,u,SAT_WINDOW_S,SAT_UTIL,nw,nw,nw-1))
            else:
                k["num_workers"]=nw-1; k["trimmed_from"]=nw; k["trimmed_at"]=now; SAT_FROM[kind]=now
                save_wstate()
                logs.append("GPU SATURATION TRIM kind=%s: GPU use %.0f%% over %gs (>= %g%%) with %d workers; num_workers %d -> %d, no job killed: the next worker that ends is not replaced lane=gpu"%(kind,u,SAT_WINDOW_S,SAT_UTIL,nw,nw,nw-1))
        for l in logs: rlog(l)
        if not (ollama_kind_uses_server(kind) and ollama_asks_in_flight(kind)):
            ollama_after_count_change(kind,now)
        return kind
    except Exception as e:
        try: rlog("gpu saturation trim failed: %s"%type(e).__name__)
        except Exception: pass
        return None
def probe_tick(now=None):
    """Close probe windows that ended with no overload: keep the higher count."""
    now=time.time() if now is None else now; done=[]
    with CTRL:
        for kind,k in WS["kinds"].items():
            if isinstance(k,dict) and k.get("probing") and now>=float(k.get("probe_until") or 0):
                k["probing"]=False; k["probe_until"]=0.0; done.append((kind,k["num_workers"]))
        if done: save_wstate()
    for kind,n in done: rlog("GPU PROBE OK kind=%s: no overload in the %gs window; num_workers stays %d lane=gpu"%(kind,PROBE_WINDOW_S,n))
LAST_UNLOCK_CHECK=[0.0]
def queued_gpu_kinds():
    """Kinds of the gpu-lane jobs waiting in the inbox."""
    out=set()
    try: names=[f for f in os.listdir(INBOX) if f.lower().endswith((".py",".ps1"))]
    except Exception: return out
    for f in names:
        pth=os.path.join(INBOX,f)
        try:
            if header(pth)[1]!="gpu": continue
            out.add(job_kind_cached(pth)[0])
        except Exception: pass
    return out
def is_vision_kind(kind):
    """True when the kind key is a vision job kind (vision, vision:..., vision-load:...)."""
    return str(kind or "").startswith("vision")
def vision_shared_mb():
    """Shared GPU memory MB held by running vision jobs and the processes they started. 0 when none run. None when unreadable."""
    with STATE: names=[n for n,g in GJ.items() if is_vision_kind(g.get("kind"))]
    if not names: return 0.0
    sh=shared_gpu_by_pid() if SHARED_MB>0 else None
    if sh is None: return None
    try: parents=process_parents()
    except Exception: parents={}
    tot=0.0
    for k in names:
        tree=job_tree(k,parents)
        tot+=sum(v for p,v in sh.items() if p in tree)
    return tot
def lock_wait_note(k):
    """Parenthetical unlock hint for a locked kind, used in GPU WAIT lines."""
    if k.get("locked_reason")=="shared_spill":
        return " (shared-memory lock; unlocks when vision jobs stay at or under %.0f MB shared GPU memory for %gs, or after %gs idle or %gs locked)"%(SHARED_MB,SHARED_S,UNLOCK_IDLE_S,UNLOCK_AFTER_S)
    if k.get("locked_free_vram_mb") is not None:
        return " (free VRAM then %.0f MB; unlocks at %.0f MB more, or after %gs idle or %gs locked)"%(float(k["locked_free_vram_mb"]),UNLOCK_JUMP_MB,UNLOCK_IDLE_S,UNLOCK_AFTER_S)
    return " (free VRAM was unreadable; unlocks after %gs idle or %gs locked)"%(UNLOCK_IDLE_S,UNLOCK_AFTER_S)
def unlock_tick(now=None,force=False):
    """v6.0.5: unlock a shared-memory lock when vision jobs stay at or under 512 MB shared GPU memory for 16 s; unlock other locks on a free-VRAM jump. Every lock still unlocks after UNLOCK_IDLE_S idle or UNLOCK_AFTER_S after the lock. Never raises."""
    now=time.time() if now is None else now
    if not force and now-LAST_UNLOCK_CHECK[0]<UNLOCK_CHECK_S: return
    LAST_UNLOCK_CHECK[0]=now
    try:
        with CTRL: locked=[kd for kd,k in WS["kinds"].items() if isinstance(k,dict) and (k.get("locked") or k.get("trim_locked"))]
        if not locked: return
        busy=set(g["kind"] for _,g in gpu_running())|queued_gpu_kinds()
        with STATE: busy|=set(g["kind"] for g in GJ.values())
        smp=gpu_sample(); free=(smp or {}).get("free"); logs=[]
        shared_lock=False
        with CTRL:
            shared_lock=any(isinstance(WS["kinds"].get(kd),dict) and WS["kinds"][kd].get("locked") and WS["kinds"][kd].get("locked_reason")=="shared_spill" for kd in locked)
        vshare=vision_shared_mb() if shared_lock else None
        with CTRL:
            changed=False
            for kd in locked:
                k=WS["kinds"].get(kd)
                if not isinstance(k,dict): continue
                if k.get("locked") and k.get("locked_reason")=="cpu":
                    for f in ("locked_at","locked_free_vram_mb","locked_free_pending","locked_workers","idle_since","locked_reason","shared_ok_since"): k.pop(f,None)
                    k["locked"]=False; changed=True
                    logs.append("GPU UNLOCK kind=%s: CPU cap no longer locks gpu workers; num_workers %d may probe up again lane=gpu"%(kd,k["num_workers"]))
                    continue
                if k.get("trim_locked"):
                    if kd in busy: k.pop("trim_idle_since",None)
                    elif k.get("trim_idle_since") is None: k["trim_idle_since"]=now; changed=True
                    tw=None
                    if k.get("trim_idle_since") is not None and now-float(k["trim_idle_since"])>=UNLOCK_IDLE_S: tw="idle for %.0f min"%((now-float(k["trim_idle_since"]))/60.0)
                    elif UNLOCK_AFTER_S>0 and now-float(k.get("trim_locked_at") or now)>=UNLOCK_AFTER_S: tw="trim locked %.0f min ago (time limit %gs)"%((now-float(k.get("trim_locked_at") or now))/60.0,UNLOCK_AFTER_S)
                    if tw:
                        clear_trim(k); changed=True
                        logs.append("GPU TRIM UNLOCK kind=%s: %s; saturation trims at num_workers %d are allowed again lane=gpu"%(kd,tw,k["num_workers"]))
                if not k.get("locked"): continue
                if kd in busy: k.pop("idle_since",None)
                elif k.get("idle_since") is None: k["idle_since"]=now; changed=True
                why=None
                if k.get("locked_reason")=="shared_spill":
                    if vshare is None:
                        if k.get("shared_ok_since") is not None: k.pop("shared_ok_since",None); changed=True
                    elif vshare<=SHARED_MB:
                        if k.get("shared_ok_since") is None: k["shared_ok_since"]=now; changed=True
                        elif now-float(k["shared_ok_since"])>=SHARED_S:
                            why="vision jobs held %.0f MB shared GPU memory for %gs (at or under %.0f MB)"%(vshare,SHARED_S,SHARED_MB)
                    elif k.get("shared_ok_since") is not None:
                        k.pop("shared_ok_since",None); changed=True
                else:
                    base=k.get("locked_free_vram_mb")
                    if base is None and free is not None and k.get("locked_free_pending"):
                        k["locked_free_vram_mb"]=float(free); k.pop("locked_free_pending",None); changed=True
                    elif base is not None and free is not None and float(free)>=float(base)+UNLOCK_JUMP_MB:
                        why="free VRAM rose from %.0f to %.0f MB"%(float(base),float(free))
                if why is None and k.get("idle_since") is not None and now-float(k["idle_since"])>=UNLOCK_IDLE_S:
                    why="idle (no running or queued jobs) for %.0f min"%((now-float(k["idle_since"]))/60.0)
                if why is None and UNLOCK_AFTER_S>0 and now-float(k.get("locked_at") or now)>=UNLOCK_AFTER_S:
                    why="locked %.0f min ago (time limit %gs)"%((now-float(k.get("locked_at") or now))/60.0,UNLOCK_AFTER_S)
                if why:
                    for f in ("locked_at","locked_free_vram_mb","locked_free_pending","locked_workers","idle_since","locked_reason","shared_ok_since"): k.pop(f,None)
                    k["locked"]=False; changed=True
                    logs.append("GPU UNLOCK kind=%s: %s; num_workers %d may probe up again lane=gpu"%(kd,why,k["num_workers"]))
            if changed: save_wstate()
        for l in logs: rlog(l)
    except Exception as e:
        try: rlog("gpu unlock check failed: %s"%type(e).__name__)
        except Exception: pass
KINDCACHE={}  # job path -> ((mtime_ns, size), time, job_kind result), so a waiting job is not re-read every pass
ACTIVE={"kind":None}   # the gpu kind admitted last; it stays active while its queued jobs wait
def job_kind_cached(path):
    try: st=os.stat(path); ck=(st.st_mtime_ns,st.st_size)
    except Exception: return job_kind(path)
    c=KINDCACHE.get(path); now=time.time()
    if c and c[0]==ck and now-c[1]<300: return c[2]
    if len(KINDCACHE)>500: KINDCACHE.clear()
    res=job_kind(path); KINDCACHE[path]=(ck,now,res); return res
def sticky_waiting(kind):
    """True while a queued gpu job of <kind> is ready to start: not waiting on a runner-after job that is queued or running."""
    try: names=[f for f in os.listdir(INBOX) if f.lower().endswith((".py",".ps1"))]
    except Exception: return False
    with STATE: busy=set(jbase(k) for k in RUN)
    queued=set(jbase(f) for f in names)
    for f in names:
        pth=os.path.join(INBOX,f)
        try: h=header(pth)
        except Exception: continue
        if h[1]!="gpu": continue
        if h[4] and (jbase(h[4]) in busy or jbase(h[4]) in queued): continue
        if job_kind_cached(pth)[0]==kind: return True
    return False
def gpu_admit(name,src,lp,vram,goose,now=None):
    """(ok, category, message, (kind, source, uses_ollama)) for a queued gpu-lane job."""
    kind,ksrc,ol=job_kind_cached(src)
    info=(kind,ksrc,ol); tag="kind=%s(%s)"%(kind,ksrc)
    now=time.time() if now is None else now
    cap=host_cap_reason("gpu")
    if cap and not is_pause_gaming_hold(name): return False,"full","%s: waiting; %s (cap RAM %g%%)"%(tag,cap,SWAP_LOAD),info
    probe_tick(now); unlock_tick(now)
    if job_uses_ollama(kind,ol) and not ollama_asks_in_flight(kind):
        ollama_apply_pending(kind,now)
    pending=ollama_pending_workers(kind) if job_uses_ollama(kind,ol) else None
    if pending is not None and ollama_asks_in_flight(kind):
        have=OL.live_slots() if OL.port_up() else None
        return False,"ollama","kind=%s(%s): waiting; live slots stay %s until in-flight asks finish, then num_workers becomes %d"%(kind,ksrc,have,pending),info
    with CTRL:
        act=active_kind()
        if act is not None and act!=kind: return False,"kind","%s: waiting; gpu kind %s is active (one gpu kind at a time)"%(tag,act),info
        last=ACTIVE["kind"]
        if act is None and last and last!=kind and sticky_waiting(last):
            return False,"kind","%s: waiting; gpu kind %s is active while its queued jobs wait (one gpu kind at a time)"%(tag,last),info
        k=kstate(kind); n=len(gpu_running(kind))
        if n<k["num_workers"]:
            cat="fit"; msg="%s: %d of num_workers %d running"%(tag,n,k["num_workers"])
        else:
            ok,why=probe_ok(kind,k,n,now)
            if not ok: return False,"full","%s: %d of num_workers %d running; no probe: %s"%(tag,n,k["num_workers"],why),info
            if (job_uses_ollama(kind,ol) or ollama_kind_uses_server(kind)) and n>0:
                k["pending_workers"]=k["num_workers"]+1; k["last_probe_at"]=now
                save_wstate()
                return False,"ollama","%s: waiting; live slots stay %s until in-flight asks finish, then num_workers becomes %d"%(tag,OL.live_slots() if OL.port_up() else k["num_workers"],k["pending_workers"]),info
            k["num_workers"]+=1; k["probing"]=True; k["probe_until"]=now+PROBE_WINDOW_S; k["last_probe_at"]=now
            extra=""
            tf=k.get("trimmed_from")
            if tf is not None and k["num_workers"]==int(tf):
                k["trim_locked"]=True; k["trim_locked_at"]=now; k.pop("trim_idle_since",None)
                extra="; back at the count trimmed for GPU saturation, so saturation trims at %d are off until the trim lock clears"%k["num_workers"]
            elif tf is not None and k["num_workers"]>int(tf): clear_trim(k)
            if k.get("locked"): extra+="; VRAM ceiling %d"%int(k.get("locked_workers") or k["num_workers"])
            save_wstate()
            cat="probe"; msg="%s: PROBE num_workers %d -> %d (%s); probe window %gs%s"%(tag,n,k["num_workers"],why,PROBE_WINDOW_S,extra)
        ACTIVE["kind"]=kind
        if act is None:
            SIG["ol_base"]=set(x for x in ollama_spills() if " on :11434 " in x); SIG["ol_new"]=None; SIG["ol_t"]=0.0
        probed=(cat=="probe"); old_n=n
    if goose!="owner":
        vm=vram_mb()
        if vm is not None and vm[0]<vram*1024.0<=vm[1]: goose_preempt(name,lp,vram*1024.0,vm)
    if cat=="probe": rlog("GPU PROBE %s %s lane=gpu"%(name,msg))
    ok_ol,why_ol=ollama_prepare_admit(name,src,kind,ol,now)
    if not ok_ol:
        if probed:
            with CTRL:
                k=kstate(kind); k["num_workers"]=max(1,old_n); k["probing"]=False; k["probe_until"]=0.0
                k["locked"]=True; k["locked_at"]=now; k["locked_reason"]="spill"; k["locked_workers"]=k["num_workers"]
                save_wstate()
            ollama_prepare_admit(name,src,kind,ol,now)
        return False,"ollama","%s: waiting; %s"%(tag,why_ol),info
    if why_ol: msg=msg+"; "+why_ol
    return True,cat,msg,info
def overload(status,msg,now=None,kind=None,gone=None):
    """React to an overload signal on the active gpu kind (or <kind>). gone: a job of the kind that already ended (OOM crash).
    Kills the newest running job of the kind when 2 or more run; at one job it only warns. Returns the job it kills, or None."""
    now=time.time() if now is None else now
    with CTRL:
        if now<SIG.get("settle_until",0.0): return None
        run=gpu_running()
        kind=kind or (run[0][1]["kind"] if run else None)
        if kind is None: return None
        run=[x for x in run if x[1]["kind"]==kind]
        k=kstate(kind); old=k["num_workers"]; was_probe=bool(k.get("probing")); victim=None
        if gone: left=len(run)
        elif len(run)>1:
            cand=[x for x in run if not is_pause_gaming_hold(x[0])]
            if cand:
                victim=cand[-1][0]; left=len(run)-1
                with STATE: KILLREQ[victim]="overload %s, newest of %d running %s workers"%(status,len(run),kind)
            else: left=len(run)
        else: left=len(run)
        floor=(victim is None and not gone) or (gone and left==0)
        new_want=max(1,min(old,left))
        with STATE: ollama_busy=any(g.get("kind")==kind and g.get("ollama") for g in GJ.values())
        if ollama_busy:
            k["pending_workers"]=new_want
        else:
            k["num_workers"]=new_want
        k["probing"]=False; k["probe_until"]=0.0
        if not k.get("locked"):
            smp=gpu_sample(); k["locked"]=True; k["locked_at"]=now; k.pop("idle_since",None); k.pop("shared_ok_since",None)
            k["locked_reason"]=status
            k["locked_free_vram_mb"]=(float(smp["free"]) if smp else None)
            if smp is None: k["locked_free_pending"]=True
            else: k.pop("locked_free_pending",None)
        k["locked_workers"]=int(k.get("pending_workers") or k["num_workers"])
        clear_trim(k)
        lk=k.get("locked_free_vram_mb")
        if victim or gone:
            CHANGED[kind]=now; SIG["settle_until"]=now+SETTLE_S; SIG["swap_since"]=None; SIG["cpu_since"]=None; SIG["shared_since"]=None
        save_wstate()
        new=int(k.get("pending_workers") or k["num_workers"])
        warn=floor and now-FLOORLOG.get(kind,-1e18)>=FLOOR_WARN_S
        if warn: FLOORLOG[kind]=now
        count_changed=(new!=old)
    note="%s; num_workers %d -> %d; ceiling locked%s%s"%(msg,old,new,(" at %.0f MB free VRAM"%lk) if lk is not None else "", " (probe failed)" if was_probe else "")
    if victim:
        rlog("GPU OVERLOAD %s kind=%s: %s; killing the newest worker %s and requeueing it lane=gpu"%(status,kind,note,victim))
        job_log_line(victim,"RUNNER OVERLOAD (%s): %s; this job is the newest worker, so the runner kills it and requeues it"%(status,note))
    elif gone and not floor:
        rlog("GPU OVERLOAD %s kind=%s: %s crashed; %s lane=gpu"%(status,kind,gone,note))
    elif warn:
        who=gone or (run[0][0] if run else "?")
        fm="GPU OVERLOAD AT FLOOR kind=%s: one worker (%s) and still overloaded: %s. Not killing it; it runs to the end. Check whether the model or one job alone is too big for the card or RAM (for an Ollama model: its num_ctx or OLLAMA_NUM_PARALLEL)."%(kind,who,msg)
        rlog(fm+" lane=gpu"); job_log_line(who,fm)
        notify_now(who,"gpu","overload_floor",fm)
    if count_changed or status=="spill":
        ollama_after_count_change(kind,now)
    return victim
def gj_start(name,info):
    kind,ksrc,ol=info
    now=time.time()
    g={"kind":kind,"src":ksrc,"ollama":ol,"t0":now,"prespill":(ollama_spills() if ol else set())}
    with STATE: GJ[name]=g
    with CTRL: CHANGED[kind]=now
    return g
def requeue_take(name):
    """Count one more requeue of <name>; False when it was requeued REQUEUE_MAX times already."""
    with CTRL:
        n=int(WS["requeues"].get(name,0) or 0)
        if n>=REQUEUE_MAX: return False
        WS["requeues"][name]=n+1; save_wstate(); return True
def requeue_clear(name):
    with CTRL:
        if WS["requeues"].pop(name,None) is not None: save_wstate()
def job_log_line(name,text):
    try:
        with open(os.path.join(LOGS,os.path.splitext(name)[0]+".log"),"a",encoding="utf-8") as lf:
            lf.write(time.strftime("%H:%M:%S ")+text+"\n")
    except Exception: pass
def prespill_warn(name,g):
    """A spilled Ollama model is not a safe baseline. Admission already refused or refitted; this only logs if one slipped through."""
    try:
        if not g.get("ollama"): return
        pre=sorted(x for x in (g.get("prespill") or ()) if " on :11434 " in x)
        if not pre: return
        msg="Ollama model still spilled at start after the Ollama runner fit: %s"%"; ".join(pre)
        rlog("ERROR (runner): %s: %s lane=gpu"%(name,msg))
        job_log_line(name,"ERROR (runner): "+msg)
    except Exception: pass
def shared_gpu_by_pid():
    """{pid: shared GPU memory MB} from the Windows counter GPU Process Memory\\Shared Usage; None when unavailable."""
    fake=os.environ.get("RUNNER_FAKE_SHARED_FILE")
    if fake:
        try: return dict((int(k),float(v)) for k,v in json.load(open(fake)).items())
        except Exception: return None
    if not IS_NT: return None
    try:
        from ctypes import wintypes
        pdh=ctypes.windll.pdh
        class PDH_FMT_COUNTERVALUE(ctypes.Structure):
            _fields_=[("CStatus",wintypes.DWORD),("largeValue",ctypes.c_longlong)]
        class ITEM(ctypes.Structure):
            _fields_=[("szName",wintypes.LPWSTR),("FmtValue",PDH_FMT_COUNTERVALUE)]
        q=ctypes.c_void_p(); c=ctypes.c_void_p()
        if pdh.PdhOpenQueryW(None,0,ctypes.byref(q))!=0: return None
        try:
            if pdh.PdhAddEnglishCounterW(q,r"\GPU Process Memory(*)\Shared Usage",0,ctypes.byref(c))!=0: return None
            if pdh.PdhCollectQueryData(q)!=0: return None
            size=wintypes.DWORD(0); count=wintypes.DWORD(0)
            pdh.PdhGetFormattedCounterArrayW(c,0x00000400,ctypes.byref(size),ctypes.byref(count),None)
            if size.value==0: return {}
            buf=ctypes.create_string_buffer(size.value)
            if pdh.PdhGetFormattedCounterArrayW(c,0x00000400,ctypes.byref(size),ctypes.byref(count),buf)!=0: return None
            items=ctypes.cast(buf,ctypes.POINTER(ITEM))
            out={}
            for i in range(count.value):
                mm=re.match(r"pid_(\d+)_",items[i].szName or "")
                if mm and items[i].FmtValue.CStatus in (0,1):
                    pid=int(mm.group(1)); out[pid]=out.get(pid,0.0)+items[i].FmtValue.largeValue/1048576.0
            return out
        finally:
            pdh.PdhCloseQuery(q)
    except Exception:
        return None
def job_tree(name,parents):
    with STATE: root=RPID.get(name)
    if not root: return set()
    kids={}
    for ch,pp in parents.items(): kids.setdefault(pp,[]).append(ch)
    seen={root}; todo=[root]
    while todo:
        for ch in kids.get(todo.pop(),[]):
            if ch not in seen: seen.add(ch); todo.append(ch)
    return seen
def process_parents():
    """{pid: parent pid} for all processes."""
    out={}
    if IS_NT:
        class PE(ctypes.Structure):
            _fields_=[("dwSize",ctypes.c_ulong),("cntUsage",ctypes.c_ulong),("th32ProcessID",ctypes.c_ulong),("th32DefaultHeapID",ctypes.c_size_t),
                      ("th32ModuleID",ctypes.c_ulong),("cntThreads",ctypes.c_ulong),("th32ParentProcessID",ctypes.c_ulong),("pcPriClassBase",ctypes.c_long),
                      ("dwFlags",ctypes.c_ulong),("szExeFile",ctypes.c_wchar*260)]
        k32=ctypes.windll.kernel32; k32.CreateToolhelp32Snapshot.restype=ctypes.c_void_p
        h=k32.CreateToolhelp32Snapshot(2,0)
        if not h or h==ctypes.c_void_p(-1).value: return out
        try:
            e=PE(); e.dwSize=ctypes.sizeof(PE); ok=k32.Process32FirstW(ctypes.c_void_p(h),ctypes.byref(e))
            while ok:
                out[int(e.th32ProcessID)]=int(e.th32ParentProcessID); ok=k32.Process32NextW(ctypes.c_void_p(h),ctypes.byref(e))
        finally: k32.CloseHandle(ctypes.c_void_p(h))
    else:
        for d in os.listdir("/proc"):
            if d.isdigit():
                try: out[int(d)]=int(open("/proc/%s/stat"%d).read().rsplit(")",1)[1].split()[1])
                except Exception: pass
    return out
def host_sample(now):
    """Sample CPU and RAM into SIG. Returns an overload event when either stayed at or over the cap for SWAP_S."""
    m=mem_status(); c=cpu_status()
    if m:
        SIG["ram_load"]=m["load"]
        if m["load"]>=SWAP_LOAD:
            if SIG["swap_since"] is None: SIG["swap_since"]=now
        else: SIG["swap_since"]=None
    if c is not None:
        SIG["cpu_load"]=c
        if c>=CPU_LOAD:
            if SIG.get("cpu_since") is None: SIG["cpu_since"]=now
        else: SIG["cpu_since"]=None
    if SIG["swap_since"] is not None and now-SIG["swap_since"]>=SWAP_S:
        return ("swap","system RAM at %.0f%% for %gs+ (Windows is swapping)"%(SIG.get("ram_load") or 0,SWAP_S))
    if SIG.get("cpu_since") is not None and now-SIG["cpu_since"]>=SWAP_S:
        return ("cpu","CPU at %.0f%% for %gs+"%(SIG.get("cpu_load") or 0,SWAP_S))
    return None
def host_cap_kill(status,msg,now):
    """Kill the newest running job after a sustained CPU or RAM cap. Gpu jobs go through overload() on RAM only. A pause_gaming hold is not killed."""
    if gpu_running() and status!="cpu": return overload(status,msg,now)
    if now<SIG.get("settle_until",0.0): return None
    with STATE:
        names=[n for n,ln in RUN.items() if not is_pause_gaming_hold(n) and not (status=="cpu" and ln=="gpu")]
        if not names: return None
        victim=names[-1]
        if victim in KILLREQ: return None
        KILLREQ[victim]=msg
        lane=RUN.get(victim)
    SIG["settle_until"]=now+SETTLE_S; SIG["swap_since"]=None; SIG["cpu_since"]=None
    rlog("HOST CAP %s: %s; killing the newest running job %s lane=%s"%(status,msg,victim,lane))
    job_log_line(victim,"RUNNER HOST CAP (%s): %s; this job is the newest running job, so the runner kills it"%(status,msg))
    return victim
def gpu_tick(now=None):
    """One monitor step: sample GPU use, RAM, CPU, shared GPU memory, Ollama spills and job output, then react to overload."""
    now=time.time() if now is None else now
    with STATE: names=sorted(GJ.keys()); lanes=dict(RUN)
    host_ev=host_sample(now)
    if not names:
        SIG.update(shared_since=None,shared_mb=0.0,shared_per={},ol_new=None)
        victim=host_cap_kill(host_ev[0],host_ev[1],now) if host_ev else None
        if not host_ev:
            with STATE: idle=not RUN
            if idle: SIG.update(swap_since=None,cpu_since=None)
        ollama_apply_pending_idle(now); probe_tick(now); unlock_tick(now); return victim
    if OLLAMA_HOLD["on"] and OLLAMA_HOLD.get("why") and "restarting" not in str(OLLAMA_HOLD.get("why")):
        kind=active_kind(); model=None
        if kind:
            for name,_g in gpu_running(kind):
                model=ollama_model_for(os.path.join(RUNNING,name),kind) or model
                if model: break
        if kind and model:
            with CTRL: want=kstate(kind)["num_workers"]
            ok,fitted,msg=ollama_apply_fit(kind,model,max(1,want),now)
            if ok:
                OLLAMA_HOLD["on"]=False; OLLAMA_HOLD["why"]=""
                rlog("OLLAMA HOLD cleared kind=%s: %s lane=gpu"%(kind,msg))
    s=gpu_sample()
    if s:
        s=dict(s); s["t"]=now; GPU_SAMPLES.append(s)
        GPU_SAMPLES[:]=[x for x in GPU_SAMPLES if x["t"]>now-max(60.0,UTIL_WINDOW_S*2,SAT_WINDOW_S+4.0)]
    sh=shared_gpu_by_pid() if SHARED_MB>0 else None
    if sh is None:
        SIG["shared_mb"]=0.0; SIG["shared_per"]={}; SIG["shared_since"]=None
        if SHARED_MB>0 and not SHARED_LOGGED[0]: SHARED_LOGGED[0]=True; rlog("shared GPU memory check skipped: counter unavailable")
    else:
        try: parents=process_parents()
        except Exception: parents={}
        per={}
        for k in names:
            tree=job_tree(k,parents)
            per[k]=sum(v for p,v in sh.items() if p in tree)
        tot=sum(per.values()); SIG["shared_mb"]=tot; SIG["shared_per"]=per
        if tot>SHARED_MB:
            if SIG["shared_since"] is None: SIG["shared_since"]=now
        else: SIG["shared_since"]=None
    if now-SIG.get("ol_t",0.0)>=OL_EVERY_S:
        SIG["ol_t"]=now
        sp=set(x for x in ollama_spills() if " on :11434 " in x)
        ollama_active=any(job_uses_ollama(g.get("kind"),g.get("ollama")) for _,g in gpu_running())
        if ollama_active:
            SIG["ol_new"]=sorted(sp) or None   # already spilled is a signal for Ollama kinds
        else:
            new=sorted(sp-set(SIG.get("ol_base") or ()))
            SIG["ol_new"]=new or None
    oom=None
    for k in names:
        off=LOGOFF.get(k)
        if off is None: continue
        try:
            lp=os.path.join(LOGS,os.path.splitext(k)[0]+".log"); sz=os.path.getsize(lp)
            if sz>off:
                with open(lp,"rb") as f: f.seek(max(off,sz-2000000)); t=f.read().decode("utf-8","replace")
                LOGOFF[k]=sz
                mm=OOM_RE.search(t)
                if mm:
                    msg="out-of-memory text in its output: '%s'"%t[max(0,mm.start()-80):mm.end()+80].replace("\r"," ").replace("\n"," | ").strip()[:240]
                    flag(k,lanes.get(k,"gpu"),"oom",msg); oom=oom or (k,msg)
        except Exception: pass
    ev=None
    if host_ev and host_ev[0]=="cpu":
        host_cap_kill(host_ev[0],host_ev[1],now)
    elif host_ev:
        ev=host_ev
    elif SIG["shared_since"] is not None and now-SIG["shared_since"]>=SHARED_S:
        top=sorted(SIG["shared_per"].items(),key=lambda kv:-kv[1])
        ev=("shared_spill","GPU jobs spilling to shared memory (DRAM+CPU): %.0f MB shared GPU memory for %gs+ (%s)"%(SIG["shared_mb"],SHARED_S,", ".join("%s %.0f MB"%kv for kv in top if kv[1]>0)))
    elif SIG.get("ol_new"):
        ollama_active=any(job_uses_ollama(g.get("kind"),g.get("ollama")) for _,g in gpu_running())
        if ollama_active:
            kind=active_kind(); model=None
            for name,_g in gpu_running(kind):
                model=ollama_model_for(os.path.join(RUNNING,name),kind) or model
                if model: break
            spill_msg="Ollama spilled to CPU/RAM: %s"%"; ".join(SIG["ol_new"]); SIG["ol_new"]=None
            if model:
                with CTRL: want=kstate(kind)["num_workers"]
                ok,fitted,msg=ollama_apply_fit(kind,model,want,now)
                if ok:
                    rlog("OLLAMA REFIT kind=%s after spill: %s lane=gpu"%(kind,msg))
                    ollama_requeue_running(kind,"model spilled; reloaded fully onto the GPU at %d slots"%fitted)
                else:
                    OLLAMA_HOLD["on"]=True; OLLAMA_HOLD["why"]=msg
                    rlog("OLLAMA HOLD kind=%s: spilled and could not place the model fully on the GPU: %s lane=gpu"%(kind,msg))
                    for k in names: flag(k,lanes.get(k,"gpu"),"spill",spill_msg)
            ev=None
        else:
            ev=("spill","Ollama spilled to CPU/RAM: %s"%"; ".join(SIG["ol_new"]))
            SIG["ol_base"]=set(SIG.get("ol_base") or ())|set(SIG["ol_new"]); SIG["ol_new"]=None
    elif oom:
        ev=("oom","%s in %s"%(oom[1],oom[0]))
    victim=None
    if ev:
        if ev[0]!="oom":
            for k in names: flag(k,lanes.get(k,"gpu"),ev[0],ev[1])
        victim=overload(ev[0],ev[1],now)
    if not ev: trim_tick(now)
    ollama_apply_pending_idle(now)
    probe_tick(now); unlock_tick(now)
    return victim
def gpu_monitor():
    while True:
        try:
            time.sleep(SAMPLE_S); gpu_tick()
        except Exception:
            try: rlog("gpu monitor error "+traceback.format_exc().replace("\n"," | ")[-600:])
            except Exception: pass
def end_checks(name,lp,off0,code):
    """Merge errors flagged during the run with an OOM scan of this run's output and exit code."""
    with STATE: errs=dict(JERR.pop(name,{}))
    if "oom" not in errs:
        try:
            sz=os.path.getsize(lp)
            with open(lp,"rb") as f: f.seek(max(off0,sz-4000000)); t=f.read().decode("utf-8","replace")
            mm=OOM_RE.search(t)
            if mm: errs["oom"]="out-of-memory text in its output: '%s'"%t[max(0,mm.start()-80):mm.end()+80].replace("\r"," ").replace("\n"," | ").strip()[:240]
        except Exception: pass
        if "oom" not in errs and isinstance(code,int) and code in OOM_CODES: errs["oom"]="exit code %s is STATUS_NO_MEMORY"%code
    return errs
def try_reload():
    if not os.path.exists(NEXT): return
    try: py_compile.compile(NEXT,doraise=True)
    except Exception as e:
        rlog("reload: job_runner_next.py does not compile, ignored and renamed: %s"%e); os.replace(NEXT,NEXT+".bad"); return
    shutil.copyfile(SELF,PREV); os.replace(NEXT,SELF)
    nxt_ol=os.path.join(RS,"ollama_runner_next.py"); live_ol=os.path.join(RS,"ollama_runner.py")
    if os.path.exists(nxt_ol):
        try: py_compile.compile(nxt_ol,doraise=True); os.replace(nxt_ol,live_ol); rlog("reload: installed new ollama_runner.py")
        except Exception as e: rlog("reload: ollama_runner_next.py does not compile, ignored: %s"%e)
    rlog("reload: installed new job_runner.py; starting it with --handoff")
    exe=sys.executable
    if IS_NT and exe.lower().endswith("python.exe") and os.path.exists(exe[:-10]+"pythonw.exe"): exe=exe[:-10]+"pythonw.exe"
    subprocess.Popen([exe,SELF,"--handoff"],creationflags=CNW|NPG,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,cwd=RS,close_fds=True)
    for _ in range(40):
        time.sleep(1)
        if lockpid()!=str(os.getpid()): rlog("reload: new runner pid %s holds the lock; old %s exiting"%(lockpid(),os.getpid())); os._exit(0)
    rlog("reload: new runner did not take the lock in 40 s; restoring previous version and continuing")
    shutil.copyfile(PREV,SELF)
def run_job(name,run,lane,to):
    base=os.path.splitext(name)[0]; lp=os.path.join(LOGS,base+".log"); code=-1
    t0=time.time(); why=None; pref=notify_pref(run); errs={}; kind=None; requeue=False; rq_why=""; off0=0
    try:
        with open(lp,"a",encoding="utf-8",errors="replace") as lf:
            lf.write(time.strftime("%H:%M:%S ")+"=== runner %s start %s (timeout %s s) ===\n"%(VER,name,to or "none"))
            lf.write(time.strftime("%H:%M:%S ")+"runner lane: %s\n"%lane)
            with STATE: g0=GJ.get(name); JERR.pop(name,None)
            if g0: lf.write(time.strftime("%H:%M:%S ")+"runner gpu kind: %s (%s); %s\n"%(g0["kind"],g0["src"],ADMITMSG.pop(name,"")))
            lf.flush(); off0=os.path.getsize(lp); LOGOFF[name]=off0
            if name.lower().endswith(".py"): cmd=[PY,run]
            else: cmd=[PSH,"-NoProfile","-NonInteractive","-WindowStyle","Hidden","-ExecutionPolicy","Bypass","-File",run]
            try:
                kw={"creationflags":CNW} if IS_NT else {"start_new_session":True}
                p=subprocess.Popen(cmd,stdout=lf,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,cwd=JOBCWD,env=env,**kw)
                with STATE: RPID[name]=p.pid
                why=None
                while p.poll() is None:
                    time.sleep(1 if name in KILLREQ else 3)
                    if cancel_hit(name): why="cancel file"
                    elif to and time.time()-t0>to: why="timeout %d s"%to
                    else:
                        with STATE: kr=KILLREQ.get(name)
                        if kr: why=kr
                    if why:
                        rc,out=kill_tree(p.pid); lf.write(time.strftime("%H:%M:%S ")+"RUNNER KILLED job tree (%s): taskkill rc %s %s\n"%(why,rc,out)); lf.flush()
                        rlog("killed %s (%s) taskkill rc %s lane=%s"%(name,why,rc,lane))
                        try: p.wait(30)
                        except Exception: pass
                        break
                code=p.poll()
                if why: code="KILLED (%s) %s"%(why,code)
            except Exception: code=-1; lf.write("RUNNER ERROR %s\n"%traceback.format_exc())
            lf.flush(); LOGOFF.pop(name,None)
            errs=end_checks(name,lp,off0,code)
            with STATE: g=GJ.pop(name,None); killed=KILLREQ.pop(name,None)
            if lane=="gpu":
                kind=g["kind"] if g else job_kind(run)[0]
                if killed and why==killed:
                    requeue=True; rq_why="killed as the newest worker on an overload" if not str(killed).startswith("num_workers") and "slot" not in str(killed) and "Ollama" not in str(killed) else "requeued after an Ollama slot restart"
                elif "oom" in errs and code!=0 and not why:
                    overload("oom",errs["oom"],kind=kind,gone=name)
                    requeue=True; rq_why="crashed with an out-of-memory error"
                elif code==0: requeue_clear(name)
                if requeue and not requeue_take(name):
                    requeue=False
                    lf.write(time.strftime("%H:%M:%S ")+"ERROR (runner): %s, but not requeued: it was requeued %d times already (RUNNER_GPU_REQUEUE_MAX)\n"%(rq_why,REQUEUE_MAX))
                    rlog("not requeued %s: %s, requeue cap %d reached lane=%s"%(name,rq_why,REQUEUE_MAX,lane))
            for k in sorted(errs):
                lf.write(time.strftime("%H:%M:%S ")+"ERROR (runner): %s: %s\n"%(k.upper(),errs[k]))
            if requeue: lf.write(time.strftime("%H:%M:%S ")+"REQUEUED (runner): %s; it waits at the front of the inbox\n"%rq_why)
            lf.write(time.strftime("%H:%M:%S ")+"EXIT CODE %s\n"%code)
        dst=os.path.join(DONE,name)
        if os.path.exists(dst): os.remove(dst)
        shutil.move(run,dst)
        if requeue:
            iq=os.path.join(INBOX,name)
            if not os.path.exists(iq):
                shutil.copyfile(dst,iq); os.utime(iq,(t0-3600,t0-3600))
                rlog("requeued %s (%s) lane=%s"%(name,rq_why,lane))
            else: requeue=False
    except Exception: rlog("run_job error %s: %s"%(name,traceback.format_exc().replace("\n"," | ")))
    finally:
        rlog("done %s exit %s lane=%s"%(name,code,lane))
        if errs: rlog("job %s ended with runner errors: %s lane=%s"%(name,", ".join(sorted(errs)),lane))
        if requeue: rlog("notify %s: skipped, the job was requeued"%name)
        else: notify(name,lane,code,why,time.time()-t0,lp,pref,errs,kind)
        free_lock(name)
        with STATE: RUN.pop(name,None); RPID.pop(name,None); GOOSE_OWN.discard(name)
WAITLOG={}
ADMITMSG={}
def schedule():
    now=time.time()
    jobs=sorted([f for f in os.listdir(INBOX) if f.lower().endswith((".py",".ps1")) and now-os.path.getmtime(os.path.join(INBOX,f))>2],key=lambda f:os.path.getmtime(os.path.join(INBOX,f)))
    ahead=0
    for name in jobs:
        src=os.path.join(INBOX,name); run=os.path.join(RUNNING,name); base=os.path.splitext(name)[0]; lp=os.path.join(LOGS,base+".log")
        if not os.path.exists(src): continue
        if cancel_hit(name):
            dst=os.path.join(DONE,name)
            if os.path.exists(dst): os.remove(dst)
            shutil.move(src,dst)
            with open(lp,"a",encoding="utf-8") as lf: lf.write(time.strftime("%H:%M:%S ")+"CANCELLED before start (jobs\\cancel)\n")
            rlog("cancelled %s before start"%name); continue
        to,lane,vram,bad,after,lock,goose,heavy=header(src)
        if after:
            pb=jbase(after)
            with STATE: running_names=set(jbase(k) for k in RUN)
            queued=set(jbase(f) for f in os.listdir(INBOX) if f!=name and f.lower().endswith((".py",".ps1")))
            if pb==jbase(name): hold(name,src,lp,"it names itself in runner-after"); continue
            if pb in running_names or pb in queued:
                if WAITLOG.get(name+"|after",0)+300<now: WAITLOG[name+"|after"]=now; rlog("%s waiting for %s (runner-after) lane=%s"%(name,pb,lane))
                continue
            ex=last_exit(pb)
            if ex!="0":
                hold(name,src,lp,"%s %s"%(pb,("never ran" if ex is None else ("was cancelled" if ex=="cancelled" else "ended with exit %s"%ex)))); continue
            WAITLOG.pop(name+"|after",None)
        if bad and WAITLOG.get(name+"|bad") is None: WAITLOG[name+"|bad"]=1; rlog("%s: unknown runner-lane '%s', treating as exclusive"%(name,bad))
        with STATE: running=dict(RUN)
        if lock:
            ok,who=lock_free(lock)
            if not ok:
                ahead+=1
                if WAITLOG.get(name+"|lock",0)+60<now: WAITLOG[name+"|lock"]=now; rlog("%s waiting for lock %s held by %s lane=%s"%(name,lock,who,lane))
                continue
            WAITLOG.pop(name+"|lock",None)
        cap=host_cap_reason(lane)
        if cap and not is_pause_gaming_hold(name):
            ahead+=1
            if WAITLOG.get(name+"|cap",0)+60<now: WAITLOG[name+"|cap"]=now; rlog("%s waiting: %s (cap CPU %g%%, RAM %g%%) lane=%s"%(name,cap,CPU_LOAD,SWAP_LOAD,lane))
            continue
        WAITLOG.pop(name+"|cap",None)
        if lane=="exclusive":
            if running or ahead>0:
                if WAITLOG.get(name,0)+60<now: WAITLOG[name]=now; rlog("exclusive job %s waiting for %s"%(name,("running "+", ".join("%s[%s]"%(k,v) for k,v in running.items())) if running else "earlier queued jobs"))
                return
        else:
            if "exclusive" in running.values(): return
            if LANE_LIMITS[lane] is not None and sum(1 for v in running.values() if v==lane)>=LANE_LIMITS[lane]: ahead+=1; continue
            if goose!="owner" and (lane=="gpu" or (lane=="resolve" and heavy!="no")):
                why=goose_hold_reason(name)
                if why:
                    ahead+=1; t0=HOLD0.setdefault(name,now)
                    if now-t0>=GOOSE_MAX_HOLD:
                        msg="FAILED before start: held %.1f min for Goose (%s); the %g h cap is reached, so the job did not run. Run it again when Goose is done, or tag it '# runner-heavy: no' if it is light."%((now-t0)/60,why,GOOSE_MAX_HOLD/3600)
                        with open(lp,"a",encoding="utf-8") as lf: lf.write(time.strftime("%H:%M:%S ")+msg+"\n"+time.strftime("%H:%M:%S ")+"EXIT CODE 75\n")
                        dst=os.path.join(DONE,name)
                        if os.path.exists(dst): os.remove(dst)
                        shutil.move(src,dst); HOLD0.pop(name,None); WAITLOG.pop(name+"|goose",None)
                        rlog("failed %s: %s lane=%s"%(name,msg,lane)); continue
                    if name+"|goose" not in WAITLOG:
                        with open(lp,"a",encoding="utf-8") as lf: lf.write(time.strftime("%H:%M:%S ")+"HOLD (defer to Goose): %s; starts by itself when that ends (cap %g h)\n"%(why,GOOSE_MAX_HOLD/3600))
                    if WAITLOG.get(name+"|goose",0)+60<now: WAITLOG[name+"|goose"]=now; rlog("%s held for Goose: %s, held %.1f min (nothing unloaded) lane=%s"%(name,why,(now-t0)/60,lane))
                    continue
            if name in HOLD0:
                t0=HOLD0.pop(name); WAITLOG.pop(name+"|goose",None)
                with open(lp,"a",encoding="utf-8") as lf: lf.write(time.strftime("%H:%M:%S ")+"HOLD released: Goose is done; held %.1f min\n"%((now-t0)/60))
                rlog("%s released after %.1f min held for Goose lane=%s"%(name,(now-t0)/60,lane))
            if lane=="resolve" and heavy!="no" and goose!="owner":
                vm=vram_mb()
                if vm is not None and vm[0]<vram*1024.0<=vm[1]: goose_preempt(name,lp,vram*1024.0,vm)
            if lane=="gpu":
                kind0,ksrc0,ol0=job_kind_cached(src)
                if OLLAMA_HOLD["on"] and job_uses_ollama(kind0,ol0):
                    ahead+=1
                    if WAITLOG.get(name+"|ol",0)+15<now: WAITLOG[name+"|ol"]=now; rlog("GPU WAIT %s Ollama server restarting (%s) lane=gpu"%(name,OLLAMA_HOLD["why"]))
                    continue
                ok,cat,msg,ginfo=gpu_admit(name,src,lp,vram,goose)
                if not ok:
                    ahead+=1
                    lw=WAITLOG.get(name+"|gw",(0,""))
                    if lw[1]!=cat or lw[0]+60<now: WAITLOG[name+"|gw"]=(now,cat); rlog("GPU WAIT %s %s lane=gpu"%(name,msg))
                    continue
                WAITLOG.pop(name+"|gw",None)
                ADMITMSG[name]="GPU ADMIT "+msg
        if os.path.exists(run): os.remove(run)
        shutil.move(src,run)
        if lock: take_lock(lock,name)
        if lane=="gpu":
            gj_start(name,ginfo)
            rlog("GPU ADMIT %s %s lane=gpu"%(name,msg))
        with STATE:
            RUN[name]=lane
            if goose=="owner": GOOSE_OWN.add(name)
        extra=(" kind=%s"%ginfo[0] if lane=="gpu" else "")+((" lock=%s"%lock) if lock else "")+(" goose=owner" if goose=="owner" else "")
        rlog("start %s (timeout %s) lane=%s%s%s"%(name,to or "none",lane,extra,(" after=%s"%jbase(after)) if after else ""))
        log_handfix(name,run,lane)
        check_rule_script(name,run,lane)
        threading.Thread(target=run_job,args=(name,run,lane,to),daemon=False).start()
        WAITLOG.pop(name,None)
threading.Thread(target=gpu_monitor,daemon=True).start()
rlog("gpu lane %s: per-kind adaptive num_workers (start 1, ceiling %d, probe +1 when GPU use < %g%% over %gs and no overload, probe window %gs, fixed probe cooldown %gs; a shared-memory lock unlocks when vision jobs stay at or under %g MB shared GPU memory for %gs, or the kind is idle %gs, or %gs after the lock; other locks unlock when free VRAM rises %g MB, the kind is idle %gs, or %gs after the lock; overload = shared GPU memory > %g MB for %gs, RAM >= %g%% for %gs, a new Ollama spill on 11434, or CUDA OOM; kill newest and requeue, at most %d requeues per job); host cap RAM %g%% for every job, CPU %g%% for non-gpu jobs: gpu jobs ignore the CPU cap when starting, probing, and staying running; a pause_gaming hold starts and stays at either cap; state %s (%d kinds)"%(VER,GPU_MAX_WORKERS,UTIL_FULL,UTIL_WINDOW_S,PROBE_WINDOW_S,PROBE_COOLDOWN_S,SHARED_MB,SHARED_S,UNLOCK_IDLE_S,UNLOCK_AFTER_S,UNLOCK_JUMP_MB,UNLOCK_IDLE_S,UNLOCK_AFTER_S,SHARED_MB,SHARED_S,SWAP_LOAD,SWAP_S,REQUEUE_MAX,SWAP_LOAD,CPU_LOAD,WSTATE,len(WS["kinds"])))
last_hb=0
while True:
    try:
        if lockpid()!=str(os.getpid()): rlog("lock taken by another runner; exiting"); os._exit(0)
        now=time.time()
        if now-last_hb>=30:
            with STATE: r=dict(RUN)
            rlog("heartbeat"+((" (running %s)"%", ".join("%s [%s]"%(k,v) for k,v in r.items())) if r else "")); last_hb=now
        if os.path.exists(NEXT):
            with STATE: busy=any(v!="cpu" for v in RUN.values())
            if not busy: try_reload()
        else: schedule()
    except SystemExit: raise
    except Exception: rlog("loop error "+traceback.format_exc().replace("\n"," | "))
    time.sleep(3)
