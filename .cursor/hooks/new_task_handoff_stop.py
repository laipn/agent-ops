"""stop hook: report a missed new-task handoff.

When the agent finishes, if the user gave a new task while work was already
running and the reply has no new worker link, return a followup_message that
reports the miss. This check does not start the session.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import handoff_state as hs  # noqa: E402


def main():
    try:
        event = json.load(sys.stdin)
    except Exception:
        return 0
    if event.get("status") != "completed":
        return 0
    conversation_id = event.get("conversation_id")
    state = hs.load_state(conversation_id)
    if not state:
        return 0
    pending = bool(state.get("pending_miss"))
    condition = pending or (
        bool(state.get("work_was_running")) and bool(state.get("is_new_task"))
    )
    if not condition:
        state["pending_miss"] = False
        hs.save_state(conversation_id, state)
        return 0
    reply = state.get("last_reply") or ""
    previous_links = state.get("links_before_turn") or []
    if hs.new_worker_links(reply, previous_links):
        state["pending_miss"] = False
        hs.save_state(conversation_id, state)
        return 0
    state["pending_miss"] = True
    hs.save_state(conversation_id, state)
    print(json.dumps({"followup_message": hs.MISS_MESSAGE}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
