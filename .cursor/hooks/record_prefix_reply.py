"""afterAgentResponse recorder: save the assistant reply for the prefix check.

Cursor sends the reply text as JSON on stdin. This hook records the first
line for the stop check. It does not rewrite the reply.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prefix_state as ps  # noqa: E402


def main():
    try:
        event = json.load(sys.stdin)
    except Exception:
        return 0
    conversation_id = event.get("conversation_id")
    generation_id = event.get("generation_id")
    reply = event.get("text") or ""

    def mutate(state):
        expected = state.get("generation_id")
        if expected and generation_id and expected != generation_id:
            return
        state["last_reply"] = ps.first_line(reply)
        state["last_reply_generation"] = generation_id or expected

    try:
        ps.update_state(conversation_id, mutate)
    except Exception as exc:
        sys.stderr.write("reply prefix record failed: %s\n" % exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
