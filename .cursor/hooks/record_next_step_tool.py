"""postToolUse recorder: save a sent next step or a newly linked worker.

Cursor sends the tool event as JSON on stdin. This hook records SendToAgent
and Task launches. It does not send the next step.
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

    def mutate(state):
        expected = state.get("generation_id")
        if expected and generation_id and expected != generation_id:
            return
        linked = list(state.get("linked") or [])
        unfinished = list(state.get("unfinished") or [])
        sent = list(state.get("sent") or [])
        for worker in ns.launched_worker_ids(event):
            if worker not in linked:
                linked.append(worker)
        name, payload = ns.unwrap_tool(event)
        if name in ns.SEND_TOOLS or name.endswith("sendtoagent") or (
            name in ns.LAUNCH_TOOLS and payload.get("resume")
        ):
            for worker in ns.sent_worker_ids(event):
                if worker not in linked:
                    linked.append(worker)
                if worker not in sent:
                    sent.append(worker)
        state["linked"] = linked
        state["unfinished"] = unfinished
        state["sent"] = sent
        report = ns.tool_report_text(event)
        if ns.is_worker_report(report):
            ns.apply_report(state, report)

    try:
        ns.update_state(conversation_id, mutate)
    except Exception as exc:
        sys.stderr.write("coordinator next-step tool record failed: %s\n" % exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
