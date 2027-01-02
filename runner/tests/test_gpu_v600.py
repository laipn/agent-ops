"""Tests for runner v6.1.7: the per-kind adaptive num_workers loop of the gpu lane.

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
            "RUNNER_FAKE_RAM_LOAD": "10", "RUNNER_FAKE_CPU_LOAD": "10",
            "RUNNER_GOOSE_PS_URL": "http://127.0.0.1:9/api/ps", "RUNNER_NOTIFY_URL": "http://127.0.0.1:9/",
            "RUNNER_OLLAMA_TAGS_URL": "http://127.0.0.1:9/api/tags", "RUNNER_OLLAMA_FAKE": "1"}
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
    m.OL.STATE.update(slots=None, model=None, size=10e9, size_vram=10e9, restarts=0, loads=0)
    m.OLLAMA_HOLD["on"] = False; m.OLLAMA_HOLD["why"] = ""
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
    assert m.VER == "v6.1.7"
    assert m.LANE_LIMITS["resolve"] == 1
    assert m.LANE_LIMITS["cpu"] == (os.cpu_count() or 1)
    assert (m.SAT_UTIL, m.SAT_WINDOW_S) == (99.0, 60.0)
    assert (m.GPU_MAX_WORKERS, m.PROBE_COOLDOWN_S, m.PROBE_WINDOW_S) == (64, 30.0, 60.0)
    assert (m.UNLOCK_JUMP_MB, m.UNLOCK_IDLE_S, m.UNLOCK_AFTER_S) == (2048.0, 1800.0, 900.0)
    assert not hasattr(m, "PROBE_BASE_S") and not hasattr(m, "PROBE_MAX_S")
    assert (m.UTIL_FULL, m.UTIL_WINDOW_S, m.SHARED_MB, m.SHARED_S, m.SWAP_LOAD, m.SWAP_S, m.CPU_LOAD) == (99.0, 20.0, 512.0, 16.0, 95.0, 16.0, 95.0)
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
    running(m, "a.py", t0=now - 100); idle_gpu(m, now, util=99.5)
    ok, cat, msg, _ = admit(m, "b.py", now)
    assert not ok and "full" in msg and m.kstate(KIND)["num_workers"] == 1

def test_no_probe_on_a_momentary_dip():
    m = load(); now = time.time()
    running(m, "a.py", t0=now - 100); idle_gpu(m, now, util=100.0)
    m.GPU_SAMPLES[0]["util"] = 92.0         # one low sample; the window average stays full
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
    for setup in ({"shared_mb": 600.0}, {"swap_since": 1.0, "ram_load": 95.0}, {"ol_new": ["m on :11434 (4.0 of 9.0 GB on GPU)"]}):
        m = load(); now = time.time()
        running(m, "a.py", t0=now - 100); idle_gpu(m, now); m.SIG.update(setup)
        ok, _, msg, _ = admit(m, "b.py", now)
        assert not ok and "overloaded" in msg, (setup, msg)

def test_cpu_does_not_block_gpu_probe():
    m = load(); now = time.time()
    running(m, "a.py", t0=now - 100); idle_gpu(m, now)
    m.SIG.update({"cpu_since": 1.0, "cpu_load": 95.0})
    m.cpu_status = lambda: 95.0
    assert m.overload_now() is None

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
    v = m.overload("swap", "system RAM at 99%", now)
    assert v == "c.py" and "c.py" in m.KILLREQ
    assert k["num_workers"] == 2 and k["locked"] is True and k["locked_free_vram_mb"] == 20000.0 and abs(k["locked_at"] - now) < 1e-6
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

def lock_by_failed_probe(m, t, free=3000.0, status="spill"):
    """Probe 1 -> 2 at time t, then an overload during the window: back to 1 and locked."""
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
    assert m.overload(status, "spill", t + 10) == "p.py"
    with m.STATE: m.GJ.pop("p.py", None); m.KILLREQ.clear()
    return k

def test_failed_probe_locks_the_ceiling():
    m = load(); now = time.time()
    k = lock_by_failed_probe(m, now)
    assert k["num_workers"] == 1 and k["probing"] is False and k["locked"] is True
    assert k["locked_free_vram_mb"] == 3000.0 and abs(k["locked_at"] - (now + 10)) < 1e-6
    assert "ceiling locked" in rlog_text(m)

def test_overload_without_probe_locks_too():
    m = load(); now = time.time()
    k = m.kstate(KIND); k["num_workers"] = 3
    for i, n in enumerate(("a.py", "b.py", "c.py")): running(m, n, t0=now - 100 + i)
    free_vram(m, 1500.0)
    assert m.overload("swap", "system RAM at 99%", now) == "c.py"
    assert k["locked"] is True and k["locked_free_vram_mb"] == 1500.0 and k["num_workers"] == 2

def test_floor_overload_locks_too():
    m = load(); now = time.time()
    running(m, "solo.py", t0=now - 100)
    m.overload("spill", "Ollama spilled", now)
    assert m.kstate(KIND)["locked"] is True

def test_locked_kind_never_probes_while_free_vram_has_not_jumped():
    m = load(); now = time.time()
    k = lock_by_failed_probe(m, now)
    for dt in (100, 300, 600, 850):
        t = now + dt
        free_vram(m, 3000.0 + 1500.0)          # +1.5 GB: not enough
        idle_gpu(m, t)
        m.unlock_tick(t, force=True)
        ok, _, msg, _ = admit(m, "q.py", t)
        assert not ok and "ceiling locked" in msg, (dt, msg)
        assert k["locked"] is True and k["num_workers"] == 1
    # filling up to num_workers is still allowed while locked
    with m.STATE: m.GJ.clear(); m.RUN.clear()
    ok, cat, _, _ = admit(m, "r.py", now + 860)
    assert ok and cat == "fit"

def test_unlock_when_free_vram_jumps_2gb():
    m = load(); now = time.time()
    k = lock_by_failed_probe(m, now, free=3000.0)
    free_vram(m, 3000.0 + 2047.0)
    m.unlock_tick(now + 60, force=True)
    assert k["locked"] is True
    free_vram(m, 3000.0 + 2048.0)
    m.unlock_tick(now + 80, force=True)
    assert k["locked"] is False and "locked_free_vram_mb" not in k and "locked_at" not in k
    assert k["num_workers"] == 1
    assert "GPU UNLOCK kind=" + KIND in rlog_text(m)
    idle_gpu(m, now + 100)
    ok, cat, msg, _ = admit(m, "q.py", now + 100)
    assert ok and cat == "probe", msg

def test_unlock_after_30min_idle():
    m = load({"RUNNER_UNLOCK_AFTER_S": "100000"}); now = time.time()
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
    m = load({"RUNNER_UNLOCK_AFTER_S": "100000"}); now = time.time()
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

def test_unlock_15m_after_lock_even_while_batch_runs():
    m = load(); now = time.time()
    k = lock_by_failed_probe(m, now, free=3000.0)
    free_vram(m, 3000.0)                        # no jump; a.py keeps running and jobs stay queued
    m.unlock_tick(now + 10 + 890, force=True)
    assert k["locked"] is True
    m.unlock_tick(now + 10 + 901, force=True)
    assert k["locked"] is False
    assert "time limit" in rlog_text(m)
    idle_gpu(m, now + 3700)
    ok, cat, msg, _ = admit(m, "q.py", now + 3700)
    assert ok and cat == "probe", msg

VKIND = "vision:fa:worker"

def fake_shared(m, pid_mb):
    path = os.path.join(m.home, "shared.json")
    with open(path, "w", encoding="utf-8") as f: json.dump(pid_mb, f)
    os.environ["RUNNER_FAKE_SHARED_FILE"] = path

def lock_shared(m, now, free=3000.0):
    k = m.kstate(VKIND); k["num_workers"] = 2
    running(m, "v1.py", kind=VKIND, t0=now - 100)
    running(m, "v2.py", kind=VKIND, t0=now - 90)
    with m.STATE: m.RPID["v1.py"] = 101; m.RPID["v2.py"] = 102
    free_vram(m, free)
    assert m.overload("shared_spill", "spill", now) == "v2.py"
    with m.STATE: m.GJ.pop("v2.py", None); m.RUN.pop("v2.py", None); m.RPID.pop("v2.py", None); m.KILLREQ.clear()
    return k

def test_shared_spill_records_locked_reason():
    m = load(); now = time.time()
    k = lock_shared(m, now)
    assert k["locked"] is True and k["locked_reason"] == "shared_spill"

def test_shared_lock_does_not_unlock_on_free_vram_jump():
    m = load(); now = time.time()
    k = lock_shared(m, now, free=3000.0)
    fake_shared(m, {"101": 800.0})
    free_vram(m, 3000.0 + 4096.0)
    m.unlock_tick(now + 60, force=True)
    assert k["locked"] is True
    ok, _, msg, _ = admit(m, "q.py", now + 60, text="# runner-lane: gpu\n# runner-kind: vision:fa\n# runner-role: worker\n# runner-readonly: yes\n")
    assert not ok and "shared-memory lock" in msg, msg

def test_shared_lock_unlocks_when_vision_jobs_stay_at_or_under_512_for_16s():
    m = load(); now = time.time()
    k = lock_shared(m, now, free=3000.0)
    fake_shared(m, {"101": 400.0})
    free_vram(m, 3000.0)
    m.unlock_tick(now + 1, force=True)
    assert k["locked"] is True and abs(k["shared_ok_since"] - (now + 1)) < 1e-6
    m.unlock_tick(now + 1 + 15, force=True)
    assert k["locked"] is True
    m.unlock_tick(now + 1 + 16, force=True)
    assert k["locked"] is False and "locked_reason" not in k and "shared_ok_since" not in k
    assert "shared GPU memory" in rlog_text(m)

def test_shared_lock_clock_resets_when_shared_memory_rises_again():
    m = load(); now = time.time()
    k = lock_shared(m, now)
    fake_shared(m, {"101": 400.0})
    m.unlock_tick(now + 1, force=True)
    fake_shared(m, {"101": 800.0})
    m.unlock_tick(now + 10, force=True)
    assert k["locked"] is True and "shared_ok_since" not in k
    fake_shared(m, {"101": 400.0})
    m.unlock_tick(now + 11, force=True)
    m.unlock_tick(now + 11 + 16, force=True)
    assert k["locked"] is False

def test_shared_lock_treats_no_vision_job_as_zero():
    m = load(); now = time.time()
    k = lock_shared(m, now, free=3000.0)
    with m.STATE: m.GJ.clear(); m.RUN.clear(); m.RPID.clear()
    free_vram(m, 3000.0)
    m.unlock_tick(now + 1, force=True)
    assert k["locked"] is True
    m.unlock_tick(now + 1 + 16, force=True)
    assert k["locked"] is False
    assert "0 MB shared GPU memory" in rlog_text(m)

def test_shared_lock_keeps_30min_idle_and_15m_unlocks():
    m = load({"RUNNER_UNLOCK_AFTER_S": "100000"}); now = time.time()
    k = lock_shared(m, now)
    with m.STATE: m.GJ.clear(); m.RUN.clear(); m.RPID.clear()
    running(m, "other.py", kind="vision:p1:worker", t0=now)
    with m.STATE: m.RPID["other.py"] = 201
    fake_shared(m, {"201": 800.0})          # another vision kind still spills, so the 16s rule stays shut
    clear_inbox(m)
    m.unlock_tick(now + 20, force=True)
    assert k["locked"] is True and abs(k["idle_since"] - (now + 20)) < 1e-6
    m.unlock_tick(now + 20 + 1790, force=True)
    assert k["locked"] is True
    m.unlock_tick(now + 20 + 1801, force=True)
    assert k["locked"] is False
    assert "idle" in rlog_text(m)
    m = load(); now = time.time()
    k = lock_shared(m, now, free=3000.0)
    fake_shared(m, {"101": 800.0})
    free_vram(m, 3000.0)
    m.unlock_tick(now + 890, force=True)
    assert k["locked"] is True
    m.unlock_tick(now + 901, force=True)
    assert k["locked"] is False
    assert "time limit" in rlog_text(m)

def test_cpu_lock_unlocks_at_once():
    m = load(); now = time.time()
    k = m.kstate(KIND)
    k.update({"num_workers": 1, "locked": True, "locked_at": now, "locked_reason": "cpu",
              "locked_free_vram_mb": 3000.0, "locked_workers": 1})
    m.unlock_tick(now + 1, force=True)
    assert k["locked"] is False and "locked_reason" not in k
    assert "CPU cap no longer locks" in rlog_text(m)

def test_ollama_spill_lock_still_unlocks_on_free_vram_jump():
    m = load(); now = time.time()
    k = lock_by_failed_probe(m, now, free=3000.0, status="spill")
    assert k["locked_reason"] == "spill"
    free_vram(m, 3000.0 + 2048.0)
    m.unlock_tick(now + 80, force=True)
    assert k["locked"] is False
    assert "free VRAM rose" in rlog_text(m)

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

def sat_setup(m, now, n=3, util=99.5):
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
    sat_samples(m, now + 70, 99.5)
    assert m.trim_tick(now + 70) is None and k["num_workers"] == 2   # no second trim while the extra worker still runs

def test_no_trim_before_full_window_or_below_95_or_at_floor():
    m = load(); now = time.time()
    k = sat_setup(m, now, n=3)
    sat_samples(m, now, 99.5, secs=40.0)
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
    idle_gpu(m, t, util=99.0)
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

def test_trim_lock_clears_after_15m_or_30min_idle():
    m = load(); now = time.time()
    k, ok, cat, msg, t = bounce(m, now, False)
    assert k["trim_locked"] is True
    running(m, "n.py", t0=t)
    m.unlock_tick(t + 890, force=True)
    assert k["trim_locked"] is True
    m.unlock_tick(t + 901, force=True)
    assert not k.get("trim_locked") and "trimmed_from" not in k
    assert "GPU TRIM UNLOCK kind=" + KIND in rlog_text(m)
    m = load({"RUNNER_UNLOCK_AFTER_S": "100000"}); now = time.time()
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
    m.overload("swap", "system RAM at 99%", t + 70)
    assert "trim_locked" not in k and "trimmed_from" not in k
    assert k["locked"] is True and k["locked_workers"] == k["num_workers"] == 2

# ---- the monitor's signals ----
def tick_setup(m, now, n=3):
    m.kstate(KIND)["num_workers"] = n
    for i in range(n): running(m, "w%d.py" % i, t0=now - 100 + i)
    m.gpu_sample = lambda: {"used": 1000.0, "free": 23000.0, "total": 24000.0, "util": 50.0}
    m.mem_status = lambda: {"load": 50.0, "avail": 8000.0, "total": 32000.0}
    m.cpu_status = lambda: 50.0
    m.shared_gpu_by_pid = lambda: {}

def test_tick_ram_swap_sustained_kills_newest():
    m = load(); now = time.time(); tick_setup(m, now)
    m.mem_status = lambda: {"load": 95.0, "avail": 500.0, "total": 32000.0}
    assert m.gpu_tick(now) is None and m.gpu_tick(now + 10) is None
    assert m.gpu_tick(now + 16) == "w2.py"
    assert m.kstate(KIND)["num_workers"] == 2
    with m.STATE: assert m.JERR["w0.py"]["swap"].startswith("system RAM at 95%")

def test_tick_brief_ram_peak_is_ignored():
    m = load(); now = time.time(); tick_setup(m, now)
    cur = {"load": 50.0}
    m.mem_status = lambda: {"load": cur["load"], "avail": 500.0, "total": 32000.0}
    for t, pct in ((0, 95.0), (8, 95.0), (10, 80.0), (12, 95.0), (20, 95.0)):
        cur["load"] = pct
        assert m.gpu_tick(now + t) is None

def test_tick_cpu_sustained_does_not_kill_gpu_jobs():
    m = load(); now = time.time(); tick_setup(m, now)
    m.cpu_status = lambda: 95.0
    assert m.gpu_tick(now) is None and m.gpu_tick(now + 10) is None
    assert m.gpu_tick(now + 16) is None
    assert m.kstate(KIND)["num_workers"] == 3
    with m.STATE: assert "w2.py" not in m.KILLREQ

def test_tick_brief_cpu_peak_is_ignored():
    m = load(); now = time.time(); tick_setup(m, now)
    cur = {"load": 50.0}
    m.cpu_status = lambda: cur["load"]
    for t, pct in ((0, 95.0), (8, 95.0), (10, 80.0), (12, 95.0), (20, 95.0)):
        cur["load"] = pct
        assert m.gpu_tick(now + t) is None

def test_admit_waits_when_ram_is_at_the_cap():
    m = load(); now = time.time()
    m.mem_status = lambda: {"load": 95.0, "avail": 500.0, "total": 32000.0}
    ok, cat, msg, _ = admit(m, "a.py", now)
    assert not ok and cat == "full" and "RAM" in msg, msg

def test_gpu_admit_starts_when_cpu_is_at_the_cap():
    m = load(); now = time.time()
    m.cpu_status = lambda: 95.0
    ok, cat, msg, _ = admit(m, "a.py", now)
    assert ok and cat == "fit", msg

def test_cpu_cap_kills_cpu_job_and_leaves_gpu_jobs():
    m = load(); now = time.time(); tick_setup(m, now)
    with m.STATE: m.RUN["cpu_work.py"] = "cpu"
    m.cpu_status = lambda: 95.0
    assert m.gpu_tick(now) is None
    assert m.gpu_tick(now + 16) is None
    assert m.kstate(KIND)["num_workers"] == 3
    with m.STATE:
        assert "cpu_work.py" in m.KILLREQ
        assert "w2.py" not in m.KILLREQ

def test_host_cap_kills_newest_cpu_job_when_no_gpu_job_runs():
    m = load(); now = time.time()
    with m.STATE: m.RUN["old.py"] = "cpu"; m.RUN["new.py"] = "cpu"
    m.mem_status = lambda: {"load": 50.0, "avail": 8000.0, "total": 32000.0}
    m.cpu_status = lambda: 95.0
    assert m.gpu_tick(now) is None
    assert m.gpu_tick(now + 16) == "new.py"
    assert "new.py" in m.KILLREQ and "old.py" not in m.KILLREQ

def test_pause_gaming_hold_is_named():
    m = load()
    assert m.is_pause_gaming_hold("bm_agentops_pause_gaming_20261225c.py")
    assert m.is_pause_gaming_hold("PAUSE_GAMING.py")
    assert not m.is_pause_gaming_hold("bm_fa_feed_v613.py")
    assert m.SWAP_LOAD == 95.0 and m.CPU_LOAD == 95.0

def test_admit_allows_pause_gaming_hold_when_cpu_or_ram_is_at_the_cap():
    m = load(); now = time.time()
    m.cpu_status = lambda: 98.0
    ok, cat, msg, _ = admit(m, "bm_agentops_pause_gaming_hold.py", now)
    assert ok and cat == "fit", msg
    m = load(); now = time.time()
    m.mem_status = lambda: {"load": 98.0, "avail": 500.0, "total": 32000.0}
    ok, cat, msg, _ = admit(m, "bm_agentops_pause_gaming_hold.py", now)
    assert ok and cat == "fit", msg

def test_host_cap_does_not_kill_pause_gaming_hold():
    m = load(); now = time.time()
    with m.STATE: m.RUN["bm_agentops_pause_gaming_hold.py"] = "exclusive"
    m.mem_status = lambda: {"load": 50.0, "avail": 8000.0, "total": 32000.0}
    m.cpu_status = lambda: 98.0
    assert m.gpu_tick(now) is None
    assert m.gpu_tick(now + 16) is None
    assert "bm_agentops_pause_gaming_hold.py" not in m.KILLREQ

def test_host_cap_kills_other_job_and_leaves_pause_gaming_hold():
    m = load(); now = time.time()
    with m.STATE:
        m.RUN["work.py"] = "cpu"
        m.RUN["bm_agentops_pause_gaming_hold.py"] = "exclusive"
    m.mem_status = lambda: {"load": 50.0, "avail": 8000.0, "total": 32000.0}
    m.cpu_status = lambda: 98.0
    assert m.gpu_tick(now) is None
    assert m.gpu_tick(now + 16) == "work.py"
    assert "work.py" in m.KILLREQ and "bm_agentops_pause_gaming_hold.py" not in m.KILLREQ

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
        assert key("a.py", "# runner-kind: vision:p4\n# runner-role: load\n") == "vision:p4"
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
def run_runner(home, jobs, until, timeout=180, extra=None):
    if os.name == "nt":
        dest = os.path.join(home, ".venv")
        dest_scripts = os.path.join(dest, "Scripts")
        src_scripts = os.path.dirname(sys.executable)
        if not os.path.exists(os.path.join(dest_scripts, "python.exe")):
            os.makedirs(dest, exist_ok=True)
            try: os.symlink(src_scripts, dest_scripts, target_is_directory=True)
            except OSError:
                subprocess.check_call(["cmd", "/c", "mklink", "/J", dest_scripts, src_scripts], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # Junctioned Scripts still needs pyvenv.cfg beside .venv, or python.exe exits 106.
        cfg_src = os.path.join(os.path.dirname(src_scripts), "pyvenv.cfg")
        cfg_dst = os.path.join(dest, "pyvenv.cfg")
        if os.path.isfile(cfg_src) and not os.path.isfile(cfg_dst):
            shutil.copyfile(cfg_src, cfg_dst)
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
    assert "gpu kind other:dry is active" in txt and "gpu lane v6.1.7" in txt
    st = json.load(open(os.path.join(home, "gpu_workers.json")))
    assert st["kinds"]["other:dry"]["num_workers"] == 1 and st["kinds"]["other:alt"]["num_workers"] == 1

def test_e2e_oom_crash_is_requeued_then_succeeds():
    home = tempfile.mkdtemp(prefix="v600_oom_"); HOMES.append(home)
    flagf = os.path.join(home, "crashed_once").replace("\\", "/")
    body = ("# runner-lane: gpu\n# runner-kind: other:dry\n# runner-readonly: yes\n# runner-notify: always\nimport os, sys\n"
            "if not os.path.exists(%r):\n    open(%r, 'w').close(); print('CUDA out of memory. Tried to allocate 2 GiB', flush=True); sys.exit(1)\n"
            "print('ok')\n") % (flagf, flagf)
    txt = run_runner(home, [("o1.py", body)], lambda t: t.count("done o1.py") >= 2)
    assert "requeued o1.py (crashed with an out-of-memory error)" in txt, txt[-2000:]
    assert "notify o1.py: skipped, the job was requeued" in txt
    assert txt.count("done o1.py") == 2 and "done o1.py exit 0" in txt
    jl = open(os.path.join(home, "jobs", "logs", "o1.log"), encoding="utf-8").read()
    assert "REQUEUED (runner)" in jl and jl.rstrip().endswith("EXIT CODE 0")
    st = json.load(open(os.path.join(home, "gpu_workers.json")))
    assert "o1.py" not in st["requeues"]

def test_e2e_pause_gaming_hold_starts_while_cpu_is_over_the_cap():
    home = tempfile.mkdtemp(prefix="v615_hold_"); HOMES.append(home)
    hold = "# runner-readonly: yes\n# runner-notify: never\nimport time\ntime.sleep(3)\n"
    txt = run_runner(home, [("bm_agentops_pause_gaming_e2e.py", hold)],
                     lambda t: " start bm_agentops_pause_gaming_e2e.py " in t,
                     timeout=40, extra={"RUNNER_FAKE_CPU_LOAD": "98"})
    assert " start bm_agentops_pause_gaming_e2e.py " in txt, txt[-2000:]
    assert "HOST CAP" not in txt

def test_e2e_other_job_waits_while_cpu_is_over_the_cap():
    home = tempfile.mkdtemp(prefix="v615_wait_"); HOMES.append(home)
    body = "# runner-lane: cpu\n# runner-readonly: yes\n# runner-notify: never\nprint('no')\n"
    txt = run_runner(home, [("work.py", body)],
                     lambda t: "work.py waiting:" in t and "CPU" in t,
                     timeout=25, extra={"RUNNER_FAKE_CPU_LOAD": "98"})
    assert "work.py waiting:" in txt and "CPU" in txt, txt[-2000:]
    assert " start work.py " not in txt

# ---- v6.1.0 Ollama runner ----
OLJOB = ("# runner-lane: gpu\n# runner-kind: vision:fa\n# runner-role: worker\n"
         "# runner-model: qwen3-vl:8b-instruct\n# runner-readonly: yes\n"
         "import urllib.request\nurllib.request.urlopen('http://127.0.0.1:11434/api/ps')\n")
OLKIND = "vision:fa:worker@qwen3-vl:8b-instruct"

def test_ollama_admit_starts_server_with_matching_slots():
    m = load(); now = time.time()
    ok, cat, msg, info = admit(m, "w.py", now, text=OLJOB)
    assert ok, msg
    assert m.OL.live_slots() == m.kstate(info[0])["num_workers"] == 1
    assert m.OL.model_fully_on_gpu("qwen3-vl:8b-instruct")
    assert "fully on GPU" in msg or "slots 1" in msg

def test_ollama_probe_leaves_slots_while_asks_are_in_flight():
    m = load(); now = time.time()
    ok, _, msg, info = admit(m, "a.py", now, text=OLJOB)
    assert ok, msg
    kind = info[0]
    running(m, "a.py", kind=kind, t0=now - 100)
    with m.STATE: m.GJ["a.py"]["ollama"] = True
    idle_gpu(m, now, kind=kind)
    ok, cat, msg, _ = admit(m, "b.py", now, text=OLJOB)
    assert not ok and cat == "ollama", msg
    assert "in-flight" in msg
    assert m.kstate(kind)["num_workers"] == 1
    assert m.kstate(kind)["pending_workers"] == 2
    assert m.OL.live_slots() == 1
    assert "a.py" not in m.KILLREQ
    finish_one(m, "a.py")
    m.ollama_apply_pending_idle(now)
    assert m.kstate(kind)["num_workers"] == 2
    assert m.kstate(kind).get("pending_workers") in (None, "")
    assert m.OL.live_slots() == 2
    ok, cat, msg, _ = admit(m, "b.py", now, text=OLJOB)
    assert ok, msg

def test_already_spilled_model_is_not_a_safe_baseline():
    m = load({"RUNNER_FAKE_OLLAMA_SPILL_ABOVE": "1"}); now = time.time()
    m.kstate("vision:fa:worker@qwen3-vl:8b-instruct")["num_workers"] = 4
    ok, cat, msg, info = admit(m, "w.py", now, text=OLJOB)
    assert ok, msg
    kind = info[0]
    assert m.kstate(kind)["num_workers"] == 1
    assert m.OL.live_slots() == 1
    assert m.OL.model_fully_on_gpu("qwen3-vl:8b-instruct")
    running(m, "w.py", kind=kind, t0=now)
    with m.STATE: m.GJ["w.py"]["ollama"] = True
    m.ollama_spills = lambda: {"qwen3-vl:8b-instruct on :11434 (7.8 of 10.0 GB on GPU)"}
    m.JOBMODEL[os.path.join(m.home, "jobs", "running", "w.py")] = "qwen3-vl:8b-instruct"
    os.makedirs(os.path.join(m.home, "jobs", "running"), exist_ok=True)
    src = os.path.join(m.home, "jobs", "running", "w.py")
    with open(src, "w", encoding="utf-8") as f: f.write(OLJOB)
    # Force a spilled live model at the current slot count; the tick must refit, not warn and continue.
    m.OL.STATE["slots"] = 1; m.OL.STATE["model"] = "qwen3-vl:8b-instruct"
    m.OL.STATE["size"] = 10e9; m.OL.STATE["size_vram"] = 7.8e9
    m.SIG["ol_t"] = 0
    m.gpu_tick(now + 10)
    assert m.OL.model_fully_on_gpu("qwen3-vl:8b-instruct")
    assert "WARNING (runner)" not in rlog_text(m) or "already spilled" not in rlog_text(m)

def test_ollama_hold_when_even_one_slot_spills():
    m = load({"RUNNER_FAKE_OLLAMA_SPILL_ABOVE": "0"}); now = time.time()
    ok, cat, msg, _ = admit(m, "w.py", now, text=OLJOB)
    assert not ok and cat == "ollama", msg
    assert "spilled" in msg or "GPU" in msg

def test_slot_count_follows_worker_count_after_overload():
    m = load(); now = time.time()
    ok, _, msg, info = admit(m, "a.py", now, text=OLJOB)
    kind = info[0]
    m.kstate(kind)["num_workers"] = 3
    m.OL.ensure_slots(3); m.OL.load_model("qwen3-vl:8b-instruct")
    for i, n in enumerate(("a.py", "b.py", "c.py")):
        running(m, n, kind=kind, t0=now - 100 + i)
        with m.STATE: m.GJ[n]["ollama"] = True
        m.JOBMODEL[os.path.join(m.RUNNING, n)] = "qwen3-vl:8b-instruct"
        os.makedirs(m.RUNNING, exist_ok=True)
        with open(os.path.join(m.RUNNING, n), "w", encoding="utf-8") as f: f.write(OLJOB)
    v = m.overload("swap", "system RAM at 99%", now, kind=kind)
    assert v == "c.py"
    assert m.kstate(kind)["num_workers"] == 3
    assert m.kstate(kind)["pending_workers"] == 2
    assert m.OL.live_slots() == 3
    assert "a.py" not in m.KILLREQ and "b.py" not in m.KILLREQ
    finish_one(m, "c.py")
    ok, cat, msg, _ = admit(m, "d.py", now, text=OLJOB)
    assert not ok and cat == "ollama", msg
    assert "in-flight" in msg
    assert m.kstate(kind)["num_workers"] == 3
    assert m.OL.live_slots() == 3
    finish_one(m, "a.py"); finish_one(m, "b.py")
    m.ollama_apply_pending_idle(now)
    assert m.kstate(kind)["num_workers"] == 2
    assert m.OL.live_slots() == 2

def test_load_oom_searches_down_until_the_model_fits():
    m = load({"RUNNER_FAKE_OLLAMA_OOM_ABOVE": "1"}); now = time.time()
    m.kstate("vision:fa:worker@qwen3-vl:8b-instruct")["num_workers"] = 4
    ok, cat, msg, info = admit(m, "w.py", now, text=OLJOB)
    assert ok, msg
    kind = info[0]
    assert m.kstate(kind)["num_workers"] == 1
    assert m.OL.live_slots() == 1
    assert m.OL.model_fully_on_gpu("qwen3-vl:8b-instruct")

def test_ollama_trim_leaves_in_flight_asks_and_slots():
    m = load(); now = time.time()
    ok, _, msg, info = admit(m, "a.py", now, text=OLJOB)
    kind = info[0]
    m.kstate(kind)["num_workers"] = 3
    m.OL.ensure_slots(3); m.OL.load_model("qwen3-vl:8b-instruct")
    for i, n in enumerate(("a.py", "b.py", "c.py")):
        running(m, n, kind=kind, t0=now - 300 + i)
        with m.STATE: m.GJ[n]["ollama"] = True
    m.CHANGED[kind] = now - 300
    m.SAT_FROM.clear()
    sat_samples(m, now, 99.5)
    assert m.trim_tick(now) == kind
    assert m.kstate(kind)["num_workers"] == 3
    assert m.kstate(kind)["pending_workers"] == 2
    assert m.OL.live_slots() == 3
    assert not m.KILLREQ
    finish_one(m, "a.py"); finish_one(m, "b.py"); finish_one(m, "c.py")
    m.ollama_apply_pending_idle(now)
    assert m.kstate(kind)["num_workers"] == 2
    assert m.OL.live_slots() == 2

def test_slots_from_log_reads_tail_not_an_old_default():
    m = load()
    path = os.path.join(m.home, "ollama-serve.log")
    with open(path, "w", encoding="utf-8") as f:
        f.write("OLLAMA_NUM_PARALLEL:18\n" + ("x" * 70000) + "\nOLLAMA_NUM_PARALLEL:64\n")
    assert m.OL._slots_from_log(path) == 64
    stale = os.path.join(m.home, "stale-server.log")
    with open(stale, "w", encoding="utf-8") as f:
        f.write("OLLAMA_NUM_PARALLEL:18\n")
    assert m.OL._slots_from_log(stale) == 18
    assert os.path.basename(m.OL.SERVER_LOG) == "ollama-serve.log"

if __name__ == "__main__":
    fails = 0; names = [n for n in sorted(globals()) if n.startswith("test_")]
    for n in names:
        try: globals()[n](); print("PASS", n)
        except Exception as e:
            fails += 1; print("FAIL", n, type(e).__name__, e)
    teardown_module()
    print("%d of %d passed" % (len(names) - fails, len(names)))
    sys.exit(1 if fails else 0)
