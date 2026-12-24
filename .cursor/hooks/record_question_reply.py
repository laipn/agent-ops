"""afterAgentResponse recorder: save whether the reply actually answered.

A STATUS or PLAN line that only says the check is underway does not count
as an answer. Forking a worker is recorded separately. This hook does not
rewrite the reply.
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
    reply = event.get("text") or ""
    now = time.time()

    def mutate(state):
        expected = state.get("generation_id")
        if expected and generation_id and expected != generation_id:
            return
        state["last_reply"] = reply
        qs.reclassify(state, now)
        qs.mark_reply(state, reply, now)
        qs.reclassify(state, now)
        qs.note_open_questions(state, now)

    try:
        qs.update_state(conversation_id, mutate)
    except Exception as exc:
        sys.stderr.write("open-question reply record failed: %s\n" % exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
