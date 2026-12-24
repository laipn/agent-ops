"""afterAgentResponse recorder: save the assistant reply and its worker links.

Cursor sends the reply text as JSON on stdin. This hook records it for the
stop check. It does not start a session.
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
    conversation_id = event.get("conversation_id")
    reply = event.get("text") or ""
    state = hs.load_state(conversation_id)
    state["last_reply"] = reply
    state["last_reply_links"] = hs.worker_links(reply)
    hs.save_state(conversation_id, state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
