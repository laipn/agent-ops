"""Dry-run test for OOM blame (runner v5.6.0): the gpu job admitted last is blamed.

Fake VRAM, no webhook, no Goose. Each job's kind is seeded as measured so measured jobs can overlap.
  1. older job prints CUDA out of memory and exits 1 while a newer gpu job of another kind runs:
     the newer job's kind gets the bump, the older kind gets none, the older job is requeued once to run normally (not alone).
  2. the newest job itself prints the OOM while an older one runs: it blames itself, its kind gets the bump, it is requeued alone.
  3. a job that runs alone prints the OOM: it blames itself and is requeued alone.
Standard library only.
"""
import json, os, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(os.path.dirname(HERE), "job_runner.py")

def seed(home, kinds):
    runs = [{"t": "seed", "job": "seed", "vram_mb": 512, "ram_mb": 50, "solo": True, "exit": "0", "use": True, "errors": []} for _ in range(3)]
    with open(os.path.join(home, "gpu_kind_stats.json"), "w") as f:
        json.dump({"kinds": {k: {"runs": list(runs)} for k in kinds}, "requeued": {}, "solo": []}, f)

def put(home, name, kind, body, order):
    p = os.path.join(home, "jobs", "inbox", name)
    with open(p, "w") as f:
        f.write("# runner-lane: gpu\n# runner-kind: %s\n# runner-readonly: yes\n# runner-notify: never\nimport time, sys\n%s\n" % (kind, body))
    ts = time.time() - 30 + order
    os.utime(p, (ts, ts))

OOM = "print('RuntimeError: CUDA out of memory. Tried to allocate 2 GiB', flush=True); sys.exit(1)"

def run_case(label, jobs, wait):
    home = tempfile.mkdtemp(prefix="gpu_blame_test_")
    try:
        os.makedirs(os.path.join(home, "jobs", "inbox"))
        seed(home, sorted({k for _, k, _, _ in jobs}))
        env = {k: v for k, v in os.environ.items() if k != "RUNNER_GPU_MAX"}
        env.update({"RUNNER_HOME": home, "RUNNER_NOTIFY_URL": "http://127.0.0.1:9/", "RUNNER_GOOSE_PS_URL": "http://127.0.0.1:9/api/ps",
                    "RUNNER_FAKE_VRAM_FREE_MB": "20000", "RUNNER_FAKE_VRAM_TOTAL_MB": "24000", "RUNNER_BUILD_PATH": os.path.join(home, "none.md")})
        pr = subprocess.Popen([sys.executable, RUNNER], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1)
        for name, kind, body, order in jobs: put(home, name, kind, body, order)
        time.sleep(wait)
        pr.terminate()
        try: pr.wait(10)
        except Exception: pr.kill()
        log = [l.rstrip() for l in open(os.path.join(home, "jobs", "runner.log"), encoding="utf-8", errors="replace") if "heartbeat" not in l and "goose check" not in l and "rule script" not in l]
        stats = json.load(open(os.path.join(home, "gpu_kind_stats.json")))
        jlogs = {}
        for name, _, _, _ in jobs:
            lp = os.path.join(home, "jobs", "logs", name[:-3] + ".log")
            jlogs[name] = open(lp, encoding="utf-8", errors="replace").read() if os.path.exists(lp) else ""
        return log, stats, jlogs
    finally:
        shutil.rmtree(home, ignore_errors=True)

def bumps(stats, kind):
    return (stats["kinds"].get(kind) or {}).get("bumps", [])

def report(label, log, stats, jlogs):
    print("=== %s ===" % label)
    for l in log:
        if any(x in l for x in ("GPU ADMIT", "GPU BLAME", "ERROR", "reserve for kind", "requeued", " start ", " done ")): print("  " + l[11:260])
    for n, t in jlogs.items():
        for l in t.splitlines():
            if "ERROR (runner)" in l or "gpu kind" in l: print("  [%s] %s" % (n, l[:260]))
    for k in sorted(stats["kinds"]):
        for b in bumps(stats, k): print("  stats bump %s: %s" % (k, json.dumps(b)))
    print("  stats solo list: %s" % stats.get("solo"))

def main():
    fails = []
    # 1. older job errors while a newer one runs
    log, stats, jl = run_case("older", [
        ("older_a.py", "other:olda", "time.sleep(5); " + OOM, 0),
        ("newer_b.py", "other:newb", "time.sleep(22); print('b done')", 1)], 16)
    report("1. older job OOMs while a newer gpu job runs", log, stats, jl)
    ok = (len(bumps(stats, "other:newb")) == 1 and not bumps(stats, "other:olda")
          and "blamed newer_b.py" in " ".join(b["why"] for b in bumps(stats, "other:newb"))
          and any("requeued older_a.py once after OOM; it runs normally" in l for l in log)
          and "BLAME:" in jl["older_a.py"] and "older_a.py" not in stats.get("solo", []))
    print("CHECK 1: newer job blamed, older kind not bumped, older job requeued normally -> %s" % ("PASS" if ok else "FAIL"))
    if not ok: fails.append("1")
    # 2. newest job errors while an older one runs
    log, stats, jl = run_case("newest", [
        ("older_c.py", "other:oldc", "time.sleep(22); print('c done')", 0),
        ("newer_d.py", "other:newd", "time.sleep(5); " + OOM, 1)], 16)
    report("2. newest job OOMs while an older gpu job runs", log, stats, jl)
    ok = (len(bumps(stats, "other:newd")) == 1 and not bumps(stats, "other:oldc")
          and "blames itself" in " ".join(b["why"] for b in bumps(stats, "other:newd"))
          and any("requeued newer_d.py once after OOM; it runs alone" in l for l in log)
          and not any("KILLED" in l for l in log))
    print("CHECK 2: newest job blames itself, requeued alone, nothing killed -> %s" % ("PASS" if ok else "FAIL"))
    if not ok: fails.append("2")
    # 3. alone
    log, stats, jl = run_case("alone", [("alone_e.py", "other:alone", "time.sleep(3); " + OOM, 0)], 12)
    report("3. a job running alone OOMs", log, stats, jl)
    ok = (len(bumps(stats, "other:alone")) >= 1 and "ran alone" in " ".join(b["why"] for b in bumps(stats, "other:alone"))
          and any("requeued alone_e.py once after OOM; it runs alone" in l for l in log))
    print("CHECK 3: alone job blames itself, requeued alone -> %s" % ("PASS" if ok else "FAIL"))
    if not ok: fails.append("3")
    print("ALL PASS" if not fails else "FAILED: " + ", ".join(fails))
    return 0 if not fails else 1

if __name__ == "__main__":
    sys.exit(main())
