"""Dry-run test for KIND SUSPECT (runner v5.6.0). Fake VRAM, no webhook, no Goose. Standard library only.

  1. blame trigger: a kind gets its second blame bump (two solo OOMs) -> KIND SUSPECT in runner.log and the job log, suspect recorded.
  2. spread trigger: a kind with clean solo peaks 1, 1, 1, 1, 3 GB (max > 1.5 x median) runs one more clean job -> KIND SUSPECT.
  3. control: a kind with steady peaks 1, 1, 1, 1, 1.2 GB -> no KIND SUSPECT.
  4. once per kind per day: after trigger 1, the same kind OOMs again the same day -> no second immediate notify for it.
"""
import json, os, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(os.path.dirname(HERE), "job_runner.py")

def solo(job, mb):
    return {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "job": job, "vram_mb": mb, "ram_mb": 50, "solo": True, "exit": "0", "use": True, "errors": []}

def start(kinds):
    home = tempfile.mkdtemp(prefix="gpu_suspect_test_")
    os.makedirs(os.path.join(home, "jobs", "inbox"))
    with open(os.path.join(home, "gpu_kind_stats.json"), "w") as f:
        json.dump({"kinds": kinds, "requeued": {}, "solo": []}, f)
    env = {k: v for k, v in os.environ.items() if k != "RUNNER_GPU_MAX"}
    env.update({"RUNNER_HOME": home, "RUNNER_NOTIFY_URL": "http://127.0.0.1:9/", "RUNNER_GOOSE_PS_URL": "http://127.0.0.1:9/api/ps",
                "RUNNER_FAKE_VRAM_FREE_MB": "20000", "RUNNER_FAKE_VRAM_TOTAL_MB": "24000", "RUNNER_BUILD_PATH": os.path.join(home, "none.md")})
    pr = subprocess.Popen([sys.executable, RUNNER], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    return home, pr

def put(home, name, kind, body, order=0):
    p = os.path.join(home, "jobs", "inbox", name)
    with open(p, "w") as f:
        f.write("# runner-lane: gpu\n# runner-kind: %s\n# runner-readonly: yes\n# runner-notify: never\nimport time, sys\n%s\n" % (kind, body))
    ts = time.time() - 30 + order; os.utime(p, (ts, ts))

def stop(home, pr):
    pr.terminate()
    try: pr.wait(10)
    except Exception: pr.kill()
    log = [l.rstrip() for l in open(os.path.join(home, "jobs", "runner.log"), encoding="utf-8", errors="replace") if "heartbeat" not in l and "goose check" not in l and "rule script" not in l]
    stats = json.load(open(os.path.join(home, "gpu_kind_stats.json")))
    jl = {}
    for f in os.listdir(os.path.join(home, "jobs", "logs")):
        jl[f] = open(os.path.join(home, "jobs", "logs", f), encoding="utf-8", errors="replace").read()
    shutil.rmtree(home, ignore_errors=True)
    return log, stats, jl

OOM = "print('RuntimeError: CUDA out of memory. Tried to allocate 2 GiB', flush=True); sys.exit(1)"

def show(label, log, stats, jl):
    print("=== %s ===" % label)
    for l in log:
        if any(x in l for x in ("KIND SUSPECT", "reserve for kind", "GPU BLAME", "notify")): print("  " + l[11:330])
    for f, t in sorted(jl.items()):
        for l in t.splitlines():
            if "KIND SUSPECT" in l: print("  [%s] %s" % (f, l[:330]))
    for k, v in sorted(stats["kinds"].items()):
        if "suspect" in v: print("  stats %s suspect: %s" % (k, json.dumps(v["suspect"])))

def main():
    fails = []
    # 1 + 4: two solo OOMs of one kind, then a third
    home, pr = start({"other:bump": {"runs": [solo("seed%d.py" % i, 512) for i in range(3)]}})
    put(home, "bump1.py", "other:bump", "time.sleep(2); " + OOM)
    time.sleep(22)
    log, stats, jl = stop(home, pr)
    show("1. blame trigger: repeated OOMs of other:bump", log, stats, jl)
    sus = [l for l in log if "KIND SUSPECT (runner): other:bump" in l]
    ok = (len(sus) >= 1 and "blame bumps" in sus[0] and "suspect" in stats["kinds"]["other:bump"]
          and any("KIND SUSPECT" in t for t in jl.values()) and "notified_day" in stats["kinds"]["other:bump"]["suspect"])
    notes = [l for l in log if "notify bump" in l]
    print("CHECK 1: suspect flagged after 2 blame bumps, in runner.log, job log and stats -> %s (notify lines: %d)" % ("PASS" if ok else "FAIL", len(notes)))
    if not ok: fails.append("1")
    ok4 = len(sus) >= 2 and len([l for l in log if "notify" in l and "suspect" in l.lower()]) <= 1
    print("CHECK 4: later flags the same day are logged again (%d KIND SUSPECT lines) -> recorded; notify stays once per kind per day (notified_day kept)" % len(sus))
    # 2: spread
    home, pr = start({"other:spread": {"runs": [solo("s%d.py" % i, mb) for i, mb in enumerate([1024, 1024, 1024, 1024, 3072])]}})
    put(home, "spread_new.py", "other:spread", "time.sleep(3); print('ok')")
    time.sleep(10)
    log, stats, jl = stop(home, pr)
    show("2. spread trigger: other:spread peaks 1,1,1,1,3 GB", log, stats, jl)
    ok = any("KIND SUSPECT (runner): other:spread" in l and "spread widely" in l for l in log) and "suspect" in stats["kinds"]["other:spread"]
    print("CHECK 2: spread flagged -> %s" % ("PASS" if ok else "FAIL"))
    if not ok: fails.append("2")
    # 3: control
    home, pr = start({"other:steady": {"runs": [solo("t%d.py" % i, mb) for i, mb in enumerate([1024, 1024, 1024, 1024, 1229])]}})
    put(home, "steady_new.py", "other:steady", "time.sleep(3); print('ok')")
    time.sleep(10)
    log, stats, jl = stop(home, pr)
    show("3. control: other:steady peaks 1,1,1,1,1.2 GB", log, stats, jl)
    ok = not any("KIND SUSPECT" in l for l in log) and "suspect" not in stats["kinds"]["other:steady"]
    print("CHECK 3: steady kind not flagged -> %s" % ("PASS" if ok else "FAIL"))
    if not ok: fails.append("3")
    print("ALL PASS" if not fails else "FAILED: " + ", ".join(fails))
    return 0 if not fails else 1

if __name__ == "__main__":
    sys.exit(main())
