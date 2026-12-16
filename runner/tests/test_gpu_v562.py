"""Dry-run tests for runner v5.6.2: old records count by vram_delta_mb, the runner-role tag keeps load and worker stats apart,
and a run with a non-zero exit (such as a worker job that exits 75 because its model is not loaded) is never a clean measurement.

  python runner/tests/test_gpu_v562.py            # exit 0 when all pass

Part 1 imports the runner module from a temporary RUNNER_HOME and calls job_kind and kind_reserve directly.
Part 2 starts the runner with fake VRAM, no webhook and no Goose check, and runs short gpu-lane jobs.
Standard library only. Never touches a real GPU, Goose or any network service.
"""
import importlib.util, json, os, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(os.path.dirname(HERE), "job_runner.py")
fails = []

def check(label, good, detail=""):
    print("CHECK %s%s -> %s" % (label, (" (" + detail + ")") if detail else "", "PASS" if good else "FAIL"))
    if not good: fails.append(label)

def load_module(home):
    os.environ["RUNNER_HOME"] = home
    # Run only the definitions: the runner takes its lock and starts its loop at module level ("oldpid=None").
    src = open(RUNNER, encoding="utf-8").read()
    src = src[:src.index("\nthreading.Thread(target=gpu_monitor")]
    m = type(sys)("jr_under_test"); m.__file__ = RUNNER
    exec(compile(src, RUNNER, "exec"), m.__dict__)
    return m

def write(p, text):
    with open(p, "w", encoding="utf-8") as f: f.write(text)

def part1():
    home = tempfile.mkdtemp(prefix="v562_unit_")
    try:
        os.makedirs(os.path.join(home, "jobs"))
        m = load_module(home)
        jd = os.path.join(home, "jobs")
        cases = {
            "load": "# runner-lane: gpu\n# runner-kind: vision:p4\n# runner-role: load\n",
            "worker": "# runner-lane: gpu\n# runner-kind: vision:p4\n# runner-role: worker\n",
            "plain": "# runner-lane: gpu\n# runner-kind: vision:p4\n",
            "bad": "# runner-lane: gpu\n# runner-kind: vision:p4\n# runner-role: loader\n",
            "late": "# runner-lane: gpu\n# runner-kind: vision:p4\n" + "# filler\n" * 30 + "# runner-role: worker\n",
            "inferred": "# runner-lane: gpu\n# runner-role: worker\nfrom faster_whisper import WhisperModel\n",
        }
        got = {}
        for k, txt in cases.items():
            p = os.path.join(jd, k + ".py"); write(p, txt); got[k] = m.job_kind(p)[0]
        print("kinds", got)
        check("role load keys vision:p4:load", got["load"] == "vision:p4:load")
        check("role worker keys vision:p4:worker", got["worker"] == "vision:p4:worker")
        check("no role keeps the kind", got["plain"] == "vision:p4")
        check("unknown role value is ignored", got["bad"] == "vision:p4")
        check("role after line 30 is ignored", got["late"] == "vision:p4")
        check("role applies to an inferred kind", got["inferred"] == "whisper:worker")
        old = [{"vram_mb": 8060, "vram_delta_mb": 300, "ram_mb": 100, "use": True},
               {"vram_mb": 7900, "vram_delta_mb": 280, "ram_mb": 100, "use": True},
               {"vram_mb": 8059, "vram_delta_mb": 310, "ram_mb": 100, "use": True}]
        m.STATS_MEM["kinds"]["vision:p4"] = {"runs": old}
        r = m.kind_reserve("vision:p4")
        check("old records reserve from vram_delta_mb", r and abs(r[0] - 310) < 1, "reserve %.0f MB" % (r[0] if r else -1))
        m.STATS_MEM["kinds"]["legacy"] = {"runs": [{"vram_mb": 2048, "ram_mb": 10, "use": True}]}
        r = m.kind_reserve("legacy")
        check("record without vram_delta_mb falls back to vram_mb", r and abs(r[0] - 2048) < 1, "reserve %.0f MB" % (r[0] if r else -1))
        m.STATS_MEM["kinds"]["floor"] = {"runs": [{"vram_mb": 50, "vram_delta_mb": 20, "ram_mb": 10, "use": True}]}
        r = m.kind_reserve("floor")
        check("256 MB floor still applies", r and abs(r[0] - 256) < 1, "reserve %.0f MB" % (r[0] if r else -1))
        m.STATS_MEM["kinds"]["failed"] = {"runs": [{"vram_mb": 10, "vram_delta_mb": 10, "ram_mb": 0, "use": False, "exit": "75"}]}
        check("a kind with only unused runs stays unmeasured", m.kind_reserve("failed") is None)
    finally:
        shutil.rmtree(home, ignore_errors=True)

def part2():
    home = tempfile.mkdtemp(prefix="v562_run_")
    try:
        inbox = os.path.join(home, "jobs", "inbox"); os.makedirs(inbox)
        seed = [{"t": "seed", "job": "seed", "vram_mb": 1024, "vram_delta_mb": 1024, "ram_mb": 100, "solo": True, "exit": "0", "use": True, "errors": []} for _ in range(3)]
        write(os.path.join(home, "gpu_kind_stats.json"), json.dumps({"kinds": {"other:dry": {"runs": seed}}, "requeued": {}, "solo": []}))
        jobs = [("ok_worker.py", "worker", "import time\ntime.sleep(4)\n"),
                ("skip_worker.py", "worker", "import sys, time\ntime.sleep(4)\nsys.exit(75)\n"),
                ("load_job.py", "load", "import time\ntime.sleep(4)\n")]
        for i, (n, role, body) in enumerate(jobs):
            p = os.path.join(inbox, n)
            write(p, "# runner-lane: gpu\n# runner-kind: other:dry\n# runner-role: %s\n# runner-readonly: yes\n# runner-notify: never\n%s" % (role, body))
            ts = time.time() - 30 + i; os.utime(p, (ts, ts))
        env = dict(os.environ)
        env.update({"RUNNER_HOME": home, "RUNNER_NOTIFY_URL": "http://127.0.0.1:9/", "RUNNER_GOOSE_PS_URL": "http://127.0.0.1:9/api/ps",
                    "RUNNER_FAKE_VRAM_FREE_MB": "12000", "RUNNER_FAKE_VRAM_TOTAL_MB": "24000", "RUNNER_BUILD_PATH": os.path.join(home, "none.md")})
        pr = subprocess.Popen([sys.executable, RUNNER], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log = os.path.join(home, "jobs", "runner.log")
        deadline = time.time() + 90
        while time.time() < deadline:
            time.sleep(1)
            if os.path.exists(log) and sum(1 for l in open(log, encoding="utf-8", errors="replace") if " done " in l and ".py" in l) >= 3: break
        time.sleep(1); pr.terminate()
        try: pr.wait(10)
        except Exception: pr.kill()
        lines = [l.rstrip() for l in open(log, encoding="utf-8", errors="replace")] if os.path.exists(log) else []
        for l in lines:
            if "GPU ADMIT" in l or "gpu measure" in l or "start " in l: print("  " + l[9:220])
        st = json.load(open(os.path.join(home, "gpu_kind_stats.json")))["kinds"]
        print("stats keys", sorted(st))
        check("worker runs stored under other:dry:worker", "other:dry:worker" in st)
        check("load run stored under other:dry:load", "other:dry:load" in st)
        check("shared untagged key other:dry unchanged", len(st.get("other:dry", {}).get("runs", [])) == 3)
        w = {r["job"]: r for r in st.get("other:dry:worker", {}).get("runs", [])}
        ok = w.get("ok_worker.py"); sk = w.get("skip_worker.py")
        check("exit-0 solo worker run is a clean measurement", bool(ok) and ok.get("use") is True and str(ok.get("exit")) == "0", json.dumps(ok)[:160] if ok else "missing")
        check("worker run that exits 75 is recorded but not used", bool(sk) and sk.get("use") is False and str(sk.get("exit")) == "75", json.dumps(sk)[:160] if sk else "missing")
        for n in ("ok_worker.py", "skip_worker.py", "load_job.py"):
            lp = os.path.join(home, "jobs", "logs", n[:-3] + ".log")
            txt = open(lp, encoding="utf-8", errors="replace").read() if os.path.exists(lp) else ""
            if n == "skip_worker.py": check("job log of the exit-75 worker ends with EXIT CODE 75", "EXIT CODE 75" in txt)
        check("unknown role kinds start alone (unmeasured)", any("no measured peak yet, runs alone" in l and "kind=other:dry:worker" in l for l in lines))
    finally:
        shutil.rmtree(home, ignore_errors=True)

part1()
part2()

def part3():
    import hashlib, threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    tags = {"models": [{"name": "example-vision:latest", "model": "example-vision:latest", "digest": "sha256:" + "ab12cd34ef56" + "0" * 52},
                       {"name": "other-model:7b", "model": "other-model:7b", "digest": "1234567890abcdef" + "1" * 48}]}
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            b = json.dumps(tags).encode(); self.send_response(200); self.end_headers(); self.wfile.write(b)
    srv = HTTPServer(("127.0.0.1", 0), H); port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    home = tempfile.mkdtemp(prefix="v562_keys_")
    try:
        os.makedirs(os.path.join(home, "jobs"))
        os.environ["RUNNER_OLLAMA_TAGS_URL"] = "http://127.0.0.1:%d/api/tags" % port
        m = load_module(home)
        jd = os.path.join(home, "jobs")
        def key(name, txt):
            p = os.path.join(jd, name); write(p, txt); return m.job_kind(p)[0]
        k = key("a.py", "# runner-lane: gpu\n# runner-kind: vision:p4\n# runner-role: worker\n# runner-model: example-vision\n")
        check("Ollama worker key is kind:role@digest12", k == "vision:p4:worker@ab12cd34ef56", k)
        k = key("b.py", "# runner-lane: gpu\n# runner-kind: vision-load\n# runner-role: load\n# runner-model: example-vision:latest\n")
        check("Ollama load key is kind:role@digest12", k == "vision-load:load@ab12cd34ef56", k)
        k = key("c.py", "# runner-lane: gpu\n# runner-kind: vision:p4\nimport ollama\nbody = {\"model\": \"other-model:7b\"}\n")
        check("model inferred from one model literal", k == "vision:p4@1234567890ab", k)
        k = key("d.py", "# runner-lane: gpu\n# runner-kind: vision:p4\nimport ollama\nx = {'model': 'other-model:7b'}\ny = {'model': 'example-vision'}\n")
        check("two different model literals: no model part", k == "vision:p4", k)
        k = key("e.py", "# runner-lane: gpu\n# runner-kind: vision:p4\n# runner-model: missing-model:1b\n")
        check("model not listed: fallback to @model name", k == "vision:p4@missing-model:1b", k)
        k = key("f.py", "# runner-lane: gpu\n# runner-kind: other:x\nprint('ffmpeg')\n")
        check("non-Ollama job keeps its key", k == "other:x", k)
        wf = os.path.join(jd, "weights.bin"); open(wf, "wb").write(b"weights v1")
        h1 = hashlib.sha256(b"weights v1").hexdigest()[:12]
        k = key("g.py", "# runner-lane: gpu\n# runner-kind: whisper:large\n# runner-model-file: weights.bin\nfrom faster_whisper import WhisperModel\n")
        check("model file key is kind@sha256-12", k == "whisper:large@" + h1, k)
        time.sleep(0.01)
        open(wf, "wb").write(b"weights v2 changed")
        h2 = hashlib.sha256(b"weights v2 changed").hexdigest()[:12]
        k = key("g.py", "# runner-lane: gpu\n# runner-kind: whisper:large\n# runner-model-file: weights.bin\nfrom faster_whisper import WhisperModel\n")
        check("changed model file gives a new key", k == "whisper:large@" + h2, k)
        k = key("h.py", "# runner-lane: gpu\n# runner-kind: demucs\n# runner-model-file: no-such-file.bin\nimport demucs\n")
        check("unreadable model file: key has no model part", k == "demucs", k)
        os.environ["RUNNER_OLLAMA_TAGS_URL"] = "http://127.0.0.1:9/api/tags"
        m2 = load_module(home)
        p = os.path.join(jd, "i.py"); write(p, "# runner-lane: gpu\n# runner-kind: vision:p4\n# runner-role: worker\n# runner-model: example-vision\n")
        k = m2.job_kind(p)[0]
        check("Ollama unreachable: fallback to @model name", k == "vision:p4:worker@example-vision", k)
        log = open(os.path.join(home, "jobs", "runner.log"), encoding="utf-8", errors="replace").read()
        check("fallback is logged", "gpu model key: Ollama /api/tags unreachable" in log and "not found in Ollama /api/tags" in log)
    finally:
        srv.shutdown(); shutil.rmtree(home, ignore_errors=True)

def part4():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    tags = {"models": [{"name": "example-vision:latest", "digest": "sha256:" + "ab12cd34ef56" + "0" * 52}]}
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            b = json.dumps(tags).encode(); self.send_response(200); self.end_headers(); self.wfile.write(b)
    srv = HTTPServer(("127.0.0.1", 0), H); port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    home = tempfile.mkdtemp(prefix="v562_live_")
    try:
        inbox = os.path.join(home, "jobs", "inbox"); os.makedirs(inbox)
        p = os.path.join(inbox, "wk.py")
        write(p, "# runner-lane: gpu\n# runner-kind: vision:p4\n# runner-role: worker\n# runner-model: example-vision\n# runner-readonly: yes\n# runner-notify: never\nimport ollama_placeholder\nimport time\ntime.sleep(4)\n")
        ts = time.time() - 30; os.utime(p, (ts, ts))
        env = dict(os.environ)
        env.update({"RUNNER_HOME": home, "RUNNER_NOTIFY_URL": "http://127.0.0.1:9/", "RUNNER_GOOSE_PS_URL": "http://127.0.0.1:9/api/ps",
                    "RUNNER_OLLAMA_TAGS_URL": "http://127.0.0.1:%d/api/tags" % port,
                    "RUNNER_FAKE_VRAM_FREE_MB": "12000", "RUNNER_FAKE_VRAM_TOTAL_MB": "24000", "RUNNER_BUILD_PATH": os.path.join(home, "none.md")})
        pr = subprocess.Popen([sys.executable, RUNNER], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log = os.path.join(home, "jobs", "runner.log")
        deadline = time.time() + 60
        while time.time() < deadline:
            time.sleep(1)
            if os.path.exists(log) and any(" done wk.py" in l for l in open(log, encoding="utf-8", errors="replace")): break
        time.sleep(1); pr.terminate()
        try: pr.wait(10)
        except Exception: pr.kill()
        lines = [l.rstrip() for l in open(log, encoding="utf-8", errors="replace")]
        for l in lines:
            if "GPU ADMIT" in l or "gpu measure" in l: print("  " + l[9:220])
        full = "vision:p4:worker@ab12cd34ef56"
        check("runner log shows the full key", any("kind=" + full in l for l in lines))
        st = json.load(open(os.path.join(home, "gpu_kind_stats.json")))["kinds"]
        check("stats file uses the full key", full in st, str(sorted(st)))
        check("new model key starts unmeasured and runs alone", any("no measured peak yet, runs alone" in l and full in l for l in lines))
    finally:
        srv.shutdown(); shutil.rmtree(home, ignore_errors=True)
part3()
part4()
print("ALL PASS" if not fails else "FAILED: " + ", ".join(fails))
sys.exit(0 if not fails else 1)
