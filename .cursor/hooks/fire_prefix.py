"""beforeSubmitPrompt hook: fire the prefix event before a user-visible reply.

Cursor sends the prompt as JSON on stdin. This hook records that a reply is
due and does not block the prompt. The stop check reads the record.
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
        print(json.dumps({"continue": True}))
        return 0
    prompt = event.get("prompt") or ""
    conversation_id = event.get("conversation_id")
    generation_id = event.get("generation_id")

    def mutate(state):
        followup = ps.is_followup_prompt(prompt)
        pending = bool(state.get("pending_miss"))
        state["prefix_due"] = True
        state["followup"] = followup or pending
        state["pending_miss"] = followup or pending
        state["generation_id"] = generation_id
        state.pop("last_reply", None)
        state.pop("last_reply_generation", None)
        state.pop("prompt", None)

    try:
        ps.update_state(conversation_id, mutate)
    except Exception as exc:
        sys.stderr.write("reply prefix fire failed: %s\n" % exc)
    print(json.dumps({"continue": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
