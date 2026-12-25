# Ollama-specific helper for the hidden job runner.
# Owns the runner's Ollama on 127.0.0.1:11434: parallel slots match the gpu
# kind's num_workers after in-flight asks finish, the named model is loaded by
# this helper, and a model that is not fully on the GPU is reloaded or admission
# stops. While asks are in flight the live slot count stays as it is. Goose on
# 11435 is never touched. Tests set RUNNER_OLLAMA_FAKE=1 so this module never
# starts a real server.
import json, os, re, subprocess, time, urllib.error, urllib.request

IS_NT = (os.name == "nt")
CNW = 0x08000000 if IS_NT else 0
HOST = os.environ.get("RUNNER_OLLAMA_HOST") or "http://127.0.0.1:11434"
TAGS = HOST.rstrip("/") + "/api/tags"
PS = HOST.rstrip("/") + "/api/ps"
GENERATE = HOST.rstrip("/") + "/api/generate"
EXE = os.environ.get("RUNNER_OLLAMA_EXE") or os.path.join(
    os.path.expanduser("~"), "AppData", "Local", "Programs", "Ollama", "ollama.exe")
SERVER_LOG = os.environ.get("RUNNER_OLLAMA_SERVER_LOG") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "ollama-serve.log")
NUM_CTX = int(float(os.environ.get("RUNNER_OLLAMA_NUM_CTX") or 4096))
KEEP = os.environ.get("RUNNER_OLLAMA_KEEP_ALIVE") or "2m"
SPILL_BYTES = 256 * 1048576.0
FAKE = os.environ.get("RUNNER_OLLAMA_FAKE") == "1"
STATE = {"slots": None, "model": None, "size": 10e9, "size_vram": 10e9, "restarts": 0, "loads": 0}


def fake_enabled():
    return os.environ.get("RUNNER_OLLAMA_FAKE") == "1" or FAKE


def spill_gap(size, size_vram):
    size = float(size or 0); size_vram = float(size_vram or 0)
    return size > 0 and size - size_vram > max(SPILL_BYTES, 0.02 * size)


def _get(url, timeout=5):
    return json.loads(urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=timeout).read())


def port_up():
    if fake_enabled():
        return STATE.get("slots") is not None
    try:
        _get(TAGS, timeout=3); return True
    except Exception:
        return False


def loaded_models():
    """Models listed by GET /api/ps on 11434."""
    if fake_enabled():
        if not STATE.get("model"):
            return []
        return [{"name": STATE["model"], "model": STATE["model"],
                 "size": STATE.get("size") or 0, "size_vram": STATE.get("size_vram") or 0}]
    try:
        return _get(PS, timeout=5).get("models") or []
    except Exception:
        return []


def model_record(model):
    want = (model or "").lower()
    wants = {want, want + ":latest"} if want and ":" not in want.split("/")[-1] else {want}
    for m in loaded_models():
        names = {str(m.get("name") or "").lower(), str(m.get("model") or "").lower()}
        if names & wants:
            return m
    return None


def model_fully_on_gpu(model):
    rec = model_record(model)
    if rec is None:
        return False
    return not spill_gap(rec.get("size"), rec.get("size_vram"))


def spilled_models():
    out = []
    for m in loaded_models():
        if spill_gap(m.get("size"), m.get("size_vram")):
            sz = float(m.get("size") or 0); sv = float(m.get("size_vram") or 0)
            out.append("%s on :11434 (%.1f of %.1f GB on GPU)" % (
                m.get("name") or m.get("model"), sv / 1e9, sz / 1e9))
    return out


def _ps(cmd):
    p = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", cmd],
        text=True, capture_output=True, creationflags=CNW, stdin=subprocess.DEVNULL)
    return p.stdout or ""


def _pids_named(name):
    if not IS_NT:
        return []
    out = _ps("Get-CimInstance Win32_Process -Filter \"Name='%s'\" | Select-Object -ExpandProperty ProcessId" % name)
    got = []
    for line in out.splitlines():
        line = line.strip()
        if line.isdigit():
            got.append(int(line))
    return got


def _listen_pid(port):
    if not IS_NT:
        return None
    out = _ps(
        "Get-NetTCPConnection -LocalPort %d -State Listen -ErrorAction SilentlyContinue | "
        "Select-Object -ExpandProperty OwningProcess -Unique" % port)
    for line in out.splitlines():
        line = line.strip()
        if line.isdigit():
            return int(line)
    return None


def goose_pid():
    return _listen_pid(11435)


def vision_serve_pid():
    return _listen_pid(11434)


def _slots_from_log(path):
    """Last OLLAMA_NUM_PARALLEL in <path>, or None. Reads only the tail."""
    if not path or not os.path.exists(path):
        return None
    last = None
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 65536), os.SEEK_SET)
            text = fh.read().decode("utf-8", "replace")
        for line in text.splitlines():
            if "OLLAMA_NUM_PARALLEL:" not in line:
                continue
            tail = line.split("OLLAMA_NUM_PARALLEL:", 1)[1]
            num = []
            for ch in tail:
                if ch.isdigit():
                    num.append(ch)
                elif num:
                    break
            if num:
                last = int("".join(num))
    except Exception:
        return last
    return last


def live_slots():
    """Slot count of the running 11434 server, from llama-server -np, else the
    runner's own serve log, else the count this process last started."""
    if fake_enabled():
        return STATE.get("slots")
    pid = vision_serve_pid()
    if pid is None:
        return None
    out = _ps(
        "Get-CimInstance Win32_Process -Filter \"Name='llama-server.exe'\" | "
        "Where-Object { $_.ParentProcessId -eq %d } | ForEach-Object { $_.CommandLine }" % pid)
    for line in out.splitlines():
        parts = line.split()
        if "-np" in parts:
            try:
                return int(parts[parts.index("-np") + 1])
            except ValueError:
                return None
    logged = _slots_from_log(SERVER_LOG)
    if logged is not None:
        return logged
    return STATE.get("slots")


def _kill_pid(pid):
    subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, creationflags=CNW, stdin=subprocess.DEVNULL)


def stop_vision_server():
    """Stop only the 11434 Ollama. Never stops Goose on 11435."""
    if fake_enabled():
        STATE["slots"] = None; STATE["model"] = None; return
    goose = goose_pid()
    pid = vision_serve_pid()
    if pid is not None and pid != goose:
        kids = _ps(
            "Get-CimInstance Win32_Process -Filter \"Name='llama-server.exe'\" | "
            "Where-Object { $_.ParentProcessId -eq %d } | Select-Object -ExpandProperty ProcessId" % pid)
        for line in kids.splitlines():
            line = line.strip()
            if line.isdigit():
                _kill_pid(int(line))
        _kill_pid(pid)
    for tray in _pids_named("ollama app.exe"):
        if tray != goose:
            _kill_pid(tray)
    owner_11435 = goose_pid()
    for serve in _pids_named("ollama.exe"):
        if serve == goose or serve == owner_11435:
            continue
        cmd = _ps("Get-CimInstance Win32_Process -Filter \"ProcessId=%d\" | Select-Object -ExpandProperty CommandLine" % serve)
        if "serve" in cmd.lower() and "11435" not in cmd:
            _kill_pid(serve)
    for _ in range(40):
        if not port_up():
            return
        time.sleep(0.25)


def start_vision_server(slots, log_path=None):
    slots = max(1, int(slots))
    if fake_enabled():
        STATE["slots"] = slots; STATE["restarts"] = int(STATE.get("restarts") or 0) + 1
        STATE["model"] = None
        above = os.environ.get("RUNNER_FAKE_OLLAMA_SPILL_ABOVE")
        size = float(os.environ.get("RUNNER_FAKE_OLLAMA_SIZE") or STATE.get("size") or 10e9)
        STATE["size"] = size
        if above not in (None, "") and slots > int(above):
            STATE["size_vram"] = size * 0.78
        else:
            STATE["size_vram"] = size
        return slots
    env = os.environ.copy()
    env["OLLAMA_NUM_PARALLEL"] = str(slots)
    env["OLLAMA_HOST"] = "127.0.0.1:11434"
    logf = subprocess.DEVNULL
    opened = None
    if log_path:
        opened = open(log_path, "a", encoding="utf-8")
        logf = opened
    subprocess.Popen([EXE, "serve"], env=env, creationflags=CNW, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=logf, stderr=logf)
    STATE["slots"] = slots
    for _ in range(40):
        if port_up():
            if opened:
                try: opened.close()
                except Exception: pass
            return slots
        time.sleep(0.5)
    if opened:
        try: opened.close()
        except Exception: pass
    raise RuntimeError("Ollama did not come back on 11434")


def load_model(model, keep=None, num_ctx=None):
    keep = KEEP if keep is None else keep
    num_ctx = NUM_CTX if num_ctx is None else int(num_ctx)
    if fake_enabled():
        STATE["model"] = model; STATE["loads"] = int(STATE.get("loads") or 0) + 1
        above = os.environ.get("RUNNER_FAKE_OLLAMA_SPILL_ABOVE")
        size = float(STATE.get("size") or 10e9)
        slots = int(STATE.get("slots") or 1)
        oom = os.environ.get("RUNNER_FAKE_OLLAMA_OOM_ABOVE")
        if oom not in (None, "") and slots > int(oom):
            STATE["model"] = None
            raise MemoryError("fake Ollama load OOM at %d slots" % slots)
        if above not in (None, "") and slots > int(above):
            STATE["size_vram"] = size * 0.78
        else:
            STATE["size_vram"] = size
        return model_record(model)
    body = json.dumps({"model": model, "keep_alive": keep, "stream": False,
                       "options": {"num_ctx": num_ctx}}).encode("utf-8")
    req = urllib.request.Request(GENERATE, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=600).read()
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode("utf-8", "replace")
        except Exception:
            detail = str(e)
        low = detail.lower()
        if e.code >= 500 and ("out of memory" in low or "cudamalloc" in low or "failed to allocate" in low):
            raise MemoryError(detail[:300] or str(e))
        raise RuntimeError("Ollama load HTTP %s: %s" % (e.code, (detail or str(e))[:200]))
    return model_record(model)


def ensure_slots(slots, log_path=None):
    """Restart 11434 when its slot count is not <slots>. Returns the live slot count."""
    slots = max(1, int(slots))
    have = live_slots() if port_up() else None
    if port_up() and have == slots:
        return slots
    stop_vision_server()
    start_vision_server(slots, log_path=log_path)
    have = live_slots()
    if have is None:
        have = slots
    if have != slots:
        raise RuntimeError("vision server slots %s, runner wants %d" % (have, slots))
    return have


def ensure_ready(model, slots, log_path=None, num_ctx=None):
    """Make 11434 run <slots> parallel slots and load <model> fully on the GPU.
    Returns (ok, slots, spilled, message). Does not lower the slot count; the
    caller lowers num_workers and calls again."""
    slots = max(1, int(slots))
    try:
        ensure_slots(slots, log_path=log_path)
        rec = model_record(model)
        if rec is None or spill_gap((rec or {}).get("size"), (rec or {}).get("size_vram")):
            load_model(model, num_ctx=num_ctx)
            rec = model_record(model)
        if rec is None:
            return False, slots, False, "Ollama did not list %s after load" % model
        spilled = spill_gap(rec.get("size"), rec.get("size_vram"))
        have = live_slots()
        if have != slots:
            return False, slots, spilled, "slots %s != runner %d" % (have, slots)
        if spilled:
            sz = float(rec.get("size") or 0); sv = float(rec.get("size_vram") or 0)
            return False, slots, True, "%s spilled: %.1f of %.1f GB on GPU at %d slots" % (
                model, sv / 1e9, sz / 1e9, slots)
        return True, slots, False, "slots %d; %s fully on GPU" % (slots, model)
    except MemoryError as e:
        return False, slots, True, "load OOM at %d slots: %s" % (slots, str(e)[:160])
    except Exception as e:
        return False, slots, False, "%s: %s" % (type(e).__name__, str(e)[:160])


def fit_slots(model, want, log_path=None, num_ctx=None, floor=1):
    """Load <model> fully on the GPU at as many slots as fit, never above <want>.
    Tries <want> first, then binary-searches downward. Returns (ok, fitted_slots, message)."""
    want = max(floor, int(want))
    ok, slots, spilled, msg = ensure_ready(model, want, log_path=log_path, num_ctx=num_ctx)
    if ok:
        return True, slots, msg
    if not spilled:
        return False, want, msg
    lo, hi = floor, want - 1
    best = None
    last = msg
    while lo <= hi:
        mid = (lo + hi) // 2
        ok, slots, spilled, msg = ensure_ready(model, mid, log_path=log_path, num_ctx=num_ctx)
        last = msg
        if ok:
            best = slots
            lo = mid + 1
        elif spilled:
            hi = mid - 1
        else:
            return False, mid, msg
    if best is None:
        ok, slots, spilled, msg = ensure_ready(model, floor, log_path=log_path, num_ctx=num_ctx)
        return (ok, slots, msg) if ok else (False, floor, msg)
    ok, slots, spilled, msg = ensure_ready(model, best, log_path=log_path, num_ctx=num_ctx)
    return (True, slots, msg) if ok else (False, best, msg)
