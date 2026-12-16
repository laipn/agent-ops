"""Dry-run test for the gpu-lane count cap and busy gate (runner v5.6.0).

Starts the runner in a temporary folder with fake VRAM (RUNNER_FAKE_VRAM_FREE_MB), no webhook and no Goose check,
queues six short gpu-lane jobs of one measured kind (seeded reserve 1 GB, so each needs 1 GB + 1.5 GB margin),
and records how many ran at the same time.

  python runner/tests/test_gpu_cap.py            # checks v5.6.0 behaviour, exit 0 when all pass
  python runner/tests/test_gpu_cap.py --compare <old runner.py>   # also prints the old runner's numbers

Standard library only. Never touches a real GPU, Goose or any network service.
"""
import json, os, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(os.path.dirname(HERE), "job_runner.py")
JOBS = 6
RUN_S = 12

def run_case(runner, free_mb, gpu_max=None, label=""):
    home = tempfile.mkdtemp(prefix="gpu_cap_test_")
    try:
        os.makedirs(os.path.join(home, "jobs", "inbox"))
        runs = [{"t": "seed", "job": "seed", "vram_mb": 1024, "ram_mb": 100, "solo": True, "exit": "0", "use": True, "errors": []} for _ in range(3)]
        with open(os.path.join(home, "gpu_kind_stats.json"), "w") as f:
            json.dump({"kinds": {"other:dry": {"runs": runs}}, "requeued": {}, "solo": []}, f)
        for i in range(JOBS):
            p = os.path.join(home, "jobs", "inbox", "dry%d.py" % i)
            with open(p, "w") as f:
                f.write("# runner-lane: gpu\n# runner-kind: other:dry\n# runner-readonly: yes\n# runner-notify: never\nimport time\ntime.sleep(%d)\n" % RUN_S)
            ts = time.time() - 30 + i
            os.utime(p, (ts, ts))
        env = {k: v for k, v in os.environ.items() if k != "RUNNER_GPU_MAX"}
        env.update({"RUNNER_HOME": home, "RUNNER_NOTIFY_URL": "http://127.0.0.1:9/", "RUNNER_GOOSE_PS_URL": "http://127.0.0.1:9/api/ps",
                    "RUNNER_FAKE_VRAM_FREE_MB": str(free_mb), "RUNNER_FAKE_VRAM_TOTAL_MB": "24000", "RUNNER_BUILD_PATH": os.path.join(home, "none.md")})
        if gpu_max is not None: env["RUNNER_GPU_MAX"] = str(gpu_max)
        pr = subprocess.Popen([sys.executable, runner], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log = os.path.join(home, "jobs", "runner.log")
        deadline = time.time() + RUN_S + 25
        while time.time() < deadline:
            time.sleep(1)
            if os.path.exists(log) and sum(1 for l in open(log, encoding="utf-8", errors="replace") if " done dry" in l) >= JOBS: break
        time.sleep(1)
        pr.terminate()
        try: pr.wait(10)
        except Exception: pr.kill()
        lines = [l.rstrip() for l in open(log, encoding="utf-8", errors="replace") if "heartbeat" not in l and "goose check" not in l] if os.path.exists(log) else []
        running, peak, done = set(), 0, 0
        for l in lines:
            if " start dry" in l: running.add(l.split(" start ")[1].split(" ")[0])
            if " done dry" in l: running.discard(l.split(" done ")[1].split(" ")[0]); done += 1
            peak = max(peak, len(running))
        return {"label": label, "free_mb": free_mb, "gpu_max": gpu_max, "peak": peak, "done": done, "lines": lines}
    finally:
        shutil.rmtree(home, ignore_errors=True)

def show(ver, r):
    print("=== %s | %s | fake free VRAM %s MB | RUNNER_GPU_MAX=%s ===" % (ver, r["label"], r["free_mb"], r["gpu_max"]))
    for l in r["lines"]:
        if "GPU " in l or "gpu admission" in l or "started pid" in l: print("  " + l[11:230])
    print("RESULT %s: max gpu jobs running together = %d, finished %d/%d" % (ver, r["peak"], r["done"], JOBS))

def main():
    fails = []
    cases = [
        ("VRAM fits all six", 12000, None, lambda p: p >= 4, "at least 4 small measured jobs start together"),
        ("VRAM fits only three", 5200, None, lambda p: p == 3, "the VRAM reservation still blocks the fourth"),
        ("VRAM fits all six, RUNNER_GPU_MAX=3 set", 12000, 3, lambda p: p == 3, "an explicit RUNNER_GPU_MAX still caps"),
    ]
    for label, free, cap, ok, want in cases:
        r = run_case(RUNNER, free, cap, label); show("under test", r)
        good = ok(r["peak"]) and r["done"] == JOBS
        print("CHECK %s: want %s -> %s" % (label, want, "PASS" if good else "FAIL"))
        if not good: fails.append(label)
    src = open(RUNNER, encoding="utf-8").read()
    for name, env in (("GPU_UTIL_MAX", "RUNNER_GPU_UTIL_MAX"), ("CPU_BUSY_MAX", "RUNNER_CPU_MAX")):
        want = '%s=float(os.environ.get("%s") or 95)' % (name, env)
        good = want in src
        print("CHECK busy gate default %s is 95 and reads %s -> %s" % (name, env, "PASS" if good else "FAIL"))
        if not good: fails.append(name)
    if "--compare" in sys.argv:
        old = sys.argv[sys.argv.index("--compare") + 1]
        for label, free, cap, ok, want in cases[:2]:
            show("compare " + os.path.basename(old), run_case(old, free, None, label))
    print("ALL PASS" if not fails else "FAILED: " + ", ".join(fails))
    return 0 if not fails else 1

if __name__ == "__main__":
    sys.exit(main())
