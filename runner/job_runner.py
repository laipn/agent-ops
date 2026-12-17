# Hidden lane-based job runner v5.6.5.
# v5.6.5: SPILL WARNINGS (warning only: no kill, no blame, no reservation bump).
#    ALREADY-SPILLED OLLAMA MODEL: when an Ollama job starts and a model on the runner's Ollama (port 11434) is already spilled to
#    the CPU/RAM, the runner writes "WARNING (runner): Ollama model already spilled to CPU/RAM when job started: ..." to runner.log
#    and the job log, and notifies ("spill_warn"), once per job. A spill on the other Ollama (port 11435) does not warn.
#    SHARED GPU MEMORY: on Windows the monitor samples the "GPU Process Memory\Shared Usage" counter for each running gpu-lane
#    job's process tree, without a window (PDH through ctypes). If the tree holds more than RUNNER_SHARED_SPILL_MB (512) MB of shared
#    GPU memory for RUNNER_SHARED_SPILL_S (16) seconds, the runner writes "WARNING (runner): GPU job spilling to shared memory
#    (DRAM+CPU): <X> MB shared GPU memory for <16>s" to runner.log and the job log, and notifies ("shared_spill"), once per job.
#    0 disables the check. Without the counter, or off Windows, the check is skipped.
# v5.6.4: MEASUREMENT EXPIRY (replaces the whole-card overestimate ratio reset).
#    EXPIRY: a kind whose newest clean sample (after its reset marker) is older than RUNNER_MEASURE_MAX_AGE_S (86400, 24 h) is
#    treated as unmeasured; 0 disables the expiry.
# v5.6.5: the v5.6.4 blocked-on-VRAM reset is removed; only the 24 h measurement expiry remains.
# Design: expands the simple manual check of graphics memory before and after starting an application, where the difference is what it needs.
#    The runner automates that check. It records each job's peak rise over the card's level at the job's start, counts only clean runs
#    in which nothing else started or stopped, and resets estimates that drift too high.
# v5.6.3: ONE UNMEASURED JOB AT A TIME, BESIDE RUNNING JOBS.
#    ADMISSION: no new gpu-lane or resolve-lane job starts while an unmeasured gpu job runs, so at most one unmeasured job runs at a
#    time. An unmeasured job may itself start beside already-running measured jobs when the usual checks pass (busy gate, free memory
#    for its requested VRAM plus the margin, promised memory). A job requeued to run alone after an OOM still runs alone, as before.
#    MEASURE: whole-card sampling, unchanged. An unmeasured job's measurement is the card's peak rise over the card level at its
#    start. It counts as clean only if exit 0, no error, and no other gpu-lane or resolve-lane job started or finished during its run.
#    Measured jobs keep the earlier rule: a clean run is solo (no other gpu-lane or resolve-lane job at any time during the run).
#    OUTSIDE GPU PROCESSES: during an unmeasured run the monitor also watches for GPU work outside the runner. It snapshots the pids
#    using the GPU (nvidia-smi --query-compute-apps, plus the C and G processes nvidia-smi lists) at the start and re-checks every
#    sample. A new pid that is not in any runner job's process tree marks the run unclean ("outside GPU process <name/pid>"). Without
#    nvidia-smi the pid check is skipped and logged.
# --- v5.6.2 notes below ---
# v5.6.2: LOAD JOBS AND WORKER JOBS.
#    ROLE TAG: "# runner-role: load" or "# runner-role: worker" in a gpu-lane job's first 30 lines. The runner keys that job's stats and
#    reservation by "<kind>:<role>", so a load job and a worker job that share a # runner-kind tag never mix their measurements.
#    Any other role value is ignored and logged. Without the tag nothing changes.
#    OLD RECORDS: a kind's reservation (and the suspect spread check) uses each record's vram_delta_mb, the job's own peak increase,
#    when the record has it, and vram_mb otherwise. Records written before v5.6.1 stored the loaded Ollama model size inside vram_mb,
#    so this drops that addition from old records at once.
#    WORKER EXIT CODE: a worker job that finds its model not loaded exits with code 75 and does nothing else. Only exit-0 runs are
#    clean measurements (gj_end: use = solo and exit 0 and no error), so such a run is recorded but never used, and the finish
#    notification reports it as failed. The submitter then runs the load job again and resubmits the failed worker jobs.
#    MODEL IN THE KEY: the stats key of a gpu-lane job becomes "<kind tag>[:<role>]@<model12>". For an Ollama job, model12 is the first
#    12 hex of the model's digest from Ollama GET /api/tags (read only, no load). The model name comes from "# runner-model: <name>" in
#    the first 30 lines, else from exactly one distinct "model": "..." literal in the script. When Ollama is unreachable or the model is
#    not listed, model12 is the model name, and runner.log says so. A job with "# runner-model-file: <path>" (whisper or demucs weights)
#    uses the first 12 hex of that file's sha256, cached by path, size and mtime. Other jobs keep their key. A new key starts unmeasured,
#    so its first run is alone. Settings that change memory use stay in the kind tag itself, e.g. "# runner-kind: vision:p4".
#    The full key is logged (kind=...) and is the key in gpu_kind_stats.json. Older stats entries stay but are no longer used.
# --- v5.6.1 notes below ---
# v5.6.1: OLLAMA MEASUREMENT. At the end of a gpu-lane job, gj_end records vram_mb as the job's own peak graphics-memory increase
#    (delta) only. Before v5.6.1 it added the size of the Ollama model loaded on 11434 at the job's start for any job flagged as using
#    Ollama, so a job that started with the model already loaded recorded the model size on top of its own increase and its kind
#    reserved that memory again at admission. ollama_loaded_at_start_mb stays in each record for information only. Records written
#    before v5.6.1 keep their old vram_mb. The v4 lane note below no longer says gpu jobs run one at a time.
#    Recommended practice for Ollama: a load job loads the model with a short keep-alive and stays running until it sees that no worker
#    job uses the model, then unloads it and exits. Worker jobs use the loaded model
#    and exit with code 75 without doing anything else when it is not loaded. See AGENTS.md, "Graphics-card admission and model jobs".
# --- v5.6.0 notes below ---
# v5.6.0 (per the streamer 2026-12-16 03:05): NO DEFAULT COUNT CAP ON GPU JOBS. The gpu lane no longer stops at 3 running jobs by
#    default. How many gpu jobs run at once is decided by the v5.4.0 admission checks: VRAM reservation (p95 of the last 20 clean solo
#    runs + 1.5 GB), the RAM reserve + 2 GB check, the GPU/CPU busy gate (95% since v5.6.0), solo runs for unknown or unmeasured kinds and for OOM
#    requeues, the 10 min fairness bound, and the Goose hold and preempt. A count cap applies only when RUNNER_GPU_MAX is set to a
#    positive number in the runner's environment; unset, empty, 0 or unreadable means no cap. The gaming policy (scale local models to
#    free graphics memory while the computer's owner is gaming) is unchanged. The resolve lane (one at a time) and the cpu lane (two at a
#    time) are unchanged.
#    BUSY GATE 95% (per the streamer 2026-12-16 03:08): while another gpu job runs, a queued gpu job starts only while GPU utilization
#    and CPU busy are below 95% (was 90%). Both stay configurable with RUNNER_GPU_UTIL_MAX and RUNNER_CPU_MAX.
#    OOM BLAME (per the streamer 2026-12-16 03:10): when an oom, spill or swap is flagged while 2 or more gpu jobs run, the runner blames
#    the gpu job admitted last ("the last who entered broke the camel's back"): that job's kind gets the reservation bump, not the kind of
#    the job that printed the error, unless the erroring job is itself the newest. The job that crashed is still requeued once: alone when
#    it is the blamed (newest) job or ran alone, normally (not alone, its own reserve unchanged) when a newer gpu job is blamed. A job
#    running alone blames itself. A still-running newest job is never killed. The blamed job and the reason are logged in runner.log and in
#    the erroring job's "ERROR (runner)" lines, and recorded in the "why" field of the bump in gpu_kind_stats.json.
#    KIND SUSPECT (per the streamer 2026-12-16 03:12): a kind whose estimate is consistently off is flagged as a likely misclassification
#    (one runner-kind tag lumps jobs with different memory needs). A kind is suspect when it got 2 or more blame bumps within its last 10
#    runs, or when its clean solo peaks over the last 20 runs (at least 5) spread widely: max > 1.5 x median. The runner writes
#    "KIND SUSPECT (runner): <kind> ..." with the numbers and the jobs involved to runner.log and the job's log, sends it once per kind per
#    day through the immediate notify path, and records it under the kind in gpu_kind_stats.json as "suspect": {"since", "reason"}.
#    The message suggests splitting the tag with a :setting suffix (for example by model or resolution). Scheduling does not change for a
#    suspect kind beyond what the bumps already do.
#    BUMP FADE (per the streamer 2026-12-16 03:21): error bumps fade. After each clean solo run of a kind (exit 0, no oom, spill or
#    swap), that kind's bump_mb and ram_bump_mb drop by 10% of the bump's size right after it was last raised, so a bump is gone after
#    10 clean solo runs. A new bump resets the fade. A bump never goes below 0. Each fade step is logged in runner.log, and the fade
#    steps stay in the bumps history in gpu_kind_stats.json. A fade never clears a KIND SUSPECT flag.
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
# --- v5.4.0 notes below ---
# v5.4.0 (per the streamer 2026-12-15 04:02, trial): GPU ADMISSION CONTROL replaces "one gpu job at a time". Each gpu-lane job has a kind:
#    "# runner-kind: <kind>[:<setting>]" (vision, whisper, parakeet, demucs, diarization, other; e.g. vision:p4), else inferred from the
#    script when exactly one of qwen-vl/llava, faster_whisper, parakeet, demucs, pyannote matches, else "unknown". While gpu jobs run, a
#    monitor thread samples nvidia-smi (used VRAM, util), system RAM and CPU every 2 s; at the end the per-job peak VRAM/RAM delta is saved
#    to gpu_kind_stats.json next to this file (the job's own increase only; before v5.6.1 Ollama-backed kinds also added the model
#    VRAM already loaded on 11434 at start). A kind's reserve = p95 of its last 20 clean solo runs + any error bump. A queued gpu job starts when
#    reserve + 1.5 GB fits free VRAM minus what running jobs were promised but have not used yet, free RAM fits its RAM reserve + 2 GB,
#    and GPU util / CPU are under 90% (95% since v5.6.0; only checked when another gpu job runs). Up to 3 gpu jobs at once (no default cap since v5.6.0). Unknown/unmeasured kinds run
#    alone (old behaviour, "# runner-vram-gb" still sets their need). A job that cannot start is skipped and later ones may start, but
#    once it has waited 10 min (RUNNER_GPU_STARVE_S) no later gpu job starts until it does. Goose preempt still applies. Errors: CUDA/
#    system out-of-memory text in the job output or exit 0xC0000017 -> status "oom"; an Ollama model (11434 or 11435, GET /api/ps)
#    newly showing size_vram < size -> "spill"; RAM load >= 96% for 16 s -> "swap". Each writes "ERROR (runner): ..." to the job log
#    and runner.log, pings the webhook at once (running=true) and again at the end with that status regardless of duration or
#    "runner-notify: never", and raises that kind's reserve. A gpu job that ends non-zero with an OOM is requeued once to run alone.
#    Nothing is ever killed for these; Goose and its Ollama are only read.
# --- v5.3.1 notes below ---
# v5.3.1 (per the streamer 2026-12-15 03:51): GOOSE PREEMPT. When a gpu-lane job, or a heavy resolve-lane job, needs more VRAM
#    ("# runner-vram-gb", default 4) than is free, and Goose's Ollama (GET /api/ps on 11435) lists a model, Goose has been quiet for at
#    least GOOSE_IDLE_MIN minutes (the same expires_at minus keep-alive reading Defer to Goose uses; never below 5), no "# runner-goose:
#    owner" job is running and the job is not itself a Goose owner, the runner unloads that model with POST /api/generate
#    {"model": <name>, "keep_alive": 0} on the same Ollama, waits up to 30 s for /api/ps to stop listing it, re-reads free VRAM and logs
#    "GOOSE PREEMPT: unloaded <model>, idle <N>m, free <before>-><after> GB" in runner.log and the job's log. It never stops or kills the
#    Goose app or its Ollama, never changes Goose settings, and never touches the job Ollama on 11434. If the unload fails it logs that and
#    falls back to the existing VRAM wait. A failed attempt is not retried for the same job for 60 s.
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
#    gpu     : CUDA work (whisper, pyannote, demucs, ollama, vision); several at once when their reservations fit (since v5.4.0). Before it starts the runner checks free VRAM
#              with nvidia-smi (hidden); "# runner-vram-gb: N" sets the need (default 4). Not enough free -> it waits and logs the wait
#              (nobody's model is ever unloaded).
#    cpu     : ffmpeg analysis, downloads, file ops; up to 2 at a time.
#    (none)  : "exclusive": starts only when it is first in the queue and every lane is idle, and blocks all other jobs while it runs,
#              so untagged jobs behave exactly as under v3.
#  Different lanes run at the same time. Inside a lane jobs start in file-time order. An exclusive job is a barrier: jobs queued after it
#  wait for it, jobs queued before it start first. Per-job "# runner-timeout: <s>" (default 7200, 0 = none) and cancel files still work.
#  Log format is unchanged (jobs\logs\<job>.log ends with "EXIT CODE n"); runner.log start/done lines end with "lane=<lane>".
# v3 features kept:
#  * cancel: create jobs\cancel\<job name> (with or without extension). A running job gets its whole process tree killed
#    (taskkill /T /F, hidden); a job still waiting in inbox is skipped. The cancel file is consumed.
#  * self-reload: drop %RUNNER_HOME%\job_runner_next.py. The runner stops starting new jobs, waits until EVERY lane is idle,
#    compiles it, installs it as job_runner.py (old copy kept as job_runner_prev.py), starts it hidden with --handoff and exits once the new
#    one holds the lock. Jobs still in inbox are picked up by the new runner.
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
VER="v5.6.5"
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
LANE_LIMITS={"resolve":1,"gpu":_gpu_cap(),"cpu":2}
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
        if errs: status=[s for s in ("oom","spill","swap") if s in errs][0]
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
# ---------------- v5.4.0 GPU admission control (VRAM reservation) ----------------
GPU_MARGIN_MB=float(os.environ.get("RUNNER_GPU_MARGIN_GB") or 1.5)*1024.0
RAM_MARGIN_MB=float(os.environ.get("RUNNER_RAM_MARGIN_GB") or 2.0)*1024.0
GPU_STARVE_S=float(os.environ.get("RUNNER_GPU_STARVE_S") or 600)
GPU_UTIL_MAX=float(os.environ.get("RUNNER_GPU_UTIL_MAX") or 95)   # v5.6.0: was 90
CPU_BUSY_MAX=float(os.environ.get("RUNNER_CPU_MAX") or 95)   # v5.6.0: was 90
SAMPLE_S=2.0
STATS=os.path.join(RS,"gpu_kind_stats.json")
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
STATS_LOCK=threading.Lock()
GJ={}        # running gpu job -> measurement record
JERR={}      # running job -> {status: message} flagged while it runs
LOGOFF={}    # running job -> byte offset in its log where this run's output starts
GWAIT={}     # queued gpu job -> first time it could not be admitted
GPU_SAMPLES=[]
BLAME={}     # erroring gpu job -> {"errors": set, "blamed", "bkind", "newest_self", "alone", "why"}
SUSPECT_CTX={}  # job and log of the run whose end is being handled, for KIND SUSPECT lines
BLAMED_RUNS={}  # blamed job -> its t0, so one bump per blamed run even when several jobs report the same event
def load_stats():
    try:
        with open(STATS,encoding="utf-8") as f: s=json.load(f)
        if not isinstance(s,dict): raise ValueError("not a dict")
    except Exception: s={}
    s.setdefault("kinds",{}); s.setdefault("requeued",{}); s.setdefault("solo",[])
    return s
STATS_MEM=load_stats()
def save_stats():
    try:
        with STATS_LOCK:
            tmp=STATS+".tmp"
            with open(tmp,"w",encoding="utf-8") as f: json.dump(STATS_MEM,f,indent=1)
            os.replace(tmp,STATS)
    except Exception as e: rlog("gpu stats: could not save %s (%s)"%(STATS,type(e).__name__))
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
_CPU_LAST=[None]
def cpu_pct():
    """Whole-machine CPU busy % since the previous call, or None."""
    try:
        if not IS_NT: return None
        i=ctypes.c_ulonglong(); k=ctypes.c_ulonglong(); u=ctypes.c_ulonglong()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(i),ctypes.byref(k),ctypes.byref(u)): return None
        cur=(i.value,k.value,u.value); last=_CPU_LAST[0]; _CPU_LAST[0]=cur
        if not last: return None
        di=cur[0]-last[0]; dt=(cur[1]-last[1])+(cur[2]-last[2])
        return max(0.0,min(100.0,100.0*(1-di/float(dt)))) if dt>0 else None
    except Exception: return None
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
            if role not in ("load","worker"):
                rlog("runner-role '%s' in %s ignored; use load or worker"%(role[:40],os.path.basename(path))); role=None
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
def rec_vram(r):
    """v5.6.2: a record's graphics-memory figure for reservations: the job's own increase (vram_delta_mb) when stored, else vram_mb."""
    v=r.get("vram_delta_mb")
    return float(v) if isinstance(v,(int,float)) else float(r.get("vram_mb",0))
def p95(xs):
    xs=sorted(xs)
    if not xs: return 0.0
    return xs[max(0,int(-(-0.95*len(xs)//1))-1)]
def counted_runs(k):
    """Records of a kind's stats entry that still count: those after its reset marker (v5.6.3)."""
    return k.get("runs",[])[int(k.get("reset_after",0)):]
def kind_reserve(kind):
    """(vram_mb, ram_mb) to reserve for a kind: p95 of its last 20 clean solo runs plus its error bump; None when unmeasured."""
    expire_kind(kind)
    with STATS_LOCK:
        k=STATS_MEM["kinds"].get(kind)
        if not k: return None
        runs=[r for r in counted_runs(k) if r.get("use")][-20:]
        bump=float(k.get("bump_mb",0)); rbump=float(k.get("ram_bump_mb",0))
    if not runs: return None
    return (max(p95([rec_vram(r) for r in runs]),256.0)+bump, max(p95([r.get("ram_mb",0) for r in runs]),0.0)+rbump)
def blame_event(name,status):
    """Decide which running gpu job is blamed for an oom/spill/swap seen on <name>, once per run of <name>. Never raises."""
    try:
        with STATE:
            b=BLAME.get(name)
            if b is not None:
                b["errors"].add(status); return b
            running=[(k,g) for k,g in GJ.items() if k in RUN and RUN.get(k)=="gpu"]
            names=[k for k,_ in running]
            if name in GJ and name not in names: running.append((name,GJ[name])); names.append(name)
            newest=max(running,key=lambda kg:(kg[1]["t0"],kg[0]))[0] if running else name
            alone=len(running)<=1
            if alone:
                blamed=name; why="%s in %s; it ran alone, so it blames itself"%(status,name)
            elif newest==name:
                blamed=name; why="%s in %s; it is the gpu job admitted last of %d running (%s), so it blames itself"%(status,name,len(running),", ".join(sorted(names)))
            else:
                blamed=newest; why="%s in %s; blamed %s, the gpu job admitted last of %d running (%s)"%(status,name,newest,len(running),", ".join(sorted(names)))
            bk=(GJ.get(blamed) or {}).get("kind")
            bt0=(GJ.get(blamed) or {}).get("t0")
            b={"errors":{status},"blamed":blamed,"bkind":bk,"bt0":bt0,"newest_self":blamed==name,"alone":alone,"why":why}
            BLAME[name]=b
        rlog("GPU BLAME %s: %s; blamed kind %s lane=gpu"%(name,why,bk))
        return b
    except Exception as e:
        try: rlog("GPU BLAME %s failed: %s"%(name,type(e).__name__))
        except Exception: pass
        return None
def _median(xs):
    xs=sorted(xs); n=len(xs)
    if not n: return 0.0
    return xs[n//2] if n%2 else (xs[n//2-1]+xs[n//2])/2.0
def check_suspect(kind,name,lp):
    """Flag <kind> as a likely misclassification when its estimate is consistently off. Never raises; never changes scheduling."""
    try:
        if not kind or kind=="unknown": return
        reasons=[]; jobs=[]
        with STATS_LOCK:
            k=STATS_MEM["kinds"].get(kind)
            if not k: return
            runs=k.get("runs",[])
            last10=runs[-10:]
            if last10:
                t_from=last10[0].get("t","")
                bumps=[b for b in k.get("bumps",[]) if str(b.get("t",""))>=t_from and "fade_step" not in b]
            else: bumps=[b for b in k.get("bumps",[]) if "fade_step" not in b]
            if len(bumps)>=2:
                reasons.append("%d blame bumps within its last %d runs"%(len(bumps),len(last10)))
                for b in bumps: jobs.append("bump %s"%b.get("t"))
                jobs+= [r.get("job") for r in last10]
            clean=[r for r in counted_runs(STATS_MEM["kinds"].get(kind) or {}) if r.get("use")][-20:]
            if len(clean)>=5:
                peaks=[rec_vram(r) for r in clean]; med=_median(peaks); mx=max(peaks)
                if med>0 and mx>1.5*med:
                    hi=max(clean,key=lambda r:float(r.get("vram_mb",0))); lo=min(clean,key=lambda r:float(r.get("vram_mb",0)))
                    reasons.append("clean solo peaks spread widely over its last %d clean solo runs: max %.2f GB (%s) > 1.5 x median %.2f GB (min %.2f GB, %s)"%(len(clean),mx/1024,hi.get("job"),med/1024,min(peaks)/1024,lo.get("job")))
                    jobs+=[r.get("job") for r in clean]
            if not reasons: return
            reason="; ".join(reasons)
            sus=k.get("suspect") or {}
            since=sus.get("since") or time.strftime("%Y-%m-%d %H:%M:%S")
            today=time.strftime("%Y-%m-%d")
            notify=sus.get("notified_day")!=today
            k["suspect"]={"since":since,"reason":reason}
            if notify: k["suspect"]["notified_day"]=today
            elif sus.get("notified_day"): k["suspect"]["notified_day"]=sus["notified_day"]
        save_stats()
        seen=[]; [seen.append(j) for j in jobs if j and j not in seen]
        base=kind.split(":")[0]
        msg="KIND SUSPECT (runner): %s looks misclassified: %s. Jobs: %s. Suggested fix: split the # runner-kind tag with a :setting suffix, e.g. %s:<model> or %s:<resolution>, so each setting gets its own estimate."%(kind,reason,", ".join(seen[:20]),base,base)
        rlog(msg+" (job %s)"%name)
        try:
            with open(lp,"a",encoding="utf-8") as lf: lf.write(time.strftime("%H:%M:%S ")+msg+"\n")
        except Exception: pass
        if notify: notify_now(name,"gpu","kind_suspect",msg)
    except Exception as e:
        try: rlog("kind suspect check failed for %s: %s"%(kind,type(e).__name__))
        except Exception: pass
def raise_reserve(kind,why):
    if not kind or kind=="unknown": return
    cur=kind_reserve(kind)
    with STATS_LOCK:
        k=STATS_MEM["kinds"].setdefault(kind,{"runs":[]})
        add=max(2048.0,0.5*(cur[0] if cur else 0.0)); k["bump_mb"]=float(k.get("bump_mb",0))+add
        k.setdefault("bumps",[]).append({"t":time.strftime("%Y-%m-%d %H:%M:%S"),"why":why,"add_mb":round(add)})
        k["bump_base_mb"]=float(k["bump_mb"]); k["ram_bump_base_mb"]=float(k.get("ram_bump_mb",0)); k["fade_steps"]=0
    save_stats(); rlog("gpu reserve for kind %s raised by %.1f GB (%s)"%(kind,add/1024,why))
    check_suspect(kind,SUSPECT_CTX.get("job","?"),SUSPECT_CTX.get("lp",os.devnull))
def fade_bumps(kind,name):
    """One fade step after a clean solo run of <kind>. Never raises."""
    try:
        with STATS_LOCK:
            k=STATS_MEM["kinds"].get(kind)
            if not k: return None
            b=max(0.0,float(k.get("bump_mb",0))); rb=max(0.0,float(k.get("ram_bump_mb",0)))
            if b<=0 and rb<=0: return None
            base=float(k.get("bump_base_mb") or b); rbase=float(k.get("ram_bump_base_mb") or rb)
            steps=int(k.get("fade_steps",0))+1
            nb=0.0 if steps>=10 else max(0.0,b-0.10*base)
            nrb=0.0 if steps>=10 else max(0.0,rb-0.10*rbase)
            if nb<1.0: nb=0.0
            if nrb<1.0: nrb=0.0
            k["bump_mb"]=nb; k["ram_bump_mb"]=nrb; k["fade_steps"]=steps
            k.setdefault("bumps",[]).append({"t":time.strftime("%Y-%m-%d %H:%M:%S"),"why":"fade after clean solo run %s"%name,"fade_step":steps,
                                             "bump_mb_before":round(b),"bump_mb_after":round(nb),"ram_bump_mb_before":round(rb),"ram_bump_mb_after":round(nrb)})
            k["bumps"]=k["bumps"][-400:]
        save_stats()
        rlog("gpu bump fade %s kind=%s step %d/10 after clean solo run: bump %.2f -> %.2f GB, RAM bump %.2f -> %.2f GB"%(name,kind,steps,b/1024,nb/1024,rb/1024,nrb/1024))
    except Exception as e:
        try: rlog("gpu bump fade failed for %s: %s"%(kind,type(e).__name__))
        except Exception: pass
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
def ollama_loaded_mb(u=OLLAMA_PS[0]):
    try:
        ms=json.loads(urllib.request.urlopen(urllib.request.Request(u,method="GET"),timeout=3).read()).get("models") or []
        return sum(float(m.get("size_vram") or 0) for m in ms)/1048576.0
    except Exception: return 0.0
def notify_now(name,lane,status,msg):
    """Immediate error ping while the job still runs (always sent)."""
    try:
        payload={"job":name,"lane":lane,"exit":None,"status":status,"running":True,"error":msg,"finished_at":None,"at":datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
        threading.Thread(target=_notify_send,args=(name,json.dumps(payload,separators=(",",":")).encode("utf-8")),daemon=True).start()
    except Exception: pass
def flag(name,lane,status,msg):
    with STATE:
        d=JERR.setdefault(name,{})
        if status in d: return
        d[status]=msg
    rlog("ERROR %s %s: %s lane=%s"%(status.upper(),name,msg,lane))
    if lane=="gpu": blame_event(name,status)
    if status!="oom": notify_now(name,lane,status,msg); return
    with STATE: t0=(GJ.get(name) or {}).get("t0")
    def later():
        time.sleep(15)
        with STATE: still=(name in RUN and (GJ.get(name) or {}).get("t0")==t0)
        if still: notify_now(name,lane,status,msg+" (job still running 15 s later)")
    threading.Thread(target=later,daemon=True).start()
def outstanding(exclude=None):
    """VRAM/RAM (MB) still promised to running measured gpu jobs beyond what they already use."""
    cur=GPU_SAMPLES[-1] if GPU_SAMPLES else None; m=mem_status()
    ov=0.0; orr=0.0
    with STATE: items=[(k,dict(v)) for k,v in GJ.items() if k!=exclude]
    for k,g in items:
        if g.get("res") is None: continue
        used=(cur["used"] if (cur and cur["t"]>=g["t0"]) else g["base_used"])
        ov+=max(0.0,g["res"][0]-max(0.0,used-g["base_used"]))
        if m and g.get("base_avail") is not None: orr+=max(0.0,g["res"][1]-max(0.0,g["base_avail"]-m["avail"]))
        else: orr+=g["res"][1]
    return ov,orr
def gpu_admit(name,src,lp,vram,goose,running):
    """(ok, category, message, kindinfo) for a queued gpu-lane job."""
    kind,ksrc,ol=job_kind(src)
    grun=[k for k,v in running.items() if v=="gpu"]
    solo=name in STATS_MEM.get("solo",[])
    res=None if kind=="unknown" else kind_reserve(kind)
    info=(kind,ksrc,ol,res)
    tag="kind=%s(%s)"%(kind,ksrc)
    with STATE: alone=[k for k in grun if GJ.get(k,{}).get("alone")]
    if alone: return False,"alone","%s: waiting for %s, which runs alone (unmeasured kind or OOM requeue)"%(tag,", ".join(alone)),info
    s=gpu_sample()
    if s is None:
        if grun: return False,"unreadable","%s: free VRAM unreadable; waiting for running gpu jobs (%s)"%(tag,", ".join(grun)),info
        return True,"unreadable","%s: free VRAM unreadable; starting alone without the check"%tag,info
    free=s["free"]; total=s["total"]
    if res is None or solo:
        why="requeued after an OOM, runs alone" if solo else "no measured peak yet, runs alone"
        if solo and grun: return False,"solo","%s: %s; waiting for %s"%(tag,why,", ".join(grun)),info
        if not solo and grun:
            # v5.6.3: an unmeasured job may start beside already-running measured jobs when the usual checks pass
            why="no measured peak yet, may start beside running measured jobs"
            recent=[x for x in GPU_SAMPLES[-3:] if time.time()-x["t"]<15]
            util=(sum(x["util"] for x in recent)/len(recent)) if recent else s["util"]
            cpus=[x["cpu"] for x in recent if x.get("cpu") is not None]
            cpu=(sum(cpus)/len(cpus)) if cpus else None
            if util>=GPU_UTIL_MAX: return False,"busy","%s: %s; GPU busy %.0f%% with %s"%(tag,why,util,", ".join(grun)),info
            if cpu is not None and cpu>=CPU_BUSY_MAX: return False,"busy","%s: %s; CPU busy %.0f%% with %s"%(tag,why,cpu,", ".join(grun)),info
            ov,orr=outstanding()
            need=vram*1024.0+GPU_MARGIN_MB; eff=free-ov
            if eff<need<=total-ov and goose!="owner":
                vm2=goose_preempt(name,lp,need+ov,(free,total))
                if vm2: free=vm2[0]; eff=free-ov
            if eff<need and need<=total: return False,"vram","%s: %s; needs %.1f+%.1f GB margin, %.1f GB free minus %.1f GB promised to %s = %.1f GB"%(tag,why,vram,GPU_MARGIN_MB/1024,free/1024,ov/1024,", ".join(grun),eff/1024),info
            return True,"beside","%s: %s; needs %.1f+%.1f GB margin, %.1f GB effective free (%.1f free, %.1f promised to %s)"%(tag,why,vram,GPU_MARGIN_MB/1024,eff/1024,free/1024,ov/1024,", ".join(grun)),info
        need=vram*1024.0
        if res is not None: need=max(need,res[0]+GPU_MARGIN_MB)
        if free<need<=total and goose!="owner":
            vm2=goose_preempt(name,lp,need,(free,total))
            if vm2: free=vm2[0]
        if free<need<=total: return False,"vram","%s: %s; needs %.1f GB, %.1f GB free of %.1f GB"%(tag,why,need/1024,free/1024,total/1024),info
        return True,"solo","%s: %s; needs %.1f GB, %.1f GB free of %.1f GB%s"%(tag,why,need/1024,free/1024,total/1024," (more than the GPU has; starting anyway)" if need>total else ""),info
    ov,orr=outstanding()
    need=res[0]+GPU_MARGIN_MB; eff=free-ov
    if grun:
        recent=[x for x in GPU_SAMPLES[-3:] if time.time()-x["t"]<15]
        util=(sum(x["util"] for x in recent)/len(recent)) if recent else s["util"]
        cpus=[x["cpu"] for x in recent if x.get("cpu") is not None]
        cpu=(sum(cpus)/len(cpus)) if cpus else None
        if util>=GPU_UTIL_MAX: return False,"busy","%s: GPU busy %.0f%% with %s"%(tag,util,", ".join(grun)),info
        if cpu is not None and cpu>=CPU_BUSY_MAX: return False,"busy","%s: CPU busy %.0f%% with %s"%(tag,cpu,", ".join(grun)),info
    if eff<need<=total-ov and goose!="owner":
        vm2=goose_preempt(name,lp,need+ov,(free,total))
        if vm2: free=vm2[0]; eff=free-ov
    if eff<need:
        if grun or need<=total: return False,"vram","%s: reserve %.1f+%.1f GB margin, %.1f GB free minus %.1f GB promised to %s = %.1f GB"%(tag,res[0]/1024,GPU_MARGIN_MB/1024,free/1024,ov/1024,(", ".join(grun) or "nothing"),eff/1024),info
    m=mem_status(); rtxt=""
    if m:
        rneed=res[1]+RAM_MARGIN_MB; reff=m["avail"]-orr
        rtxt=", RAM need %.1f GB of %.1f GB free"%(rneed/1024,reff/1024)
        if reff<rneed and grun: return False,"ram","%s: RAM short: needs %.1f GB, %.1f GB free minus %.1f GB promised"%(tag,rneed/1024,m["avail"]/1024,orr/1024),info
    return True,"fit","%s: reserve %.1f+%.1f GB margin fits %.1f GB effective free (%.1f free, %.1f promised to %s)%s"%(tag,res[0]/1024,GPU_MARGIN_MB/1024,eff/1024,free/1024,ov/1024,(", ".join(grun) or "nothing"),rtxt),info
def gj_start(name,info,running):
    kind,ksrc,ol,res=info
    s=gpu_sample(); m=mem_status(); now=time.time()
    others=[k for k,v in running.items() if v in ("gpu","resolve")]
    g={"kind":kind,"src":ksrc,"ollama":ol,"res":res,"t0":now,"base_used":(s["used"] if s else None),"peak_used":(s["used"] if s else None),
       "base_avail":(m["avail"] if m else None),"min_avail":(m["avail"] if m else None),"solo":not others,
       "ol_loaded":(ollama_loaded_mb() if ol else 0.0),"prespill":ollama_spills(),"hiload":0,"requeue_run":name in STATS_MEM.get("requeued",{}),
       "alone":(res is None or name in STATS_MEM.get("solo",[]))}
    g["measuring"]=res is None   # v5.6.3: an unmeasured job
    g["disturbed"]=False         # v5.6.3: another gpu/resolve job started or finished during its run
    g["outside"]=None            # v5.6.3: reason when an outside GPU process appeared
    with STATE:
        for k in GJ:
            GJ[k]["solo"]=False
            if GJ[k].get("measuring"): GJ[k]["disturbed"]=True
        GJ[name]=g
    if g["measuring"]: outside_check([],start=name)
    prespill_warn(name,g)
    return g
def job_log_line(name,text):
    try:
        with open(os.path.join(LOGS,os.path.splitext(name)[0]+".log"),"a",encoding="utf-8") as lf:
            lf.write(time.strftime("%H:%M:%S ")+text+"\n")
    except Exception: pass
def prespill_warn(name,g):
    """v5.6.5: warn once when an Ollama job starts while a model on port 11434 is already spilled. Never raises, never bumps."""
    try:
        if not g.get("ollama"): return
        pre=sorted(x for x in (g.get("prespill") or ()) if " on :11434 " in x)
        if not pre: return
        msg="Ollama model already spilled to CPU/RAM when job started: %s"%"; ".join(pre)
        rlog("WARNING (runner): %s: %s lane=gpu"%(name,msg))
        job_log_line(name,"WARNING (runner): "+msg)
        notify_now(name,"gpu","spill_warn",msg)
    except Exception: pass
# ---- v5.6.5 shared GPU memory spill warning ----
SHARED_MB=float(os.environ.get("RUNNER_SHARED_SPILL_MB") or 512.0)
SHARED_S=float(os.environ.get("RUNNER_SHARED_SPILL_S") or 16.0)
SHARED_LOGGED=[False]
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
def shared_spill_check(names,lanes,now=None):
    """v5.6.5: warn once per gpu-lane job whose process tree holds > SHARED_MB of shared GPU memory for SHARED_S seconds."""
    if SHARED_MB<=0: return
    todo=[k for k in names if lanes.get(k,"gpu")=="gpu" and GJ.get(k) and not GJ[k].get("shared_warned")]
    if not todo: return
    now=time.time() if now is None else now
    sh=shared_gpu_by_pid()
    if sh is None:
        if not SHARED_LOGGED[0]: SHARED_LOGGED[0]=True; rlog("shared GPU memory check skipped: counter unavailable")
        return
    try: parents=process_parents()
    except Exception: parents={}
    for k in todo:
        g=GJ.get(k)
        if not g: continue
        mb=sum(v for p,v in sh.items() if p in job_tree(k,parents))
        if mb<=SHARED_MB:
            g["shared_since"]=None; continue
        if g.get("shared_since") is None: g["shared_since"]=now; continue
        if now-g["shared_since"]<SHARED_S: continue
        g["shared_warned"]=True
        msg="GPU job spilling to shared memory (DRAM+CPU): %.0f MB shared GPU memory for %.0fs"%(mb,SHARED_S)
        rlog("WARNING (runner): %s: %s lane=gpu"%(k,msg))
        job_log_line(k,"WARNING (runner): "+msg)
        notify_now(k,"gpu","shared_spill",msg)
def gpu_job_ended(name,lane):
    """v5.6.3: a gpu-lane or resolve-lane job ended; running unmeasured jobs no longer count as clean."""
    if lane not in ("gpu","resolve"): return
    with STATE:
        for k,g in GJ.items():
            if k!=name and g and g.get("measuring"): g["disturbed"]=True
def gj_end(name,lane,code,why,errs):
    with STATE: g=GJ.pop(name,None)
    if not g or g["base_used"] is None or g["kind"]=="unknown": return None
    d=max(0.0,(g["peak_used"] or 0)-g["base_used"]); r=max(0.0,(g["base_avail"] or 0)-(g["min_avail"] or 0)) if g["base_avail"] is not None else 0.0
    est=d   # v5.6.1: the job's own increase only; the loaded Ollama model is already counted as used
    use=bool(g["solo"] and code==0 and not why and not errs)
    if g.get("measuring"): use=bool(code==0 and not why and not errs and not g.get("disturbed") and not g.get("outside"))   # v5.6.3
    rec={"t":time.strftime("%Y-%m-%d %H:%M:%S"),"job":name,"vram_mb":round(est),"vram_delta_mb":round(d),"ollama_loaded_at_start_mb":round(g["ol_loaded"]),"ram_mb":round(r),"base_used_mb":round(g["base_used"]),"peak_used_mb":round(g["peak_used"] or 0),"solo":g["solo"],"exit":str(code),"dur_s":round(time.time()-g["t0"],1),"use":use,"errors":sorted(errs)}
    if g.get("measuring"): rec["unmeasured_run"]=True; rec["disturbed"]=bool(g.get("disturbed"))
    if g.get("outside"): rec["unclean_reason"]=g["outside"]
    with STATS_LOCK:
        k=STATS_MEM["kinds"].setdefault(g["kind"],{"runs":[]}); k.setdefault("runs",[]).append(rec); k["runs"]=k["runs"][-200:]
    save_stats()
    if use: fade_bumps(g["kind"],name)
    res=kind_reserve(g["kind"])
    check_suspect(g["kind"],name,os.path.join(LOGS,os.path.splitext(name)[0]+".log"))
    rlog("gpu measure %s kind=%s peak +%.2f GB VRAM (est %.2f GB), +%.2f GB RAM, solo=%s used=%s -> reserve now %s lane=%s"%(name,g["kind"],d/1024,est/1024,r/1024,g["solo"],use,("%.2f GB VRAM / %.2f GB RAM"%(res[0]/1024,res[1]/1024)) if res else "unmeasured",lane))
    return g
# ---- v5.6.3 outside GPU processes ----
OUTSIDE_LOGGED=[False]
def gpu_pids():
    """{pid: process name} of the processes using the GPU, or None when nvidia-smi is unavailable."""
    fake=os.environ.get("RUNNER_FAKE_GPU_PIDS_FILE")
    if fake is not None:
        if not os.path.exists(fake): return None
        out={}
        for l in open(fake,encoding="utf-8").read().splitlines():
            a=l.split(None,1)
            if a and a[0].isdigit(): out[int(a[0])]=a[1].strip() if len(a)>1 else "?"
        return out
    p=smi_path()
    if not p: return None
    out={}
    try:
        r=subprocess.run([p,"--query-compute-apps=pid,process_name","--format=csv,noheader"],capture_output=True,text=True,timeout=20,creationflags=CNW,stdin=subprocess.DEVNULL)
        if r.returncode!=0: return None
        for l in r.stdout.splitlines():
            a=[x.strip() for x in l.split(",",1)]
            if a and a[0].isdigit(): out[int(a[0])]=os.path.basename(a[1]) if len(a)>1 else "?"
        r=subprocess.run([p],capture_output=True,text=True,timeout=20,creationflags=CNW,stdin=subprocess.DEVNULL)
        for l in r.stdout.splitlines():   # the process table of plain nvidia-smi, types C, G and C+G
            mm=re.match(r"^\|\s*\d+\s+\S+\s+\S+\s+(\d+)\s+(C|G|C\+G)\s+(.+?)\s+(?:N/A|\d+MiB)\s*\|",l)
            if mm: out.setdefault(int(mm.group(1)),os.path.basename(mm.group(3).strip()))
    except Exception: return None
    return out
def runner_job_pids():
    """Pids of every running runner job and of their child processes."""
    try: parents=process_parents()
    except Exception: parents={}
    with STATE: roots=[p for p in RPID.values() if p]
    kids={}
    for c,pp in parents.items(): kids.setdefault(pp,[]).append(c)
    seen=set(roots); todo=list(roots)
    while todo:
        for c in kids.get(todo.pop(),[]):
            if c not in seen: seen.add(c); todo.append(c)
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
def outside_check(names,start=None):
    """Snapshot (start=<job>) or re-check the GPU pids. A new pid outside every runner job's process tree marks unmeasured runs unclean."""
    gp=gpu_pids()
    if gp is None:
        if not OUTSIDE_LOGGED[0]: OUTSIDE_LOGGED[0]=True; rlog("outside GPU process check skipped: nvidia-smi process list unavailable")
        return
    if start is not None:
        GJ[start]["out_pids"]=set(gp); return
    with STATE: meas=[(k,GJ[k]) for k in names if GJ.get(k) and GJ[k].get("measuring") and not GJ[k].get("outside")]
    own=None
    for k,g in meas:
        if g.get("out_pids") is None: g["out_pids"]=set(gp); continue
        new=[p for p in gp if p not in g["out_pids"]]
        if not new: continue
        if own is None: own=runner_job_pids()
        bad=sorted(p for p in new if p not in own)
        g["out_pids"]|=set(p for p in new if p in own)
        if bad:
            reason="outside GPU process %s"%", ".join("%s/%d"%(gp[p],p) for p in bad)
            with STATE: g["outside"]=reason
            rlog("gpu measure %s: run will not count, %s"%(k,reason))
# ---- v5.6.4 measurement expiry ----
MEASURE_MAX_AGE_S=float(os.environ.get("RUNNER_MEASURE_MAX_AGE_S") or 86400.0)
def record_time(r):
    try: return time.mktime(time.strptime(str(r.get("t")),"%Y-%m-%d %H:%M:%S"))
    except Exception: return None
def expire_kind(kind):
    """v5.6.4: if the newest counted clean sample of <kind> is older than MEASURE_MAX_AGE_S, put a reset marker after all records."""
    if MEASURE_MAX_AGE_S<=0: return
    changed=False
    with STATS_LOCK:
        k=STATS_MEM["kinds"].get(kind)
        clean=[r for r in counted_runs(k) if r.get("use")] if k else []
        t=record_time(clean[-1]) if clean else None
        if t is not None and time.time()-t>MEASURE_MAX_AGE_S:
            k["reset_after"]=len(k.get("runs",[])); k["expired_t"]=time.strftime("%Y-%m-%d %H:%M:%S"); changed=True
    if changed:
        save_stats(); rlog("gpu measure expiry %s: newest clean sample older than %.0f h, kind is unmeasured again"%(kind,MEASURE_MAX_AGE_S/3600))
def gpu_monitor():
    last_spill=0.0
    while True:
        try:
            time.sleep(SAMPLE_S)
            with STATE: names=list(GJ.keys()); lanes=dict(RUN)
            if not names: continue
            s=gpu_sample(); m=mem_status(); c=cpu_pct(); now=time.time()
            if s:
                s=dict(s); s["t"]=now; s["cpu"]=c; GPU_SAMPLES.append(s); del GPU_SAMPLES[:-10]
            with STATE:
                for k in names:
                    g=GJ.get(k)
                    if not g: continue
                    if s and g["peak_used"] is not None: g["peak_used"]=max(g["peak_used"],s["used"])
                    if m and g["min_avail"] is not None: g["min_avail"]=min(g["min_avail"],m["avail"])
                    if m: g["hiload"]=(g["hiload"]+1) if m["load"]>=96 else 0
            outside_check(names)
            shared_spill_check(names,lanes)
            for k in names:
                g=GJ.get(k)
                if g and g["hiload"]>=8: flag(k,lanes.get(k,"gpu"),"swap","system RAM at %.0f%% for 16 s+ while it runs (runaway paging); Windows is swapping"%(m["load"] if m else -1))
                off=LOGOFF.get(k)
                if off is not None:
                    try:
                        lp=os.path.join(LOGS,os.path.splitext(k)[0]+".log"); sz=os.path.getsize(lp)
                        if sz>off:
                            with open(lp,"rb") as f: f.seek(max(off,sz-2000000)); t=f.read().decode("utf-8","replace")
                            LOGOFF[k]=sz
                            mm=OOM_RE.search(t)
                            if mm: flag(k,lanes.get(k,"gpu"),"oom","out-of-memory text in its output: '%s'"%t[max(0,mm.start()-80):mm.end()+80].replace("\r"," ").replace("\n"," | ").strip()[:240])
                    except Exception: pass
            if now-last_spill>=10:
                last_spill=now; sp=ollama_spills()
                for k in names:
                    g=GJ.get(k)
                    if not g: continue
                    new=sorted(x for x in sp if x not in g["prespill"])
                    if new: flag(k,lanes.get(k,"gpu"),"spill","Ollama spilled to CPU while it ran: %s"%"; ".join(new))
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
    shutil.copyfile(SELF,PREV); os.replace(NEXT,SELF); rlog("reload: installed new job_runner.py; starting it with --handoff")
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
    t0=time.time(); why=None; pref=notify_pref(run); errs={}; kind=None; requeue=False; off0=0; requeue_solo=True; blame=None
    with STATE: BLAME.pop(name,None)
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
                    time.sleep(3)
                    if cancel_hit(name): why="cancel file"
                    elif to and time.time()-t0>to: why="timeout %d s"%to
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
            SUSPECT_CTX["job"]=name; SUSPECT_CTX["lp"]=lp
            if errs and lane=="gpu":
                with STATE: known=name in BLAME
                if not known:
                    for st in sorted(errs): blame_event(name,st)
            g=gj_end(name,lane,code,why,errs) if lane=="gpu" else None
            with STATE: GJ.pop(name,None)
            kind=g["kind"] if g else None
            blame=None; requeue_solo=True
            if errs and lane=="gpu":
                if g is None: kind=job_kind(run)[0]
                with STATE: blame=BLAME.get(name)
                if blame is None:
                    with STATE: blame=BLAME.get(name)
                if blame is None:
                    raise_reserve(kind,"%s in %s"%("/".join(sorted(errs)),name))
                else:
                    key=(blame["blamed"],blame["bt0"])
                    with STATE: already=key in BLAMED_RUNS
                    if already:
                        rlog("GPU BLAME %s: %s already took the bump for this run; no second bump lane=gpu"%(name,blame["blamed"]))
                    else:
                        with STATE: BLAMED_RUNS[key]=time.time()
                        raise_reserve(blame["bkind"] or kind,"%s in %s; blamed %s (%s)"%("/".join(sorted(errs)),name,blame["blamed"],blame["why"]))
                    requeue_solo=blame["newest_self"]
                if g and g.get("requeue_run"):
                    with STATS_LOCK: STATS_MEM["requeued"].pop(name,None); STATS_MEM["solo"]=[x for x in STATS_MEM["solo"] if x!=name]
                    save_stats()
                elif "oom" in errs and code!=0 and not why: requeue=True
            elif lane=="gpu" and g and g.get("requeue_run"):
                with STATS_LOCK: STATS_MEM["requeued"].pop(name,None); STATS_MEM["solo"]=[x for x in STATS_MEM["solo"] if x!=name]
                save_stats()
            for k in sorted(errs):
                lf.write(time.strftime("%H:%M:%S ")+"ERROR (runner): %s: %s\n"%(k.upper(),errs[k]))
            if blame is not None:
                lf.write(time.strftime("%H:%M:%S ")+"ERROR (runner): BLAME: %s\n"%blame["why"])
            if requeue: lf.write(time.strftime("%H:%M:%S ")+("ERROR (runner): requeued once to run alone with no other gpu job\n" if requeue_solo else "ERROR (runner): requeued once to run normally (not alone), because the gpu job admitted last, %s, is blamed\n"%blame["blamed"]))
            lf.write(time.strftime("%H:%M:%S ")+"EXIT CODE %s\n"%code)
        dst=os.path.join(DONE,name)
        if os.path.exists(dst): os.remove(dst)
        shutil.move(run,dst)
        if requeue:
            iq=os.path.join(INBOX,name)
            if not os.path.exists(iq):
                shutil.copyfile(dst,iq); os.utime(iq,(t0-3600,t0-3600))
                with STATS_LOCK:
                    STATS_MEM["requeued"][name]=time.strftime("%Y-%m-%d %H:%M:%S")
                    if requeue_solo and name not in STATS_MEM["solo"]: STATS_MEM["solo"].append(name)
                save_stats(); rlog("requeued %s once after OOM; it runs %s lane=%s"%(name,"alone" if requeue_solo else "normally (not alone), newer job %s is blamed"%blame["blamed"],lane))
    except Exception: rlog("run_job error %s: %s"%(name,traceback.format_exc().replace("\n"," | ")))
    finally:
        gpu_job_ended(name,lane)
        rlog("done %s exit %s lane=%s"%(name,code,lane))
        if errs: rlog("job %s ended with runner errors: %s lane=%s"%(name,", ".join(sorted(errs)),lane))
        notify(name,lane,code,why,time.time()-t0,lp,pref,errs,kind)
        free_lock(name)
        with STATE: RUN.pop(name,None); RPID.pop(name,None); GOOSE_OWN.discard(name)
WAITLOG={}
ADMITMSG={}
def schedule():
    now=time.time()
    jobs=sorted([f for f in os.listdir(INBOX) if f.lower().endswith((".py",".ps1")) and now-os.path.getmtime(os.path.join(INBOX,f))>2],key=lambda f:os.path.getmtime(os.path.join(INBOX,f)))
    ahead=0; gpu_blocked=False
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
            if lane=="resolve" and running:
                with STATE: unm=[k for k,v in running.items() if v=="gpu" and (GJ.get(k) or {}).get("measuring")]
                if unm:
                    if WAITLOG.get(name+"|unm",0)+60<now: WAITLOG[name+"|unm"]=now; rlog("%s waiting: unmeasured gpu job %s runs, no new gpu or resolve job starts meanwhile lane=resolve"%(name,", ".join(unm)))
                    ahead+=1; continue
            if lane=="resolve" and heavy!="no" and goose!="owner":
                vm=vram_mb()
                if vm is not None and vm[0]<vram*1024.0<=vm[1]: goose_preempt(name,lp,vram*1024.0,vm)
            if lane=="gpu":
                if gpu_blocked: ahead+=1; continue
                ok,cat,msg,ginfo=gpu_admit(name,src,lp,vram,goose,running)
                if not ok:
                    ahead+=1; w0=GWAIT.setdefault(name,now)
                    if name in STATS_MEM.get("solo",[]) or now-w0>=GPU_STARVE_S:
                        gpu_blocked=True
                        if now-w0>=GPU_STARVE_S: msg+="; waited %.0f min, so no later gpu job starts until this one does"%((now-w0)/60)
                    lw=WAITLOG.get(name+"|gw",(0,""))
                    if lw[1]!=cat or lw[0]+60<now: WAITLOG[name+"|gw"]=(now,cat); rlog("GPU WAIT %s %s lane=gpu"%(name,msg))
                    continue
                GWAIT.pop(name,None); WAITLOG.pop(name+"|gw",None)
                ADMITMSG[name]="GPU ADMIT "+msg
        if os.path.exists(run): os.remove(run)
        shutil.move(src,run)
        if lock: take_lock(lock,name)
        if lane=="gpu":
            g=gj_start(name,ginfo,running)
            rlog("GPU ADMIT %s %s solo=%s lane=gpu"%(name,msg,g["solo"]))
        elif lane=="resolve":
            with STATE:
                for k in GJ:
                    GJ[k]["solo"]=False
                    if GJ[k].get("measuring"): GJ[k]["disturbed"]=True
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
rlog("gpu admission on: %s, margin %.1f GB VRAM / %.1f GB RAM, starve bound %g s, stats %s (%d kinds measured)"%(("count cap %d gpu jobs (RUNNER_GPU_MAX)"%LANE_LIMITS["gpu"]) if LANE_LIMITS["gpu"] else "no count cap on gpu jobs",GPU_MARGIN_MB/1024,RAM_MARGIN_MB/1024,GPU_STARVE_S,STATS,len(STATS_MEM["kinds"])))
last_hb=0
while True:
    try:
        if lockpid()!=str(os.getpid()): rlog("lock taken by another runner; exiting"); os._exit(0)
        now=time.time()
        if now-last_hb>=30:
            with STATE: r=dict(RUN)
            rlog("heartbeat"+((" (running %s)"%", ".join("%s [%s]"%(k,v) for k,v in r.items())) if r else "")); last_hb=now
        if os.path.exists(NEXT):
            with STATE: busy=bool(RUN)
            if not busy: try_reload()
        else: schedule()
    except SystemExit: raise
    except Exception: rlog("loop error "+traceback.format_exc().replace("\n"," | "))
    time.sleep(3)
