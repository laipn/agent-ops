"""beforeSubmitPrompt hook: start the 5-minute question tick if it is not running.

Cursor has no timer hook. This hook starts a background loop that runs
question_tick.py every 5 minutes while the machine stays up. It does not
block the prompt, answer a question, or start a worker.
"""
import json
import os
import subprocess
import sys
import tempfile
import time

HOOKS = os.path.dirname(os.path.abspath(__file__))
LOOP = os.path.join(HOOKS, "question_tick_loop.py")
STATE_DIR = os.path.join(tempfile.gettempdir(), "agent-ops-question-tick")
PID_PATH = os.path.join(STATE_DIR, "loop.pid")
STAMP_PATH = os.path.join(STATE_DIR, "loop.stamp")


def _pid_running(pid):
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _loop_alive():
    try:
        with open(PID_PATH, encoding="utf-8") as f:
            pid = int(f.read().strip() or "0")
    except (OSError, ValueError):
        return False
    if not _pid_running(pid):
        return False
    try:
        age = time.time() - os.path.getmtime(STAMP_PATH)
    except OSError:
        return False
    return age < 900


def _start_loop():
    os.makedirs(STATE_DIR, exist_ok=True)
    log_path = os.path.join(STATE_DIR, "loop.log")
    log = open(log_path, "a", encoding="utf-8")
    kwargs = {
        "args": [sys.executable, LOOP],
        "stdout": log,
        "stderr": log,
        "cwd": os.path.dirname(HOOKS),
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
            subprocess, "DETACHED_PROCESS", 0
        )
        kwargs["close_fds"] = False
    else:
        kwargs["start_new_session"] = True
        kwargs["close_fds"] = True
    proc = subprocess.Popen(**kwargs)
    with open(PID_PATH, "w", encoding="utf-8") as f:
        f.write(str(proc.pid))
    with open(STAMP_PATH, "w", encoding="utf-8") as f:
        f.write(str(time.time()))


def main():
    try:
        json.load(sys.stdin)
    except Exception:
        print(json.dumps({"continue": True}))
        return 0
    try:
        if not _loop_alive():
            _start_loop()
    except Exception as exc:
        sys.stderr.write("question tick start failed: %s\n" % exc)
    print(json.dumps({"continue": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
