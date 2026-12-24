"""afterAgentResponse recorder: save the assistant reply for the next-step check.

A user-visible worker notice is recorded and does not count as sending the
next step. The stop check still requires a sent next step.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import next_step_state as ns  # noqa: E402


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
        state["last_reply"] = reply
        state["last_reply_generation"] = generation_id or expected

    try:
        ns.update_state(conversation_id, mutate)
    except Exception as exc:
        sys.stderr.write("coordinator next-step reply record failed: %s\n" % exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
