"""Tests for runner v6.0.4: the per-kind adaptive num_workers loop of the gpu lane.

  python -m pytest runner/tests            # or: python runner/tests/test_gpu_v600.py

Unit tests import the runner's definitions from a temporary RUNNER_HOME and drive gpu_admit, overload, probe_tick and gpu_tick
with fake GPU use, RAM, shared GPU memory, Ollama spills and notifications. Two end-to-end tests start the runner itself on short
jobs. Standard library only (pytest optional). Never touches a real GPU, Ollama, Goose or any network service.
"""
import json, os, re, shutil, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(os.path.dirname(HERE), "job_runner.py")
BASE_ENV = {"RUNNER_FAKE_VRAM_FREE_MB": "20000", "RUNNER_FAKE_VRAM_TOTAL_MB": "24000",
            "RUNNER_GOOSE_PS_URL": "http://127.0.0.1:9/api/ps", "RUNNER_NOTIFY_URL": "http://127.0.0.1:9/",
            "RUNNER_OLLAMA_TAGS_URL": "http://127.0.0.1:9/api/tags"}
KIND = "vis:p4:worker"
JOB = "# runner-lane: gpu\n# runner-kind: vis:p4\n# runner-role: worker\n# runner-readonly: yes\n"
HOMES = []

def load(extra=None):
    home = tempfile.mkdtemp(prefix="v600_unit_"); HOMES.append(home)
    os.makedirs(os.path.join(home, "jobs", "inbox"))
    for k in list(os.environ):
        if k.startswith("RUNNER_") and k not in BASE_ENV: os.environ.pop(k)
    os.environ.update(BASE_ENV); os.environ.update(extra or {})
    os.environ["RUNNER_HOME"] = home; os.environ["RUNNER_BUILD_PATH"] = os.path.join(home, "none.md")
    src = open(RUNNER, encoding="utf-8").read()
    src = src[:src.index("\nthreading.Thread(target=gpu_monitor")]
    m = type(sys)("jr_v600"); m.__file__ = RUNNER
    exec(compile(src, RUNNER, "exec"), m.__dict__)
    m.notes = []
    m.notify_now = lambda name, lane, status, msg: m.notes.append((name, status, msg))
    m.ollama_spills = lambda: set()
    m.home = home
    return m

def job(m, name, text=JOB):
    p = os.path.join(m.home, "jobs", "inbox", name)
    with open(p, "w", encoding="utf-8") as f: f.write(text)
    return p

def running(m, name, kind=KIND, t0=None):
    with m.STATE:
        m.GJ[name] = {"kind": kind, "src": "tag", "ollama": False, "t0": t0 if t0 is not None else time.time(), "prespill": set()}
        m.RUN[name] = "gpu"

def admit(m, name, now=None, text=JOB):
    return m.gpu_admit(name, job(m, name, text), os.path.join(m.LOGS, name + ".log"), 4.0, None, now=now)

def idle_gpu(m, now, util=40.0, kind=KIND):
    m.GPU_SAMPLES[:] = [{"t": now - i * 2.0, "util": util} for i in range(8)]
    m.CHANGED[kind] = now - 100

def rlog_text(m):
    p = os.path.join(m.home, "jobs", "runner.log")
    return open(p, encoding="utf-8", errors="replace").read() if os.path.exists(p) else ""

def teardown_module(module=None):
    for h in HOMES: shutil.rmtree(h, ignore_errors=True)

# ---- defaults and the start ----
def test_version_and_defaults():
    m = load()
    assert m.VER == "v6.0.4"
    assert (m.SAT_UTIL, m.SAT_WINDOW_S) == (95.0, 60.0)
    assert (m.GPU_MAX_WORKERS, m.PROBE_COOLDOWN_S, m.PROBE_WINDOW_S) == (32, 30.0, 60.0)
    assert (m.UNLOCK_JUMP_MB, m.UNLOCK_RAM_JUMP_MB, m.UNLOCK_SHARED_MB, m.UNLOCK_IDLE_S, m.UNLOCK_AFTER_S) == (2048.0, 2048.0, 256.0, 1800.0, 3600.0)
    assert not hasattr(m, "PROBE_BASE_S") and not hasattr(m, "PROBE_MAX_S")
    assert (m.UTIL_FULL, m.UTIL_WINDOW_S, m.SHARED_MB, m.SHARED_S, m.SWAP_LOAD, m.SWAP_S) == (85.0, 20.0, 512.0, 16.0, 96.0, 16.0)
    assert (m.SETTLE_S, m.REQUEUE_MAX, m.FLOOR_WARN_S) == (20.0, 3, 600.0)
    for gone in ("kind_reserve", "blame_event", "check_suspect", "raise_reserve", "fade_bumps", "expire_kind", "p95", "outstanding", "STATS_MEM", "GPU_STARVE_S", "GPU_MARGIN_MB"):
        assert not hasattr(m, gone), gone

def test_gpu_max_env_sets_the_ceiling():
    assert load({"RUNNER_GPU_MAX": "3"}).GPU_MAX_WORKERS == 3
    assert load({"RUNNER_GPU_MAX_WORKERS": "5"}).GPU_MAX_WORKERS == 5

def test_initial_num_workers_is_one():
    m = load(); now = time.time()
    ok, cat, msg, info = admit(m, "a.py", now)
    assert ok and cat == "fit" and info[0] == KIND
    assert m.kstate(KIND)["num_workers"] == 1
    running(m, "a.py", t0=now)
    ok, cat, msg, _ = admit(m, "b.py", now + 1)
    assert not ok and cat == "full"

def test_state_persists_and_restart_closes_probe():
    m = load(); now = time.time()
    k = m.kstate(KIND); k.update(num_workers=4, probing=True, probe_until=now + 50); m.save_wstate()
    s = json.load(open(m.WSTATE))
    assert s["kinds"][KIND]["num_workers"] == 4
    os.environ["RUNNER_HOME"] = m.home
    src = open(RUNNER, encoding="utf-8").read(); src = src[:src.index("\nthreading.Thread(target=gpu_monitor")]
    m2 = type(sys)("jr_v600b"); m2.__file__ = RUNNER; exec(compile(src, RUNNER, "exec"), m2.__dict__)
    k2 = m2.kstate(KIND)
    assert k2["num_workers"] == 4 and k2["probing"] is False

def test_fills_up_to_num_workers_without_probe():
    m = load(); now = time.time()
    m.kstate(KIND)["num_workers"] = 3
    for i, n in enumerate(("a.py", "b.py", "c.py")):
        ok, cat, _, _ = admit(m, n, now)
        assert ok and cat == "fit"
        running(m, n, t0=now + i)
    ok, cat, _, _ = admit(m, "d.py", now)
    assert not ok and cat == "full"

# ---- probe +1 ----
def test_probe_when_gpu_not_full_and_clean():
    m = load(); now = time.time()
    running(m, "a.py", t0=now - 100); idle_gpu(m, now)
    ok, cat, msg, _ = admit(m, "b.py", now)
    k = m.kstate(KIND)
    assert ok and cat == "probe", msg
    assert k["num_workers"] == 2 and k["probing"] and abs(k["probe_until"] - (now + 60)) < 1e-6
    assert abs(k["last_probe_at"] - now) < 1e-6 and not k["locked"]
    assert "GPU PROBE b.py" in rlog_text(m)

def test_no_probe_when_gpu_full():
    m = load(); now = time.time()
    running(m, "a.py", t0=now - 100); idle_gpu(m, now, util=90.0)
    ok, cat, msg, _ = admit(m, "b.py", now)
    assert not ok and "full" in msg and m.kstate(KIND)["num_workers"] == 1

def test_no_probe_on_a_momentary_dip():
    m = load(); now = time.time()
    running(m, "a.py", t0=now - 100); idle_gpu(m, now, util=99.0)
    m.GPU_SAMPLES[0]["util"] = 0.0          # one low sample; the window average stays full
    ok, _, msg, _ = admit(m, "b.py", now)
    assert not ok and "full" in msg

def test_no_probe_without_enough_samples_or_right_after_a_start():
    m = load(); now = time.time()
    running(m, "a.py", t0=now - 100); idle_gpu(m, now); m.GPU_SAMPLES[:] = m.GPU_SAMPLES[:2]
    ok, _, msg, _ = admit(m, "b.py", now)
    assert not ok and "unreadable" in msg
    idle_gpu(m, now); m.CHANGED[KIND] = now - 5
    ok, _, msg, _ = admit(m, "b.py", now)
    assert not ok and "after the last start" in msg

def test_no_probe_when_spilling_or_swapping():
    for setup in ({"shared_mb": 600.0}, {"swap_since": 1.0, "ram_load": 97.0}, {"ol_new": ["m on :11434 (4.0 of 9.0 GB on GPU)"]}):
        m = load(); now = time.time()
        running(m, "a.py", t0=now - 100); idle_gpu(m, now); m.SIG.update(setup)
        ok, _, msg, _ = admit(m, "b.py", now)
        assert not ok and "overloaded" in msg, (setup, msg)

def test_no_probe_during_fixed_cooldown_or_at_ceiling():
    m = load(); now = time.time()
    running(m, "a.py", t0=now - 100); idle_gpu(m, now)
    m.kstate(KIND)["last_probe_at"] = now - 10
    ok, _, msg, _ = admit(m, "b.py", now)
    assert not ok and "fixed cooldown" in msg
    idle_gpu(m, now + 25)
    ok, cat, msg, _ = admit(m, "b.py", now + 25)
    assert ok and cat == "probe", msg
    m = load({"RUNNER_GPU_MAX": "1"}); running(m, "a.py", t0=now - 100); idle_gpu(m, now)
    ok, _, msg, _ = admit(m, "b.py", now)
    assert not ok and "ceiling" in msg

def test_clean_probe_window_keeps_count():
    m = load(); now = time.time()
    k = m.kstate(KIND)
    running(m, "a.py", t0=now - 100); idle_gpu(m, now)
    ok, cat, _, _ = admit(m, "b.py", now)
    assert ok and cat == "probe"
    m.probe_tick(now + 30)
    assert k["probing"]
    m.probe_tick(now + 61)
    assert k["probing"] is False and k["num_workers"] == 2 and not k["locked"]
    assert "GPU PROBE OK kind=" + KIND in rlog_text(m)
    assert "probe_backoff_s" not in k and "next_probe_at" not in k

# ---- overload: kill newest, lower to the clean count, backoff ----
def test_overload_kills_newest_and_lowers_to_running_count():
    m = load(); now = time.time()
    k = m.kstate(KIND); k["num_workers"] = 3
    for i, n in enumerate(("a.py", "b.py", "c.py")): running(m, n, t0=now - 100 + i)
    m.mem_status = lambda: {"load": 97.0, "avail": 400.0, "total": 32000.0}
    v = m.overload("swap", "system RAM at 97%", now)
    assert v == "c.py" and "c.py" in m.KILLREQ
    assert k["num_workers"] == 2 and k["locked"] is True and k["lock_needs"] == ["ram"] and k["locked_ram_avail_mb"] == 400.0
    assert "locked_free_vram_mb" not in k and abs(k["locked_at"] - now) < 1e-6
    assert m.overload("swap", "again", now + 5) is None          # settling
    v = m.overload("swap", "still", now + 21)
    assert v == "b.py" and k["num_workers"] == 1
    assert m.overload("swap", "still", now + 42) is None and k["num_workers"] == 1   # floor: never kills the last one
    assert "GPU OVERLOAD swap kind=" + KIND in rlog_text(m)
    assert not [n for n in m.notes if n[1] != "overload_floor"]

def free_vram(m, mb):
    m.gpu_sample = lambda: {"used": 24000.0 - mb, "free": float(mb), "total": 24000.0, "util": 40.0}

def clear_inbox(m):
    d = os.path.join(m.home, "jobs", "inbox")
    for f in os.listdir(d): os.remove(os.path.join(d, f))

def lock_by_failed_probe(m, t, free=3000.0):
    """Probe 1 -> 2 at time t, then a spill during the window: back to 1 and locked."""
    k = m.kstate(KIND)
    m.SIG["settle_until"] = 0.0
    with m.STATE: m.GJ.clear(); m.RUN.clear(); m.KILLREQ.clear()
    k.update(num_workers=1, probing=False, locked=False)
    free_vram(m, free)
    running(m, "a.py", t0=t - 500)
    idle_gpu(m, t)
    ok, cat, msg, _ = admit(m, "p.py", t)
    assert ok and cat == "probe", msg
    running(m, "p.py", t0=t)
    m.SIG["shared_mb"] = 800.0; m.SIG["shared_read"] = True
    assert m.overload("shared_spill", "spill", t + 10) == "p.py"
    with m.STATE: m.GJ.pop("p.py", None); m.KILLREQ.clear()
    return k

def test_failed_probe_locks_the_ceiling():
    m = load(); now = time.time()
    k = lock_by_failed_probe(m, now)
    assert k["num_workers"] == 1 and k["probing"] is False and k["locked"] is True
    assert k["lock_needs"] == ["shared"] and k["locked_shared_mb"] == 800.0 and "locked_free_vram_mb" not in k
    assert abs(k["locked_at"] - (now + 10)) < 1e-6
    assert "ceiling locked" in rlog_text(m)

def test_overload_without_probe_locks_too():
    m = load(); now = time.time()
    k = m.kstate(KIND); k["num_workers"] = 3
    for i, n in enumerate(("a.py", "b.py", "c.py")): running(m, n, t0=now - 100 + i)
    free_vram(m, 1500.0)
    m.mem_status = lambda: {"load": 97.0, "avail": 700.0, "total": 32000.0}
    assert m.overload("swap", "system RAM at 97%", now) == "c.py"
    assert k["locked"] is True and k["lock_needs"] == ["ram"] and k["locked_ram_avail_mb"] == 700.0 and k["num_workers"] == 2

def test_floor_overload_locks_too():
    m = load(); now = time.time()
    running(m, "solo.py", t0=now - 100)
    m.overload("spill", "Ollama spilled", now)
    assert m.kstate(KIND)["locked"] is True

def test_locked_kind_never_probes_while_free_vram_has_not_jumped():
    m = load(); now = time.time()
    k = lock_by_failed_probe(m, now)
    for dt in (100, 600, 1700, 3500):
        t = now + dt
        free_vram(m, 3000.0 + 1500.0)          # +1.5 GB: not enough
        idle_gpu(m, t)
        m.unlock_tick(t, force=True)
        ok, _, msg, _ = admit(m, "q.py", t)
        assert not ok and "ceiling locked" in msg, (dt, msg)
        assert k["locked"] is True and k["num_workers"] == 1
    # filling up to num_workers is still allowed while locked
    with m.STATE: m.GJ.clear(); m.RUN.clear()
    ok, cat, _, _ = admit(m, "r.py", now + 3600)
    assert ok and cat == "fit"

def lock_oom(m, t, free=3000.0):
    """Probe 1 -> 2 at time t, then a CUDA out-of-memory signal: back to 1 and locked on free VRAM."""
    k = m.kstate(KIND)
    m.SIG["settle_until"] = 0.0
    with m.STATE: m.GJ.clear(); m.RUN.clear(); m.KILLREQ.clear()
    k.update(num_workers=1, probing=False, locked=False)
    for f in ("lock_needs", "locked_free_vram_mb", "locked_ram_avail_mb", "locked_shared_mb"): k.pop(f, None)
    free_vram(m, free)
    running(m, "a.py", t0=t - 500)
    idle_gpu(m, t)
    ok, cat, msg, _ = admit(m, "p.py", t)
    assert ok and cat == "probe", msg
    running(m, "p.py", t0=t)
    assert m.overload("oom", "CUDA out of memory", t + 10) == "p.py"
    with m.STATE: m.GJ.pop("p.py", None); m.KILLREQ.clear()
    return k

def test_unlock_when_free_vram_jumps_2gb():
    m = load(); now = time.time()
    k = lock_oom(m, now, free=3000.0)
    assert k["lock_needs"] == ["free_vram"] and k["locked_free_vram_mb"] == 3000.0
    free_vram(m, 3000.0 + 2047.0)
    m.unlock_tick(now + 60, force=True)
    assert k["locked"] is True
    free_vram(m, 3000.0 + 2048.0)
    m.unlock_tick(now + 80, force=True)
    assert k["locked"] is False and "locked_free_vram_mb" not in k and "locked_at" not in k
    assert k["num_workers"] == 1
    assert "GPU UNLOCK kind=" + KIND in rlog_text(m) and "free VRAM rose from 3000 to 5048 MB" in rlog_text(m)
    idle_gpu(m, now + 100)
    ok, cat, msg, _ = admit(m, "q.py", now + 100)
    assert ok and cat == "probe", msg

def test_unlock_after_30min_idle():
    m = load(); now = time.time()
    k = lock_by_failed_probe(m, now)
    with m.STATE: m.GJ.clear(); m.RUN.clear()
    clear_inbox(m)
    free_vram(m, 3000.0)
    m.unlock_tick(now + 20, force=True)        # idle starts here
    assert k["locked"] is True and abs(k["idle_since"] - (now + 20)) < 1e-6
    m.unlock_tick(now + 20 + 1790, force=True)
    assert k["locked"] is True
    m.unlock_tick(now + 20 + 1801, force=True)
    assert k["locked"] is False and "idle_since" not in k
    assert "idle" in rlog_text(m)

def test_idle_clock_restarts_when_the_kind_runs_again():
    m = load(); now = time.time()
    k = lock_by_failed_probe(m, now)
    with m.STATE: m.GJ.clear(); m.RUN.clear()
    clear_inbox(m)
    m.unlock_tick(now + 20, force=True)
    running(m, "a.py", t0=now + 100)
    m.unlock_tick(now + 900, force=True)
    assert "idle_since" not in k
    with m.STATE: m.GJ.clear(); m.RUN.clear()
    m.unlock_tick(now + 1000, force=True)
    m.unlock_tick(now + 1000 + 1700, force=True)
    assert k["locked"] is True                  # 1700 s idle since the restart, not 2680 s

def test_time_limit_does_not_unlock_while_the_resource_is_still_tight():
    m = load(); now = time.time()
    k = lock_by_failed_probe(m, now, free=3000.0)
    m.SIG["shared_mb"] = 800.0; m.SIG["shared_read"] = True
    free_vram(m, 3000.0 + 4096.0)               # free VRAM rose; this lock waits on shared memory
    m.mem_status = lambda: {"load": 40.0, "avail": 20000.0, "total": 32000.0}
    m.unlock_tick(now + 10 + 3601, force=True)
    assert k["locked"] is True and k["lock_needs"] == ["shared"]

def test_time_limit_unlocks_when_the_resource_cannot_be_read():
    m = load(); now = time.time()
    k = m.kstate(KIND); k["num_workers"] = 2
    running(m, "a.py", t0=now - 50); running(m, "b.py", t0=now - 40)
    m.gpu_sample = lambda: None
    assert m.overload("oom", "CUDA out of memory", now) == "b.py"
    assert k["locked"] is True and k.get("locked_free_pending") is True and "locked_free_vram_mb" not in k
    m.unlock_tick(now + 3590, force=True)
    assert k["locked"] is True
    m.unlock_tick(now + 3601, force=True)
    assert k["locked"] is False and "could not be read" in rlog_text(m)

def test_ram_lock_waits_for_available_ram_not_vram():
    m = load(); now = time.time()
    k = m.kstate(KIND); k["num_workers"] = 2
    running(m, "a.py", t0=now - 20); running(m, "b.py", t0=now - 10)
    free_vram(m, 8000.0)
    m.mem_status = lambda: {"load": 97.0, "avail": 400.0, "total": 32000.0}
    assert m.overload("swap", "system RAM at 97%", now) == "b.py"
    assert k["lock_needs"] == ["ram"] and k["locked_ram_avail_mb"] == 400.0
    free_vram(m, 8000.0 + 4096.0)
    m.unlock_tick(now + 30, force=True)
    assert k["locked"] is True
    m.unlock_tick(now + 3601, force=True)
    assert k["locked"] is True                                  # an hour does not raise workers while RAM is still short
    m.mem_status = lambda: {"load": 90.0, "avail": 400.0 + 2047.0, "total": 32000.0}
    m.unlock_tick(now + 3620, force=True)
    assert k["locked"] is True
    m.mem_status = lambda: {"load": 80.0, "avail": 400.0 + 2048.0, "total": 32000.0}
    m.unlock_tick(now + 3630, force=True)
    assert k["locked"] is False
    assert "available system RAM rose from 400 to 2448 MB" in rlog_text(m)

def test_shared_lock_waits_until_shared_memory_drops():
    m = load(); now = time.time()
    k = lock_by_failed_probe(m, now, free=3000.0)
    free_vram(m, 3000.0 + 4096.0)
    m.mem_status = lambda: {"load": 40.0, "avail": 20000.0, "total": 32000.0}
    m.SIG["shared_mb"] = 400.0                  # under the 512 MB trip line, still above the 256 MB unlock line
    m.unlock_tick(now + 40, force=True)
    assert k["locked"] is True
    m.SIG["shared_mb"] = 256.0
    m.unlock_tick(now + 50, force=True)
    assert k["locked"] is False
    assert "shared GPU memory fell from 800 to 256 MB" in rlog_text(m)

def test_cuda_lock_ignores_a_ram_increase():
    m = load(); now = time.time()
    k = lock_oom(m, now, free=3000.0)
    m.mem_status = lambda: {"load": 20.0, "avail": 30000.0, "total": 32000.0}
    m.SIG["shared_mb"] = 0.0
    free_vram(m, 3000.0)
    m.unlock_tick(now + 40, force=True)
    assert k["locked"] is True and k["lock_needs"] == ["free_vram"]
    free_vram(m, 3000.0 + 2048.0)
    m.unlock_tick(now + 50, force=True)
    assert k["locked"] is False

def test_a_later_signal_adds_its_resource():
    m = load(); now = time.time()
    k = m.kstate(KIND); k["num_workers"] = 3
    for i, n in enumerate(("a.py", "b.py", "c.py")): running(m, n, t0=now - 30 + i)
    m.mem_status = lambda: {"load": 97.0, "avail": 500.0, "total": 32000.0}
    free_vram(m, 4000.0)
    assert m.overload("swap", "system RAM at 97%", now) == "c.py"
    m.SIG["settle_until"] = 0.0
    with m.STATE: m.GJ.pop("c.py", None); m.KILLREQ.clear()
    assert m.overload("oom", "CUDA out of memory", now + 1) == "b.py"
    assert k["lock_needs"] == ["ram", "free_vram"] and k["locked_ram_avail_mb"] == 500.0 and k["locked_free_vram_mb"] == 4000.0
    m.mem_status = lambda: {"load": 50.0, "avail": 500.0 + 2048.0, "total": 32000.0}
    m.unlock_tick(now + 10, force=True)
    assert k["locked"] is True                               # RAM eased; free VRAM has not
    free_vram(m, 4000.0 + 2048.0)
    m.unlock_tick(now + 20, force=True)
    assert k["locked"] is False

def test_system_memory_oom_text_is_a_ram_lock():
    m = load(); now = time.time()
    running(m, "solo.py", t0=now - 5)
    m.mem_status = lambda: {"load": 97.0, "avail": 300.0, "total": 32000.0}
    m.overload("oom", "CUDA out of memory: requires more system memory", now)
    assert m.kstate(KIND)["lock_needs"] == ["ram"] and m.kstate(KIND)["locked_ram_avail_mb"] == 300.0
    m = load(); now = time.time()
    running(m, "solo.py", t0=now - 5)
    free_vram(m, 1500.0)
    m.overload("oom", "CUDA out of memory", now)
    assert m.kstate(KIND)["lock_needs"] == ["free_vram"] and m.kstate(KIND)["locked_free_vram_mb"] == 1500.0

def test_restart_reads_every_overload_since_the_lock():
    m = load(); now = time.time()
    log = os.path.join(m.home, "jobs", "runner.log")
    os.makedirs(os.path.dirname(log), exist_ok=True)
    def stamp(dt): return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now + dt))
    with open(log, "w", encoding="utf-8") as f:
        f.write("%s GPU OVERLOAD oom kind=%s: CUDA out of memory; from before this lock\n" % (stamp(-3600), KIND))
        f.write("%s GPU OVERLOAD swap kind=%s: system RAM at 97%% for 16s+\n" % (stamp(1), KIND))
        f.write("%s GPU OVERLOAD shared_spill kind=%s: 1800 MB shared GPU memory\n" % (stamp(2), KIND))
        f.write("%s GPU OVERLOAD AT FLOOR kind=%s: one worker (a.py) and still overloaded: system RAM at 97%%.\n" % (stamp(3), KIND))
    json.dump({"kinds": {KIND: {"num_workers": 5, "locked": True, "locked_at": now, "locked_free_vram_mb": 8743.0,
                                "locked_workers": 5}}, "requeues": {}}, open(m.WSTATE, "w"))
    os.environ["RUNNER_HOME"] = m.home
    src = open(RUNNER, encoding="utf-8").read(); src = src[:src.index("\nthreading.Thread(target=gpu_monitor")]
    m2 = type(sys)("jr_v604mig"); m2.__file__ = RUNNER; exec(compile(src, RUNNER, "exec"), m2.__dict__)
    k2 = m2.kstate(KIND)
    assert k2["lock_needs"] == ["ram", "shared"] and k2.get("locked_ram_pending") is True and k2.get("locked_shared_pending") is True
    assert "locked_free_vram_mb" not in k2 and k2["locked"] is True and k2["num_workers"] == 5
    saved = json.load(open(m2.WSTATE, encoding="utf-8"))
    assert saved["kinds"][KIND]["lock_needs"] == ["ram", "shared"]

def test_status_no_memory_is_a_ram_lock():
    m = load(); now = time.time()
    running(m, "solo.py", t0=now - 5)
    m.mem_status = lambda: {"load": 97.0, "avail": 300.0, "total": 32000.0}
    m.overload("oom", "exit code -1073741801 is STATUS_NO_MEMORY", now)
    assert m.kstate(KIND)["lock_needs"] == ["ram"] and m.kstate(KIND)["locked_ram_avail_mb"] == 300.0

def test_legacy_vram_baseline_stays_when_a_new_signal_arrives():
    m = load(); now = time.time()
    k = m.kstate(KIND)
    k.update(num_workers=2, locked=True, locked_at=now - 5, locked_free_vram_mb=1500.0, locked_workers=2)
    k.pop("lock_needs", None)
    running(m, "a.py", t0=now - 20); running(m, "b.py", t0=now - 10)
    m.mem_status = lambda: {"load": 97.0, "avail": 400.0, "total": 32000.0}
    assert m.overload("swap", "system RAM at 97%", now) == "b.py"
    assert k["lock_needs"] == ["free_vram", "ram"] and k["locked_free_vram_mb"] == 1500.0 and k["locked_ram_avail_mb"] == 400.0

def test_settle_records_a_new_resource_without_another_kill():
    m = load(); now = time.time()
    k = m.kstate(KIND); k["num_workers"] = 3
    for i, n in enumerate(("a.py", "b.py", "c.py")): running(m, n, t0=now - 30 + i)
    m.mem_status = lambda: {"load": 97.0, "avail": 500.0, "total": 32000.0}
    free_vram(m, 4000.0)
    assert m.overload("swap", "system RAM at 97%", now) == "c.py"
    assert m.overload("oom", "CUDA out of memory", now + 5) is None and not any(v == "b.py" for v in m.KILLREQ)
    assert k["lock_needs"] == ["ram", "free_vram"] and k["locked_free_vram_mb"] == 4000.0 and k["num_workers"] == 2
    assert "also waiting on free_vram while settling" in rlog_text(m)

def test_oom_baseline_uses_the_tighter_recent_free_vram():
    m = load(); now = time.time()
    k = m.kstate(KIND); k["num_workers"] = 2
    running(m, "a.py", t0=now - 20); running(m, "b.py", t0=now - 10)
    m.GPU_SAMPLES[:] = [{"t": now - 4, "free": 1200.0, "util": 40.0}, {"t": now - 2, "free": 900.0, "util": 40.0}]
    free_vram(m, 7000.0)   # the crashed process has already released its graphics memory
    assert m.overload("oom", "CUDA out of memory", now) == "b.py"
    assert k["lock_needs"] == ["free_vram"] and k["locked_free_vram_mb"] == 900.0

def test_shared_pending_does_not_adopt_zero():
    m = load(); now = time.time()
    k = m.kstate(KIND)
    k.update(num_workers=1, locked=True, locked_at=now, locked_workers=1, lock_needs=["shared"], locked_shared_pending=True)
    m.SIG["shared_mb"] = 0.0; m.SIG["shared_read"] = True
    running(m, "a.py", t0=now - 10)
    m.unlock_tick(now + 30, force=True)
    assert k["locked"] is True and k.get("locked_shared_pending") is True and "locked_shared_mb" not in k
    m.SIG["shared_mb"] = 800.0
    m.unlock_tick(now + 40, force=True)
    assert k["locked"] is True and k["locked_shared_mb"] == 800.0 and "locked_shared_pending" not in k
    m.SIG["shared_mb"] = 256.0
    m.unlock_tick(now + 50, force=True)
    assert k["locked"] is False

def test_tick_records_swap_and_oom_together():
    m = load(); now = time.time(); tick_setup(m, now)
    m.mem_status = lambda: {"load": 97.0, "avail": 400.0, "total": 32000.0}
    m.gpu_tick(now)   # swap timer starts
    lp = os.path.join(m.LOGS, "w0.log")
    with open(lp, "w") as f: f.write("start\n")
    m.LOGOFF["w0.py"] = os.path.getsize(lp)
    with open(lp, "a") as f: f.write("torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 2 GiB\n")
    assert m.gpu_tick(now + 16) == "w2.py"
    assert m.kstate(KIND)["lock_needs"] == ["ram", "free_vram"]

def test_lock_survives_restart_and_v600_backoff_fields_are_dropped():
    m = load(); now = time.time()
    json.dump({"kinds": {KIND: {"num_workers": 2, "probe_backoff_s": 240.0, "next_probe_at": now + 99, "locked": True,
                                "locked_at": now, "locked_free_vram_mb": 1000.0}}, "requeues": {}}, open(m.WSTATE, "w"))
    os.environ["RUNNER_HOME"] = m.home
    src = open(RUNNER, encoding="utf-8").read(); src = src[:src.index("\nthreading.Thread(target=gpu_monitor")]
    m2 = type(sys)("jr_v601b"); m2.__file__ = RUNNER; exec(compile(src, RUNNER, "exec"), m2.__dict__)
    k2 = m2.kstate(KIND)
    assert k2["locked"] is True and k2["locked_free_vram_mb"] == 1000.0 and k2["num_workers"] == 2
    assert "probe_backoff_s" not in k2 and "next_probe_at" not in k2

def test_oom_crash_counts_as_the_removed_worker():
    m = load(); now = time.time()
    k = m.kstate(KIND); k.update(num_workers=3, probing=True, probe_until=now + 30)
    running(m, "a.py", t0=now - 100); running(m, "b.py", t0=now - 90)   # c.py crashed and already left GJ
    v = m.overload("oom", "CUDA out of memory", now, kind=KIND, gone="c.py")
    assert v is None and not m.KILLREQ
    assert k["num_workers"] == 2 and k["locked"] is True and k["probing"] is False

def test_floor_warns_once_and_never_kills():
    m = load(); now = time.time()
    running(m, "solo.py", t0=now - 100)
    assert m.overload("spill", "Ollama spilled to CPU/RAM: big on :11434", now) is None
    assert m.overload("spill", "Ollama spilled to CPU/RAM: big on :11434", now + 30) is None
    assert not m.KILLREQ and m.kstate(KIND)["num_workers"] == 1
    assert [n[:2] for n in m.notes] == [("solo.py", "overload_floor")]
    assert "GPU OVERLOAD AT FLOOR" in rlog_text(m)
    assert m.overload("spill", "x", now + 700) is None and len(m.notes) == 2

def test_oom_crash_alone_is_a_floor_warning():
    m = load(); now = time.time()
    assert m.overload("oom", "CUDA out of memory", now, kind=KIND, gone="c.py") is None
    assert [n[:2] for n in m.notes] == [("c.py", "overload_floor")]

# ---- v6.0.2 passive GPU-saturation step-down ----
def sat_samples(m, now, util, secs=62.0):
    m.GPU_SAMPLES[:] = [{"t": now - i * 2.0, "util": util} for i in range(int(secs / 2.0) + 1)]

def sat_setup(m, now, n=3, util=98.0):
    k = m.kstate(KIND); k["num_workers"] = n
    for i in range(n): running(m, "s%d.py" % i, t0=now - 300 + i)
    m.CHANGED[KIND] = now - 300
    m.SAT_FROM.clear()
    sat_samples(m, now, util)
    return k

def finish_one(m, name):
    with m.STATE: m.GJ.pop(name, None); m.RUN.pop(name, None)

def test_passive_trim_after_60s_saturated_without_kill():
    m = load(); now = time.time()
    k = sat_setup(m, now, n=3)
    assert m.trim_tick(now) == KIND
    assert k["num_workers"] == 2 and k["trimmed_from"] == 3 and abs(k["trimmed_at"] - now) < 1e-6
    assert not m.KILLREQ and len(m.gpu_running(KIND)) == 3       # nothing killed
    assert "GPU SATURATION TRIM kind=" + KIND in rlog_text(m)
    sat_samples(m, now + 70, 98.0)
    assert m.trim_tick(now + 70) is None and k["num_workers"] == 2   # no second trim while the extra worker still runs

def test_no_trim_before_full_window_or_below_95_or_at_floor():
    m = load(); now = time.time()
    k = sat_setup(m, now, n=3)
    sat_samples(m, now, 98.0, secs=40.0)
    assert m.trim_tick(now) is None and k["num_workers"] == 3
    sat_samples(m, now, 92.0)
    assert m.trim_tick(now) is None and k["num_workers"] == 3
    m = load(); now = time.time()
    k = sat_setup(m, now, n=1)
    assert m.trim_tick(now) is None and k["num_workers"] == 1

def test_no_trim_in_probe_window_or_right_after_a_start():
    m = load(); now = time.time()
    k = sat_setup(m, now, n=3); k.update(probing=True, probe_until=now + 30)
    assert m.trim_tick(now) is None
    k.update(probing=False); m.CHANGED[KIND] = now - 10
    assert m.trim_tick(now) is None and k["num_workers"] == 3

def test_stays_at_n_minus_1_while_gpu_at_least_85():
    m = load(); now = time.time()
    k = sat_setup(m, now, n=3)
    assert m.trim_tick(now) == KIND
    finish_one(m, "s2.py")
    t = now + 100
    idle_gpu(m, t, util=90.0)
    ok, _, msg, _ = admit(m, "n.py", t)
    assert not ok and k["num_workers"] == 2, msg

def bounce(m, now, vram_locked):
    k = sat_setup(m, now, n=3)
    free_vram(m, 3000.0)
    if vram_locked:
        k.update(locked=True, locked_at=now - 500, locked_free_vram_mb=3000.0, locked_workers=3)
    assert m.trim_tick(now) == KIND and k["num_workers"] == 2
    finish_one(m, "s2.py")
    t = now + 100
    idle_gpu(m, t, util=60.0)
    ok, cat, msg, _ = admit(m, "n.py", t)
    return k, ok, cat, msg, t

def test_bounce_back_to_n_and_trim_lock_stops_oscillation():
    for vram_locked in (False, True):
        m = load(); now = time.time()
        k, ok, cat, msg, t = bounce(m, now, vram_locked)
        assert ok and cat == "probe" and k["num_workers"] == 3, (vram_locked, msg)
        assert k["trim_locked"] is True
        if vram_locked: assert k["locked"] is True and k["locked_workers"] == 3
        running(m, "n.py", t0=t)
        m.probe_tick(t + 61)
        m.CHANGED[KIND] = t - 300; m.SAT_FROM.clear()
        sat_samples(m, t + 200, 99.0)
        assert m.trim_tick(t + 200) is None and k["num_workers"] == 3, vram_locked

def test_locked_ceiling_blocks_probe_past_locked_workers():
    m = load(); now = time.time()
    free_vram(m, 3000.0)
    k = m.kstate(KIND); k.update(num_workers=3, locked=True, locked_at=now - 100, locked_free_vram_mb=3000.0, locked_workers=3)
    for i in range(3): running(m, "s%d.py" % i, t0=now - 300 + i)
    idle_gpu(m, now, util=50.0)
    ok, _, msg, _ = admit(m, "x.py", now)
    assert not ok and "ceiling locked" in msg and k["num_workers"] == 3

def test_trim_lock_clears_after_1h_or_30min_idle():
    m = load(); now = time.time()
    k, ok, cat, msg, t = bounce(m, now, False)
    assert k["trim_locked"] is True
    running(m, "n.py", t0=t)
    m.unlock_tick(t + 3590, force=True)
    assert k["trim_locked"] is True
    m.unlock_tick(t + 3601, force=True)
    assert not k.get("trim_locked") and "trimmed_from" not in k
    assert "GPU TRIM UNLOCK kind=" + KIND in rlog_text(m)
    m = load(); now = time.time()
    k, ok, cat, msg, t = bounce(m, now, False)
    with m.STATE: m.GJ.clear(); m.RUN.clear()
    clear_inbox(m)
    m.unlock_tick(t + 10, force=True)
    m.unlock_tick(t + 10 + 1801, force=True)
    assert not k.get("trim_locked")

def test_overload_clears_trim_state_and_sets_locked_workers():
    m = load(); now = time.time()
    k, ok, cat, msg, t = bounce(m, now, False)
    assert k["trim_locked"] is True
    running(m, "n.py", t0=t)
    m.SIG["settle_until"] = 0.0
    m.overload("swap", "system RAM at 97%", t + 70)
    assert "trim_locked" not in k and "trimmed_from" not in k
    assert k["locked"] is True and k["locked_workers"] == k["num_workers"] == 2

# ---- the monitor's signals ----
def tick_setup(m, now, n=3):
    m.kstate(KIND)["num_workers"] = n
    for i in range(n): running(m, "w%d.py" % i, t0=now - 100 + i)
    m.gpu_sample = lambda: {"used": 1000.0, "free": 23000.0, "total": 24000.0, "util": 50.0}
    m.mem_status = lambda: {"load": 50.0, "avail": 8000.0, "total": 32000.0}
    m.shared_gpu_by_pid = lambda: {}

def test_tick_ram_swap_sustained_kills_newest():
    m = load(); now = time.time(); tick_setup(m, now)
    m.mem_status = lambda: {"load": 97.0, "avail": 500.0, "total": 32000.0}
    assert m.gpu_tick(now) is None and m.gpu_tick(now + 10) is None
    assert m.gpu_tick(now + 16) == "w2.py"
    assert m.kstate(KIND)["num_workers"] == 2
    with m.STATE: assert m.JERR["w0.py"]["swap"].startswith("system RAM at 97%")

def test_tick_brief_ram_peak_is_ignored():
    m = load(); now = time.time(); tick_setup(m, now)
    loads = iter([97.0, 97.0, 80.0, 97.0, 97.0])
    m.mem_status = lambda: {"load": next(loads), "avail": 500.0, "total": 32000.0}
    for t in (0, 8, 10, 12, 20): assert m.gpu_tick(now + t) is None

def test_tick_shared_gpu_memory_spill_kills_newest():
    m = load(); now = time.time(); tick_setup(m, now)
    with m.STATE: m.RPID.update({"w0.py": 100, "w1.py": 200, "w2.py": 300})
    m.process_parents = lambda: {101: 100, 301: 300}
    m.shared_gpu_by_pid = lambda: {101: 300.0, 301: 400.0, 999: 5000.0}   # pid 999 is outside the jobs: not counted
    assert m.gpu_tick(now) is None
    assert m.SIG["shared_mb"] == 700.0
    assert m.gpu_tick(now + 16) == "w2.py"
    m.shared_gpu_by_pid = lambda: {101: 100.0}
    assert m.gpu_tick(now + 40) is None and m.kstate(KIND)["num_workers"] == 2

def test_tick_new_ollama_spill_counts_once():
    m = load(); now = time.time(); tick_setup(m, now)
    m.SIG["ol_base"] = {"old on :11434 (1.0 of 2.0 GB on GPU)"}
    m.ollama_spills = lambda: {"old on :11434 (1.0 of 2.0 GB on GPU)", "goose on :11435 (1.0 of 9.0 GB on GPU)"}
    assert m.gpu_tick(now) is None                      # pre-existing 11434 spill and 11435 spills are not signals
    m.ollama_spills = lambda: {"big on :11434 (4.0 of 9.0 GB on GPU)"}
    assert m.gpu_tick(now + 10) == "w2.py"
    assert m.gpu_tick(now + 40) is None and m.kstate(KIND)["num_workers"] == 2

def test_tick_oom_text_kills_newest():
    m = load(); now = time.time(); tick_setup(m, now)
    lp = os.path.join(m.LOGS, "w0.log")
    with open(lp, "w") as f: f.write("start\n")
    m.LOGOFF["w0.py"] = os.path.getsize(lp)
    with open(lp, "a") as f: f.write("torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 2 GiB\n")
    assert m.gpu_tick(now) == "w2.py"
    with m.STATE: assert "oom" in m.JERR["w0.py"] and "oom" not in m.JERR.get("w1.py", {})

def test_tick_without_gpu_jobs_clears_signals():
    m = load(); now = time.time()
    m.SIG.update(swap_since=now, shared_mb=900.0)
    assert m.gpu_tick(now) is None and m.SIG["swap_since"] is None and m.SIG["shared_mb"] == 0.0

# ---- one kind at a time, unknown kind, requeue cap, Goose ----
def test_one_active_gpu_kind_at_a_time():
    m = load(); now = time.time()
    other = "# runner-lane: gpu\n# runner-kind: whisper\n"
    running(m, "a.py", t0=now)
    ok, cat, msg, _ = admit(m, "w.py", now, text=other)
    assert not ok and cat == "kind" and KIND in msg
    with m.STATE: m.GJ.clear(); m.RUN.clear()
    ok, _, _, info = admit(m, "w.py", now, text=other)
    assert ok and info[0] == "whisper"
    running(m, "w.py", kind="whisper", t0=now)
    ok, cat, _, _ = admit(m, "b.py", now)
    assert not ok and cat == "kind"

def test_unknown_kind_runs_one_at_a_time():
    m = load(); now = time.time()
    plain = "# runner-lane: gpu\nprint('no kind')\n"
    ok, _, _, info = admit(m, "u1.py", now, text=plain)
    assert ok and info[0] == "unknown"
    running(m, "u1.py", kind="unknown", t0=now - 100); idle_gpu(m, now, kind="unknown")
    ok, _, msg, _ = admit(m, "u2.py", now, text=plain)
    assert not ok and "one job at a time" in msg

def test_requeue_cap():
    m = load()
    assert [m.requeue_take("j.py") for _ in range(4)] == [True, True, True, False]
    m.requeue_clear("j.py")
    assert m.requeue_take("j.py") is True

def test_notify_status_for_shared_spill():
    m = load(); sent = []
    m.threading = type(sys)("t"); m.threading.Thread = lambda target, args, daemon: type("T", (), {"start": lambda self: sent.append(json.loads(args[1]))})()
    m.notify("x.py", "gpu", 0, None, 5, "l", "always", {"shared_spill": "640 MB"}, KIND)
    assert sent and sent[0]["status"] == "shared_spill"

def test_goose_hold_still_applies():
    m = load()
    with m.STATE: m.GOOSE_OWN.add("own.py")
    assert "Goose run started by own.py" in m.goose_hold_reason("x.py")
    with m.STATE: m.GOOSE_OWN.clear()
    m.GOOSE_CACHE.update(t=time.time(), models=["chat:latest"], err=None, idle=1.0)
    assert "11435" in m.goose_hold_reason("x.py")
    m.GOOSE_CACHE.update(idle=10.0)
    assert m.goose_hold_reason("x.py") is None

def test_kind_key_role_and_model_unchanged():
    tags = {"models": [{"name": "example-vision:latest", "model": "example-vision:latest", "digest": "sha256:ab12cd34ef56" + "0" * 52}]}
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            b = json.dumps(tags).encode(); self.send_response(200); self.end_headers(); self.wfile.write(b)
    srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        m = load({"RUNNER_OLLAMA_TAGS_URL": "http://127.0.0.1:%d/api/tags" % srv.server_address[1]})
        def key(n, t): return m.job_kind(job(m, n, t))[0]
        assert key("a.py", "# runner-kind: vision:p4\n# runner-role: load\n") == "vision:p4:load"
        assert key("b.py", "# runner-kind: vision:p4\n# runner-role: loader\n") == "vision:p4"
        assert key("c.py", "# runner-role: worker\nfrom faster_whisper import WhisperModel\n") == "whisper:worker"
        assert key("d.py", "# runner-kind: vision:p4\n# runner-role: worker\n# runner-model: example-vision\n") == "vision:p4:worker@ab12cd34ef56"
        mf = os.path.join(m.home, "w.bin"); open(mf, "wb").write(b"weights")
        k = key("e.py", "# runner-kind: whisper\n# runner-model-file: %s\n" % mf)
        assert k.startswith("whisper@") and len(k) == len("whisper@") + 12
    finally:
        srv.shutdown()

def test_last_kind_stays_active_while_its_jobs_wait():
    m = load(); now = time.time()
    other = "# runner-lane: gpu\n# runner-kind: whisper\n"
    ok, _, _, _ = admit(m, "a.py", now)
    assert ok and m.ACTIVE["kind"] == KIND
    job(m, "b.py")                                  # another job of the active kind waits in the inbox
    ok, cat, msg, _ = admit(m, "w.py", now, text=other)
    assert not ok and cat == "kind" and "while its queued jobs wait" in msg
    os.remove(os.path.join(m.home, "jobs", "inbox", "b.py")); os.remove(os.path.join(m.home, "jobs", "inbox", "a.py"))
    ok, _, _, info = admit(m, "w.py", now, text=other)
    assert ok and info[0] == "whisper"

def test_sticky_kind_does_not_deadlock_on_a_chain():
    m = load(); now = time.time()
    ok, _, _, _ = admit(m, "a.py", now); os.remove(os.path.join(m.home, "jobs", "inbox", "a.py"))
    job(m, "b.py", JOB + "# runner-after: load.py\n")   # waits on a queued job of another kind
    ok, _, _, info = admit(m, "load.py", now, text="# runner-lane: gpu\n# runner-kind: whisper\n")
    assert ok and info[0] == "whisper"

# ---- end to end ----
def run_runner(home, jobs, until, timeout=90, extra=None):
    inbox = os.path.join(home, "jobs", "inbox"); os.makedirs(inbox, exist_ok=True)
    for i, (n, body) in enumerate(jobs):
        p = os.path.join(inbox, n)
        with open(p, "w", encoding="utf-8") as f: f.write(body)
        ts = time.time() - 30 + i; os.utime(p, (ts, ts))
    env = dict(os.environ); env.update(BASE_ENV); env.update(extra or {})
    env.update({"RUNNER_HOME": home, "RUNNER_BUILD_PATH": os.path.join(home, "none.md"), "RUNNER_SHARED_SPILL_MB": "0"})
    pr = subprocess.Popen([sys.executable, RUNNER], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log = os.path.join(home, "jobs", "runner.log"); deadline = time.time() + timeout
    try:
        while time.time() < deadline:
            time.sleep(1)
            txt = open(log, encoding="utf-8", errors="replace").read() if os.path.exists(log) else ""
            if until(txt): break
    finally:
        time.sleep(1); pr.terminate()
        try: pr.wait(10)
        except Exception: pr.kill()
    return open(log, encoding="utf-8", errors="replace").read() if os.path.exists(log) else ""

def test_e2e_one_kind_at_a_time_and_state_file():
    home = tempfile.mkdtemp(prefix="v600_e2e_"); HOMES.append(home)
    hdr = "# runner-lane: gpu\n# runner-kind: %s\n# runner-readonly: yes\n# runner-notify: never\nimport time\ntime.sleep(2)\n"
    jobs = [("d1.py", hdr % "other:dry"), ("x1.py", hdr % "other:alt"), ("d2.py", hdr % "other:dry")]
    txt = run_runner(home, jobs, lambda t: t.count(" done ") >= 3)
    lines = txt.splitlines()
    starts = [re.search(r" start (\S+) \(timeout", l).group(1) for l in lines if re.search(r" start \S+ \(timeout", l)]
    assert starts == ["d1.py", "d2.py", "x1.py"], starts
    assert "gpu kind other:dry is active" in txt and "gpu lane v6.0.4" in txt
    st = json.load(open(os.path.join(home, "gpu_workers.json")))
    assert st["kinds"]["other:dry"]["num_workers"] == 1 and st["kinds"]["other:alt"]["num_workers"] == 1

def test_e2e_oom_crash_is_requeued_then_succeeds():
    home = tempfile.mkdtemp(prefix="v600_oom_"); HOMES.append(home)
    flagf = os.path.join(home, "crashed_once").replace("\\", "/")
    body = ("# runner-lane: gpu\n# runner-kind: other:dry\n# runner-readonly: yes\n# runner-notify: always\nimport os, sys\n"
            "if not os.path.exists(%r):\n    open(%r, 'w').close(); print('CUDA out of memory. Tried to allocate 2 GiB', flush=True); sys.exit(1)\n"
            "print('ok')\n") % (flagf, flagf)
    txt = run_runner(home, [("o1.py", body)], lambda t: t.count("done o1.py") >= 2)
    assert "requeued o1.py (crashed with an out-of-memory error)" in txt
    assert "notify o1.py: skipped, the job was requeued" in txt
    assert txt.count("done o1.py") == 2 and "done o1.py exit 0" in txt
    jl = open(os.path.join(home, "jobs", "logs", "o1.log"), encoding="utf-8").read()
    assert "REQUEUED (runner)" in jl and jl.rstrip().endswith("EXIT CODE 0")
    st = json.load(open(os.path.join(home, "gpu_workers.json")))
    assert "o1.py" not in st["requeues"]

if __name__ == "__main__":
    fails = 0; names = [n for n in sorted(globals()) if n.startswith("test_")]
    for n in names:
        try: globals()[n](); print("PASS", n)
        except Exception as e:
            fails += 1; print("FAIL", n, type(e).__name__, e)
    teardown_module()
    print("%d of %d passed" % (len(names) - fails, len(names)))
    sys.exit(1 if fails else 0)
