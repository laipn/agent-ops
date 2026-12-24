"""stop hook: report a user-visible reply that has no prefix line.

When the agent finishes, if a prefix was due and the reply has no prefix
line, return a followup_message that reports the miss. This check does not
rewrite the reply.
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
    if event.get("status") != "completed":
        return 0
    conversation_id = event.get("conversation_id")
    generation_id = event.get("generation_id")
    if ps.save_failed():
        print(json.dumps({"followup_message": ps.MISS_MESSAGE}))
        return 0
    state = ps.load_state(conversation_id)
    if not state:
        return 0
    if state.get("last_reply") and not (state.get("prefix_due") or state.get("pending_miss")):
        print(json.dumps({"followup_message": ps.MISS_MESSAGE}))
        return 0
    if not (state.get("prefix_due") or state.get("pending_miss")):
        return 0
    expected = state.get("generation_id")
    recorded = state.get("last_reply_generation")
    if expected and generation_id and expected != generation_id:
        return 0
    if expected and recorded and expected != recorded:
        reply = ""
    else:
        reply = state.get("last_reply") or ""
    if ps.has_prefix(reply):
        ps.delete_state(conversation_id)
        return 0
    def mutate(state):
        state["pending_miss"] = True
        state.pop("last_reply", None)
    try:
        ps.update_state(conversation_id, mutate)
    except Exception as exc:
        sys.stderr.write("reply prefix stop failed: %s\n" % exc)
    print(json.dumps({"followup_message": ps.MISS_MESSAGE}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
