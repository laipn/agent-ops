"""beforeSubmitPrompt recorder: save the user prompt and whether work was running.

Cursor sends the prompt as JSON on stdin. This hook does not block the prompt
and does not start a session. The stop check reads the record.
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
        print(json.dumps({"continue": True}))
        return 0
    prompt = event.get("prompt") or ""
    conversation_id = event.get("conversation_id")
    state = hs.load_state(conversation_id)
    followup = hs.is_followup_prompt(prompt)
    pending = bool(state.get("pending_miss"))
    if followup or pending:
        state["prompt"] = prompt
        state["followup"] = True
        state["work_was_running"] = True
        state["is_new_task"] = True
        state["pending_miss"] = True
    else:
        previous_reply = state.get("last_reply") or ""
        state["prompt"] = prompt
        state["followup"] = False
        state["work_was_running"] = hs.work_running(previous_reply)
        state["is_new_task"] = hs.is_new_task(prompt)
        state["links_before_turn"] = list(state.get("last_reply_links") or [])
        state["pending_miss"] = False
    state["generation_id"] = event.get("generation_id")
    hs.save_state(conversation_id, state)
    print(json.dumps({"continue": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
