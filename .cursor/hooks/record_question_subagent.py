"""subagentStop recorder: reclassify a question when its forked worker finishes.

If the worker report answers the question, move its task to Done right away.
If the worker finished without that answer, mark the question unanswered.
This hook does not start a worker and does not wait.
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
    worker_id = (
        event.get("subagent_id")
        or event.get("agent_id")
        or event.get("agentId")
        or ""
    )
    report = (
        event.get("text")
        or event.get("last_message")
        or event.get("result")
        or ""
    )
    if isinstance(report, dict):
        report = json.dumps(report)
    now = time.time()

    def mutate(state):
        expected = state.get("generation_id")
        if expected and generation_id and expected != generation_id:
            return
        qs.reclassify(state, now)
        if report:
            qs.mark_reply(state, report, now)
        if worker_id:
            qs.mark_worker_finished(state, worker_id, None, now)
        qs.reclassify(state, now)
        qs.note_open_questions(state, now)
        if qs.open_questions(state):
            state["pending_miss"] = True
            state["question_due"] = True
            state["_followup"] = qs.followup_for(state, now, include_miss=True)

    try:
        updated = qs.update_state(conversation_id, mutate)
    except Exception as exc:
        sys.stderr.write("open-question subagent record failed: %s\n" % exc)
        return 0
    followup = ""
    if isinstance(updated, dict):
        followup = updated.pop("_followup", "") or ""
    status = event.get("status")
    if followup and (status in (None, "", "completed")):
        print(json.dumps({"followup_message": followup}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
