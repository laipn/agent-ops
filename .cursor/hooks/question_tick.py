"""Portable tick: reclassify recorded questions at least every 5 minutes.

Cursor has no timer hook. Run this script at least every 5 minutes, and at
least every hour for the open-question dump. It reclassifies each tracked
question task, reports unanswered questions, moves an answered task to Done
after an hour with no follow-up, and dumps the open questions every hour
when that list is not identical to the previous dump. This check does not
answer a question, start a worker, or wait.

Usage:
    python question_tick.py
    python question_tick.py --conversation-id ID
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import question_state as qs  # noqa: E402


def _tick_one(conversation_id, now):
    if not conversation_id:
        return ""
    if qs.save_failed(conversation_id):
        return qs.MISS_MESSAGE

    def decide(current):
        qs.reclassify(current, now)
        qs.note_open_questions(current, now)
        missing = qs.missing_questions(current)
        followup = qs.followup_for(current, now, include_miss=bool(missing))
        if missing:
            current["pending_miss"] = True
            current["question_due"] = True
        current["_followup"] = followup

    try:
        updated = qs.update_state(conversation_id, decide)
    except Exception as exc:
        sys.stderr.write("open-question tick failed: %s\n" % exc)
        return qs.MISS_MESSAGE
    return updated.pop("_followup", "") or ""


def main(argv=None):
    parser = argparse.ArgumentParser(description="Reclassify recorded user questions.")
    parser.add_argument("--conversation-id", default="")
    args = parser.parse_args(argv)
    now = time.time()
    followups = []
    if args.conversation_id:
        text = _tick_one(args.conversation_id, now)
        if text:
            followups.append(text)
    else:
        try:
            paths = qs.list_state_files()
        except qs.StateError as exc:
            sys.stderr.write("open-question tick failed: %s\n" % exc)
            print(json.dumps({"followup_message": qs.MISS_MESSAGE}))
            return 0
        for path in paths:
            try:
                state = qs._read_state_file(path)
            except qs.StateError:
                followups.append(qs.MISS_MESSAGE)
                continue
            conversation_id = state.get("conversation_id")
            if not conversation_id:
                continue
            text = _tick_one(conversation_id, now)
            if text:
                followups.append(text)
    if followups:
        print(json.dumps({"followup_message": "\n\n".join(followups)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
