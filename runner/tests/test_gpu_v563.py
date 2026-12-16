"""Dry-run tests for runner v5.6.3: no new gpu job starts while an unmeasured job runs; an unmeasured job may start beside
already-running measured jobs; its whole-card measurement counts only if exit 0, no error, and no other gpu job started or
finished during its run.

  python runner/tests/test_gpu_v563.py            # exit 0 when all pass

Part 1 imports the runner module and drives gpu_admit, gj_start, gj_end and gpu_job_ended directly.
Part 2 starts the runner for two waves: the load job is measured solo on its first run; in the second wave the load job runs
and the unmeasured worker starts beside it and is measured clean.
Standard library only. Never touches a real GPU, Goose or any network service.
"""
import json, os, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(os.path.dirname(HERE), "job_runner.py")
fails = []

def check(label, good, detail=""):
    print("CHECK %s%s -> %s" % (label, (" (" + detail + ")") if detail else "", "PASS" if good else "FAIL"))
    if not good: fails.append(label)

def write(p, text):
    with open(p, "w", encoding="utf-8") as f: f.write(text)

def load_module(home):
    os.environ["RUNNER_HOME"] = home
    src = open(RUNNER, encoding="utf-8").read()
    src = src[:src.index("\nthreading.Thread(target=gpu_monitor")]
    m = type(sys)("jr_under_test"); m.__file__ = RUNNER
    exec(compile(src, RUNNER, "exec"), m.__dict__)
    return m

SEED = [{"t": "seed", "job": "seed", "vram_mb": 1024, "vram_delta_mb": 1024, "ram_mb": 100, "solo": True, "exit": "0", "use": True, "errors": []} for _ in range(3)]

def part1():
    home = tempfile.mkdtemp(prefix="v563_unit_")
    try:
        os.makedirs(os.path.join(home, "jobs"))
        os.environ.update({"RUNNER_FAKE_VRAM_FREE_MB": "20000", "RUNNER_FAKE_VRAM_TOTAL_MB": "24000",
                           "RUNNER_GOOSE_PS_URL": "http://127.0.0.1:9/api/ps", "RUNNER_NOTIFY_URL": "http://127.0.0.1:9/",
                           "RUNNER_BUILD_PATH": os.path.join(home, "none.md")})
        m = load_module(home)
        card = {"used": 1000.0}
        m.gpu_sample = lambda: {"used": card["used"], "free": 24000.0 - card["used"], "total": 24000.0, "util": 0.0}
        def sample():
            for g in m.GJ.values():
                if g.get("peak_used") is not None: g["peak_used"] = max(g["peak_used"], card["used"])
        def start(name, kind, running):
            return m.gj_start(name, (kind, "tag", False, m.kind_reserve(kind)), running)
        def end(name, code=0, lane="gpu"):
            rec = None
            if lane == "gpu":
                k = m.GJ[name]["kind"]; m.gj_end(name, "gpu", code, None, set())
                rec = m.STATS_MEM["kinds"][k]["runs"][-1]
            m.gpu_job_ended(name, lane)
            return rec
        def job(name, kind):
            p = os.path.join(home, name); write(p, "# runner-lane: gpu\n# runner-kind: %s\n" % kind); return p
        m.STATS_MEM["kinds"]["measured:a"] = {"runs": list(SEED)}
        m.STATS_MEM["kinds"]["measured:b"] = {"runs": list(SEED)}
        pa = job("a.py", "measured:a"); pu = job("u.py", "fresh:u"); pv = job("v.py", "fresh:v"); pb = job("b.py", "measured:b")

        # unmeasured job starts beside an already-running measured job
        card["used"] = 1000.0
        start("a.py", "measured:a", {})
        card["used"] = 3000.0; sample()
        ok, cat, msg, _ = m.gpu_admit("u.py", pu, 0, 4.0, "none", {"a.py": "gpu"})
        check("unmeasured job admitted beside a running measured job", ok, "%s %s %s" % (ok, cat, msg[:150]))
        gu = start("u.py", "fresh:u", {"a.py": "gpu"})
        check("unmeasured job marked measuring", gu.get("measuring") is True)
        # nothing starts while an unmeasured job runs; only one unmeasured job at a time
        ok, cat, msg, _ = m.gpu_admit("b.py", pb, 0, 1.0, "none", {"a.py": "gpu", "u.py": "gpu"})
        check("nothing starts while an unmeasured job runs (measured job waits)", not ok, "%s %s" % (ok, cat))
        ok, cat, msg, _ = m.gpu_admit("v.py", pv, 0, 1.0, "none", {"a.py": "gpu", "u.py": "gpu"})
        check("only one unmeasured job runs at a time", not ok, "%s %s" % (ok, cat))
        card["used"] = 5000.0; sample()
        ru = end("u.py")
        check("unmeasured run beside a steady measured job is clean", ru["use"] is True, str({k: ru.get(k) for k in ("use", "solo", "disturbed")}))
        check("unmeasured measurement is the card rise over its start level", ru["vram_delta_mb"] == 2000, str(ru["vram_delta_mb"]))
        end("a.py")

        # a job ending during an unmeasured run makes it unclean
        start("a.py", "measured:a", {})
        start("u2.py", "fresh:v", {"a.py": "gpu"})
        end("a.py")
        ru = end("u2.py")
        check("a job ending during an unmeasured run makes it unclean", ru["use"] is False and ru.get("disturbed") is True, str({k: ru.get(k) for k in ("use", "disturbed")}))

        # a job starting during an unmeasured run makes it unclean (defensive: admission normally prevents it)
        start("u3.py", "fresh:v", {})
        start("a.py", "measured:a", {"u3.py": "gpu"})
        ru = end("u3.py"); end("a.py")
        check("a job starting during an unmeasured run makes it unclean", ru["use"] is False, str({k: ru.get(k) for k in ("use", "disturbed")}))

        # a resolve job ending during an unmeasured run makes it unclean
        start("u4.py", "fresh:v", {})
        m.gpu_job_ended("export.py", "resolve")
        ru = end("u4.py")
        check("a resolve job ending during an unmeasured run makes it unclean", ru["use"] is False)

        # outside GPU processes during an unmeasured run
        pf = os.path.join(home, "gpupids.txt")
        os.environ["RUNNER_FAKE_GPU_PIDS_FILE"] = pf
        write(pf, "100 desktop.exe\n")
        start("u5.py", "fresh:o5", {})
        m.outside_check(["u5.py"])
        ru = end("u5.py")
        check("unchanged GPU pids: unmeasured run stays clean", ru["use"] is True, str(ru.get("unclean_reason")))
        start("u6.py", "fresh:o6", {})
        write(pf, "100 desktop.exe\n4242 game.exe\n")
        m.outside_check(["u6.py"])
        ru = end("u6.py")
        check("new outside GPU process makes the unmeasured run unclean", ru["use"] is False and ru.get("unclean_reason") == "outside GPU process game.exe/4242", str(ru.get("unclean_reason")))
        write(pf, "100 desktop.exe\n")
        start("u7.py", "fresh:o7", {})
        m.RPID["u7.py"] = os.getpid()
        write(pf, "100 desktop.exe\n%d python.exe\n" % os.getpid())
        m.outside_check(["u7.py"])
        ru = end("u7.py"); m.RPID.pop("u7.py", None)
        check("a new GPU pid of a runner job's own process keeps the run clean", ru["use"] is True, str(ru.get("unclean_reason")))
        os.remove(pf)
        start("u8.py", "fresh:o8", {})
        m.outside_check(["u8.py"])
        ru = end("u8.py")
        check("without nvidia-smi the pid check is skipped", ru["use"] is True)
        del os.environ["RUNNER_FAKE_GPU_PIDS_FILE"]

        # overestimate reset
        big = [{"t": "seed", "job": "seed", "vram_mb": 5000, "vram_delta_mb": 5000, "ram_mb": 100, "solo": True, "exit": "0", "use": True, "errors": []} for _ in range(3)]
        m.STATS_MEM["kinds"]["measured:a"] = {"runs": list(big)}
        m.STATS_MEM["kinds"]["measured:b"] = {"runs": list(big)}
        card["used"] = 4000.0
        start("a.py", "measured:a", {}); start("b.py", "measured:b", {"a.py": "gpu"})
        names = ["a.py", "b.py"]
        for t in (0, 20, 40, 58): m.overestimate_check(names, {"used": 4000.0}, now=t)
        check("short spike below 60s does not reset", "reset_after" not in m.STATS_MEM["kinds"]["measured:a"])
        m.overestimate_check(names, {"used": 9000.0}, now=59)      # estimates no longer over 2x: timer restarts
        for t in (61, 100, 120): m.overestimate_check(names, {"used": 4000.0}, now=t)
        check("timer restarts after the condition clears", "reset_after" not in m.STATS_MEM["kinds"]["measured:a"])
        m.overestimate_check(names, {"used": 4000.0}, now=121)
        ka = m.STATS_MEM["kinds"]["measured:a"]
        check("sustained overestimate resets both running kinds", ka.get("reset_after") == 3 and m.STATS_MEM["kinds"]["measured:b"].get("reset_after") == 3, str(ka.get("reset_after")))
        check("records are kept after the reset", len(ka["runs"]) == 3)
        check("reset kinds are unmeasured again", m.kind_reserve("measured:a") is None and m.kind_reserve("measured:b") is None)
        check("running jobs of reset kinds become unmeasured runs", m.GJ["a.py"].get("measuring") is True and m.GJ["a.py"].get("alone") is True)
        log = open(os.path.join(home, "jobs", "runner.log"), encoding="utf-8", errors="replace").read()
        check("reset is logged", "OVERESTIMATE RESET: sum 10000 MB vs used 4000 MB, kinds reset: measured:a, measured:b" in log)
        end("a.py"); end("b.py")
        ka = m.STATS_MEM["kinds"]["measured:a"]
        check("new record after the marker counts again", len(ka["runs"]) == 4 and m.kind_reserve("measured:a") is not None, str(m.kind_reserve("measured:a")))
        # single job: nothing happens
        m.STATS_MEM["kinds"]["measured:a"] = {"runs": list(big)}
        start("a.py", "measured:a", {})
        for t in (0, 30, 61, 90, 200): m.overestimate_check(["a.py"], {"used": 100.0}, now=t)
        check("nothing happens with a single gpu job", "reset_after" not in m.STATS_MEM["kinds"]["measured:a"])
        end("a.py")

        # measured jobs keep the solo rule
        start("a.py", "measured:a", {})
        start("b.py", "measured:b", {"a.py": "gpu"})
        ra = end("a.py"); rb = end("b.py")
        check("measured overlapping runs still not clean", ra["use"] is False and rb["use"] is False)
        start("a.py", "measured:a", {})
        ra = end("a.py")
        check("measured solo run still clean", ra["use"] is True)

        # a job requeued to run alone still waits for running jobs
        m.STATS_MEM.setdefault("solo", []).append("rq.py")
        start("a.py", "measured:a", {})
        ok, cat, msg, _ = m.gpu_admit("rq.py", pa, 0, 1.0, "none", {"a.py": "gpu"})
        check("OOM-requeued job still runs alone", not ok, "%s %s" % (ok, cat))
        end("a.py")
    finally:
        shutil.rmtree(home, ignore_errors=True)

LOAD_JOB = """# runner-lane: gpu
# runner-kind: vision-load
# runner-role: load
# runner-readonly: yes
# runner-notify: never
import os, time
home = os.environ["RUNNER_HOME"]
print("MODEL LOADED", flush=True)
open(os.path.join(home, "model-loaded"), "w").write("1")
end = time.time() + 40
time.sleep(16)   # stays loaded well past the worker's end
try: os.remove(os.path.join(home, "model-loaded"))
except Exception: pass
"""
WORK_JOB = """# runner-lane: gpu
# runner-kind: vision:p4
# runner-role: worker
# runner-readonly: yes
# runner-notify: never
import os, sys, time
home = os.environ["RUNNER_HOME"]
for _ in range(10):   # give a load job admitted at the same moment time to load
    if os.path.exists(os.path.join(home, "model-loaded")): break
    time.sleep(0.5)
if not os.path.exists(os.path.join(home, "model-loaded")): sys.exit(75)   # the model is not loaded: do nothing
open(os.path.join(home, "worker-started"), "w").write("1")
time.sleep(6)
open(os.path.join(home, "worker-finished"), "w").write("1")
"""

def run_wave(home, jobs):
    inbox = os.path.join(home, "jobs", "inbox")
    for i, (n, txt) in enumerate(jobs):
        p = os.path.join(inbox, n); write(p, txt)
        ts = time.time() - 30 + i; os.utime(p, (ts, ts))
    env = dict(os.environ)
    env.update({"RUNNER_HOME": home, "RUNNER_NOTIFY_URL": "http://127.0.0.1:9/", "RUNNER_GOOSE_PS_URL": "http://127.0.0.1:9/api/ps",
                "RUNNER_FAKE_VRAM_FREE_MB": "12000", "RUNNER_FAKE_VRAM_TOTAL_MB": "24000", "RUNNER_BUILD_PATH": os.path.join(home, "none.md")})
    pr = subprocess.Popen([sys.executable, RUNNER], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log = os.path.join(home, "jobs", "runner.log")
    def done(n): return os.path.exists(log) and sum(1 for l in open(log, encoding="utf-8", errors="replace") if (" done %s " % n) in l)
    want = {n: done(n) + 1 for n, _ in jobs}
    deadline = time.time() + 90
    while time.time() < deadline:
        time.sleep(1)
        if all(done(n) >= c for n, c in want.items()): break
    time.sleep(1); pr.terminate()
    try: pr.wait(10)
    except Exception: pr.kill()
    return [l.rstrip() for l in open(log, encoding="utf-8", errors="replace")] if os.path.exists(log) else []

def part2():
    home = tempfile.mkdtemp(prefix="v563_live_")
    try:
        os.makedirs(os.path.join(home, "jobs", "inbox"))
        lines = run_wave(home, [("a_load.py", LOAD_JOB), ("b_work.py", WORK_JOB)])
        st = json.load(open(os.path.join(home, "gpu_kind_stats.json")))["kinds"]
        L = st.get("vision-load:load", {}).get("runs", []); W = st.get("vision:p4:worker", {}).get("runs", [])
        check("wave 1: load job measured solo", L and L[-1]["use"] is True and L[-1]["solo"] is True, str(L and {k: L[-1].get(k) for k in ("use", "solo")}))
        check("wave 1: worker not measured clean (model gone or exit 75)", not (W and W[-1]["use"] is True), str(W and {k: W[-1].get(k) for k in ("use", "solo", "exit")}))
        for f in ("worker-finished", "worker-started", "model-loaded"):
            try: os.remove(os.path.join(home, f))
            except Exception: pass
        lines = run_wave(home, [("a_load.py", LOAD_JOB), ("b_work.py", WORK_JOB)])
        for l in lines:
            if "GPU ADMIT" in l or "gpu measure" in l or "GPU WAIT" in l: print("  " + l[9:230])
        st = json.load(open(os.path.join(home, "gpu_kind_stats.json")))["kinds"]
        W = st.get("vision:p4:worker", {}).get("runs", [])
        check("wave 2: unmeasured worker started beside the running load job", any("GPU ADMIT b_work.py" in l and "beside running measured jobs" in l for l in lines))
        check("wave 2: worker measured clean", W and W[-1]["use"] is True, str(W and {k: W[-1].get(k) for k in ("use", "solo", "disturbed", "exit")}))
    finally:
        shutil.rmtree(home, ignore_errors=True)

if __name__ == "__main__":
    part1()
    part2()
    print("ALL PASS" if not fails else "FAILED: %s" % ", ".join(fails))
    sys.exit(1 if fails else 0)
