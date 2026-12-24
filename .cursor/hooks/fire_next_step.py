"""beforeSubmitPrompt hook: record a worker report for the next-step check.

Cursor sends the prompt as JSON on stdin. This hook records unfinished linked
workers from a worker report. It does not block the prompt.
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
        print(json.dumps({"continue": True}))
        return 0
    prompt = event.get("prompt") or ""
    conversation_id = event.get("conversation_id")
    generation_id = event.get("generation_id")

    def mutate(state):
        followup = ns.is_followup_prompt(prompt)
        pending = bool(state.get("pending_miss"))
        current_generation = state.get("generation_id")
        outstanding = bool(ns.missing_next_steps(state) or state.get("report_due") or pending)
        if (
            current_generation
            and generation_id
            and current_generation != generation_id
            and outstanding
            and not followup
            and not ns.is_worker_report(prompt)
        ):
            return
        state["generation_id"] = generation_id
        state["followup"] = followup or pending
        if followup:
            state["pending_miss"] = True
            state["report_due"] = True
            return
        state.pop("last_reply", None)
        if ns.is_worker_report(prompt):
            ns.apply_report(state, prompt)
        else:
            state["report_due"] = bool(ns.missing_next_steps(state) or state.get("unfinished"))
        state["pending_miss"] = pending or bool(ns.missing_next_steps(state))

    try:
        ns.update_state(conversation_id, mutate)
    except Exception as exc:
        sys.stderr.write("coordinator next-step fire failed: %s\n" % exc)
    print(json.dumps({"continue": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
