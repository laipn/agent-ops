"""Background loop: run question_tick.py every 5 minutes.

Cursor has no timer hook. ensure_question_tick.py starts this loop.
The loop writes tick output to a log. It does not deliver a follow-up
to the agent. The stop hook still reports a miss on the next completed
turn. A cloud VM that hibernates stops this loop until the next prompt
starts it again.
"""
import os
import subprocess
import sys
import tempfile
import time

HOOKS = os.path.dirname(os.path.abspath(__file__))
TICK = os.path.join(HOOKS, "question_tick.py")
STATE_DIR = os.path.join(tempfile.gettempdir(), "agent-ops-question-tick")
STAMP_PATH = os.path.join(STATE_DIR, "loop.stamp")
INTERVAL_S = 300


def main():
    os.makedirs(STATE_DIR, exist_ok=True)
    while True:
        try:
            subprocess.run(
                [sys.executable, TICK],
                cwd=os.path.dirname(HOOKS),
                timeout=60,
                check=False,
            )
        except Exception as exc:
            sys.stderr.write("question tick loop failed: %s\n" % exc)
        try:
            with open(STAMP_PATH, "w", encoding="utf-8") as f:
                f.write(str(time.time()))
        except OSError:
            pass
        time.sleep(INTERVAL_S)


if __name__ == "__main__":
    sys.exit(main())
