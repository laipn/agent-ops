"""Dry-run test for bump fade (runner v5.6.0). Fake VRAM, no webhook, no Goose. Standard library only.

A kind starts with a 2048 MB bump. Clean solo runs of that kind run one after another.
  - after each clean solo run the bump drops by 10% of 2048 MB (204.8 MB);
  - after 10 clean solo runs the bump is 0 and never below 0;
  - each fade step is logged in runner.log and kept in the bumps history;
  - a suspect flag on the kind stays after the fade.
"""
import json, os, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(os.path.dirname(HERE), "job_runner.py")

def main():
    home = tempfile.mkdtemp(prefix="gpu_fade_test_")
    fails = []
    try:
        os.makedirs(os.path.join(home, "jobs", "inbox"))
        runs = [{"t": "2026-12-16 00:00:00", "job": "seed%d.py" % i, "vram_mb": 512, "ram_mb": 50, "solo": True, "exit": "0", "use": True, "errors": []} for i in range(3)]
        stats = {"kinds": {"other:fade": {"runs": runs, "bump_mb": 2048, "bump_base_mb": 2048, "ram_bump_mb": 0,
                                          "bumps": [{"t": "2026-12-16 00:00:00", "why": "seed bump", "add_mb": 2048}],
                                          "suspect": {"since": "2026-12-16 00:00:00", "reason": "seed suspect"}}},
                 "requeued": {}, "solo": []}
        with open(os.path.join(home, "gpu_kind_stats.json"), "w") as f: json.dump(stats, f)
        env = {k: v for k, v in os.environ.items() if k != "RUNNER_GPU_MAX"}
        env.update({"RUNNER_HOME": home, "RUNNER_NOTIFY_URL": "http://127.0.0.1:9/", "RUNNER_GOOSE_PS_URL": "http://127.0.0.1:9/api/ps",
                    "RUNNER_FAKE_VRAM_FREE_MB": "20000", "RUNNER_FAKE_VRAM_TOTAL_MB": "24000", "RUNNER_BUILD_PATH": os.path.join(home, "none.md")})
        pr = subprocess.Popen([sys.executable, RUNNER], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1)
        seen = []
        for i in range(11):
            p = os.path.join(home, "jobs", "inbox", "fade%d.py" % i)
            with open(p, "w") as f:
                f.write("# runner-lane: gpu\n# runner-kind: other:fade\n# runner-readonly: yes\n# runner-notify: never\nimport time\ntime.sleep(2)\n")
            deadline = time.time() + 30
            while time.time() < deadline and not os.path.exists(os.path.join(home, "jobs", "done", "fade%d.py" % i)):
                time.sleep(0.5)
            time.sleep(1)
            st = json.load(open(os.path.join(home, "gpu_kind_stats.json")))["kinds"]["other:fade"]
            seen.append(round(float(st.get("bump_mb", 0)), 1))
            print("after clean solo run %d: bump_mb=%s fade_steps=%s" % (i + 1, seen[-1], st.get("fade_steps")))
        pr.terminate()
        try: pr.wait(10)
        except Exception: pr.kill()
        log = [l.rstrip() for l in open(os.path.join(home, "jobs", "runner.log"), encoding="utf-8", errors="replace")]
        st = json.load(open(os.path.join(home, "gpu_kind_stats.json")))["kinds"]["other:fade"]
        print("=== fade lines in runner.log ===")
        for l in log:
            if "bump fade" in l: print("  " + l[11:220])
        fades = [b for b in st.get("bumps", []) if "fade_step" in b]
        print("bumps history entries: %d (fade entries %d); suspect: %s" % (len(st.get("bumps", [])), len(fades), json.dumps(st.get("suspect"))))
        expect = [round(2048 * (10 - i) / 10, 1) for i in range(1, 11)] + [0.0]
        ok = all(abs(a - b) <= 1.0 for a, b in zip(seen, expect)) and seen[9] == 0.0 and seen[10] == 0.0 and min(seen) >= 0.0
        print("CHECK fade: bumps %s, expected about %s -> %s" % (seen, expect, "PASS" if ok else "FAIL"))
        if not ok: fails.append("fade")
        ok2 = len([l for l in log if "bump fade" in l]) == 10 and len(fades) == 10
        print("CHECK fade logged and kept in history (10 steps) -> %s" % ("PASS" if ok2 else "FAIL"))
        if not ok2: fails.append("log")
        ok3 = "suspect" in st
        print("CHECK suspect flag stays after the fade -> %s" % ("PASS" if ok3 else "FAIL"))
        if not ok3: fails.append("suspect")
    finally:
        shutil.rmtree(home, ignore_errors=True)
    print("ALL PASS" if not fails else "FAILED: " + ", ".join(fails))
    return 0 if not fails else 1

if __name__ == "__main__":
    sys.exit(main())
