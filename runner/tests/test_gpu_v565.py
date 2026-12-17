"""Dry-run tests for runner v5.6.5: the already-spilled Ollama model warning and the shared GPU memory spill warning.

  python runner/tests/test_gpu_v565.py            # exit 0 when all pass

Imports the runner module and drives gj_start, shared_spill_check and the spill flag directly, with fake spill sets,
notifications and shared-memory readings. Standard library only. Never touches a real GPU, Ollama or any network service.
"""
import json, os, shutil, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(os.path.dirname(HERE), "job_runner.py")
fails = []

def check(label, good, detail=""):
    print("CHECK %s%s -> %s" % (label, (" (" + detail + ")") if detail else "", "PASS" if good else "FAIL"))
    if not good: fails.append(label)

def load_module(home):
    os.environ["RUNNER_HOME"] = home
    src = open(RUNNER, encoding="utf-8").read()
    src = src[:src.index("\nthreading.Thread(target=gpu_monitor")]
    m = type(sys)("jr_under_test"); m.__file__ = RUNNER
    exec(compile(src, RUNNER, "exec"), m.__dict__)
    return m

SEED = [{"t": "seed", "job": "seed", "vram_mb": 1024, "vram_delta_mb": 1024, "ram_mb": 100, "solo": True, "exit": "0", "use": True, "errors": []} for _ in range(3)]

def main():
    home = tempfile.mkdtemp(prefix="v565_unit_")
    try:
        os.makedirs(os.path.join(home, "jobs", "logs"))
        os.environ.update({"RUNNER_FAKE_VRAM_FREE_MB": "20000", "RUNNER_FAKE_VRAM_TOTAL_MB": "24000",
                           "RUNNER_GOOSE_PS_URL": "http://127.0.0.1:9/api/ps", "RUNNER_NOTIFY_URL": "http://127.0.0.1:9/",
                           "RUNNER_BUILD_PATH": os.path.join(home, "none.md")})
        m = load_module(home)
        check("version is v5.6.6", m.VER == "v5.6.6", m.VER)
        check("defaults 512 MB and 16 s", (m.SHARED_MB, m.SHARED_S) == (512.0, 16.0))
        m.gpu_sample = lambda: {"used": 1000.0, "free": 23000.0, "total": 24000.0, "util": 0.0}
        notes = []
        m.notify_now = lambda name, lane, status, msg: notes.append((name, status, msg))
        spills = [set()]
        m.ollama_spills = lambda: set(spills[0])
        rl = os.path.join(home, "jobs", "runner.log")
        def rtext(): return open(rl, encoding="utf-8", errors="replace").read() if os.path.exists(rl) else ""
        def jtext(n):
            p = os.path.join(m.LOGS, os.path.splitext(n)[0] + ".log")
            return open(p, encoding="utf-8", errors="replace").read() if os.path.exists(p) else ""
        SP34 = "big:latest on :11434 (4.0 of 9.0 GB on GPU)"
        SP35 = "other:latest on :11435 (4.0 of 9.0 GB on GPU)"
        m.STATS_MEM["kinds"]["vis:worker"] = {"runs": list(SEED)}

        # already-spilled Ollama model
        spills[0] = {SP34}
        before = m.kind_reserve("vis:worker")
        m.gj_start("w1.py", ("vis:worker", "tag", True, before), {})
        check("pre-spilled 11434 model warns an Ollama job in runner.log", "WARNING (runner): w1.py: Ollama model already spilled to CPU/RAM when job started: " + SP34 in rtext())
        check("warning also in the job log", "WARNING (runner): Ollama model already spilled to CPU/RAM when job started" in jtext("w1.py"))
        check("warning notifies once with spill_warn", [n[:2] for n in notes] == [("w1.py", "spill_warn")], str(notes))
        check("pre-existing spill does not bump the reservation", m.kind_reserve("vis:worker") == before and not m.STATS_MEM["kinds"]["vis:worker"].get("bump_mb"), str(m.kind_reserve("vis:worker")))
        check("pre-existing spill is not flagged as an error", "spill" not in m.JERR.get("w1.py", {}))
        # new spill while it runs still errors and blames
        spills[0] = {SP34, "new:latest on :11434 (3.0 of 8.0 GB on GPU)"}
        new = sorted(x for x in m.ollama_spills() if x not in m.GJ["w1.py"]["prespill"])
        m.flag("w1.py", "gpu", "spill", "Ollama spilled to CPU while it ran: %s" % "; ".join(new))
        check("new spill still errors", "ERROR SPILL w1.py" in rtext())
        check("new spill still blames", "GPU BLAME w1.py" in rtext() and "spill" in m.JERR.get("w1.py", {}))
        m.GJ.pop("w1.py", None)
        notes.clear()
        spills[0] = {SP35}
        m.gj_start("w2.py", ("vis:worker", "tag", True, m.kind_reserve("vis:worker")), {})
        check("pre-spilled 11435 model does not warn", not notes and "WARNING (runner): w2.py" not in rtext(), str(notes))
        m.GJ.pop("w2.py", None)
        spills[0] = {SP34}
        m.gj_start("n1.py", ("vis:worker", "tag", False, m.kind_reserve("vis:worker")), {})
        check("non-Ollama job does not warn", not notes and "WARNING (runner): n1.py" not in rtext(), str(notes))
        m.GJ.pop("n1.py", None)
        spills[0] = set()

        # shared GPU memory spill
        m.gj_start("s1.py", ("vis:worker", "tag", False, m.kind_reserve("vis:worker")), {})
        with m.STATE: m.RPID["s1.py"] = 100
        m.process_parents = lambda: {100: 1, 101: 100, 102: 101, 200: 1}
        shared = {"v": {100: 300.0, 101: 300.0, 200: 5000.0}}
        m.shared_gpu_by_pid = lambda: shared["v"]
        lanes = {"s1.py": "gpu"}
        notes.clear()
        for t in (0, 4, 8, 12): m.shared_spill_check(["s1.py"], lanes, now=t)
        check("sustained >512 MB under 16 s does not warn yet", not notes, str(notes))
        m.shared_spill_check(["s1.py"], lanes, now=16)
        check("sustained >512 MB for 16 s warns", "WARNING (runner): s1.py: GPU job spilling to shared memory (DRAM+CPU): 600 MB shared GPU memory for 16s" in rtext())
        check("shared warning in the job log", "WARNING (runner): GPU job spilling to shared memory (DRAM+CPU): 600 MB" in jtext("s1.py"))
        check("shared warning notifies with shared_spill", [n[:2] for n in notes] == [("s1.py", "shared_spill")], str(notes))
        for t in (20, 40, 60): m.shared_spill_check(["s1.py"], lanes, now=t)
        check("warns only once per job", len(notes) == 1, str(len(notes)))
        check("shared warning does not blame or bump", "s1.py" not in m.JERR)
        m.GJ.pop("s1.py", None)

        m.gj_start("s2.py", ("vis:worker", "tag", False, m.kind_reserve("vis:worker")), {})
        with m.STATE: m.RPID["s2.py"] = 100
        lanes = {"s2.py": "gpu"}; notes.clear()
        for t in (0, 8): m.shared_spill_check(["s2.py"], lanes, now=t)
        shared["v"] = {100: 100.0}
        m.shared_spill_check(["s2.py"], lanes, now=12)          # spike ends: timer restarts
        shared["v"] = {100: 900.0}
        for t in (16, 24, 30): m.shared_spill_check(["s2.py"], lanes, now=t)
        check("short spike does not warn, timer restarts", not notes, str(notes))
        m.shared_spill_check(["s2.py"], lanes, now=32)
        check("warns after 16 s of the new stretch", len(notes) == 1, str(notes))
        m.GJ.pop("s2.py", None)

        m.gj_start("s3.py", ("vis:worker", "tag", False, m.kind_reserve("vis:worker")), {})
        with m.STATE: m.RPID["s3.py"] = 100
        shared["v"] = {100: 512.0, 200: 9000.0}; notes.clear()
        for t in (0, 20, 40): m.shared_spill_check(["s3.py"], {"s3.py": "gpu"}, now=t)
        check("512 MB or less, and other processes' shared memory, does not warn", not notes, str(notes))
        shared["v"] = {100: 2000.0}
        for t in (44, 64): m.shared_spill_check(["s3.py"], {"s3.py": "resolve"}, now=t)
        check("non gpu-lane job is not checked", not notes, str(notes))
        old = m.SHARED_MB; m.SHARED_MB = 0
        for t in (70, 90, 120): m.shared_spill_check(["s3.py"], {"s3.py": "gpu"}, now=t)
        check("RUNNER_SHARED_SPILL_MB=0 disables the check", not notes, str(notes))
        m.SHARED_MB = old
        m.shared_gpu_by_pid = lambda: None
        for t in (130, 160): m.shared_spill_check(["s3.py"], {"s3.py": "gpu"}, now=t)
        check("unavailable counter is skipped", not notes and "shared GPU memory check skipped" in rtext())
        m.GJ.pop("s3.py", None)
        os.environ.pop("RUNNER_FAKE_SHARED_FILE", None)
        if not m.IS_NT:
            check("off Windows without a fake the counter is unavailable", m.shared_gpu_by_pid() is None)
    finally:
        shutil.rmtree(home, ignore_errors=True)

if __name__ == "__main__":
    main()
    print("ALL PASS" if not fails else "FAILED: %s" % ", ".join(fails))
    sys.exit(1 if fails else 0)
