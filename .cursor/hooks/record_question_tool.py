"""postToolUse recorder: mark a question as being answered when a worker is forked.

Cursor sends the tool event as JSON on stdin. This hook records a new Task,
CreateAgent, or CreateGoal whose job is that answer. SendToAgent to an
existing worker does not count. This hook does not start a worker and does
not wait.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import question_state as qs  # noqa: E402


def main():
    try:
        event = json.load(sys.stdin)
    except Exception:
        return 0
    conversation_id = event.get("conversation_id")
    generation_id = event.get("generation_id")
    now = time.time()

    def mutate(state):
        expected = state.get("generation_id")
        if expected and generation_id and expected != generation_id:
            return
        qs.reclassify(state, now)
        if state.get("tasks") or state.get("questions") or state.get("question_due"):
            qs.mark_fork(state, event, now)
        qs.note_open_questions(state, now)

    try:
        qs.update_state(conversation_id, mutate)
    except Exception as exc:
        sys.stderr.write("open-question tool record failed: %s\n" % exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
