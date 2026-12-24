"""stop hook: block a coordinator stop until each unfinished linked worker got the next step.

When the agent finishes, if a worker reported unfinished work and that worker
was not sent a next step, return a followup_message that reports the miss.
This check does not send the next step.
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
    if event.get("status") != "completed":
        return 0
    conversation_id = event.get("conversation_id")
    generation_id = event.get("generation_id")
    if ns.save_failed():
        print(json.dumps({"followup_message": ns.MISS_MESSAGE}))
        return 0
    try:
        state = ns.load_state(conversation_id)
    except ns.StateError:
        print(json.dumps({"followup_message": ns.MISS_MESSAGE}))
        return 0
    if not state:
        return 0
    expected = state.get("generation_id")
    if expected and generation_id and expected != generation_id:
        return 0
    due = bool(state.get("report_due") or state.get("pending_miss") or state.get("unfinished"))
    missing = ns.missing_next_steps(state) if due else []
    if not missing:
        def clear_turn(current):
            current_generation = current.get("generation_id")
            if current_generation and generation_id and current_generation != generation_id:
                return
            current["pending_miss"] = False
            current["report_due"] = False
            if not (current.get("unfinished") or current.get("linked")):
                current["_delete"] = True
        try:
            updated = ns.update_state(conversation_id, clear_turn)
        except Exception as exc:
            sys.stderr.write("coordinator next-step stop failed: %s\n" % exc)
            return 0
        if updated.get("_delete"):
            ns.delete_state(conversation_id)
        return 0

    def mutate(current):
        current_generation = current.get("generation_id")
        if current_generation and generation_id and current_generation != generation_id:
            current["_stale"] = True
            return
        current["pending_miss"] = True
        current["report_due"] = True

    try:
        updated = ns.update_state(conversation_id, mutate)
    except Exception as exc:
        sys.stderr.write("coordinator next-step stop failed: %s\n" % exc)
        print(json.dumps({"followup_message": ns.MISS_MESSAGE}))
        return 0
    if updated.get("_stale"):
        return 0
    ids = ", ".join(missing)
    print(json.dumps({
        "followup_message": ns.MISS_MESSAGE + " Unfinished workers: " + ids + "."
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
