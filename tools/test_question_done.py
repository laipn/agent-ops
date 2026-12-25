"""Tests for the one-hour Done wait and same-point follow-up reopen."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(ROOT, ".cursor", "hooks")
sys.path.insert(0, HOOKS)
import question_state as qs  # noqa: E402


QUESTION = "What type of failures and warnings remain after the type fixes?"
FOLLOW = "What type of failures remain after those type fixes?"
CHAIN_A = "Are you outperforming the body-tracking at finding faces?"
CHAIN_B = "Did face finding beat body tracking?"
HOUR = 3600


class QuestionDoneTests(unittest.TestCase):
    def test_answered_task_stays_open_for_an_hour(self):
        state = {}
        qs.record_asked(state, [QUESTION], now=10)
        qs.mark_reply(state, "ANSWER: Overlay gaps remain. Track names are agent logic.", now=11)
        qs.reclassify(state, now=11)
        tasks = state.get("tasks") or []
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["status"], qs.STATUS_ANSWERED)
        qs.reclassify(state, now=11 + HOUR - 1)
        tasks = state.get("tasks") or []
        self.assertEqual(tasks[0]["status"], qs.STATUS_ANSWERED)
        qs.reclassify(state, now=11 + HOUR)
        tasks = state.get("tasks") or []
        self.assertEqual(tasks[0]["status"], qs.STATUS_DONE)

    def test_follow_up_during_the_hour_reopens_the_same_task(self):
        state = {}
        qs.record_asked(state, [QUESTION], now=10)
        qs.mark_reply(state, "ANSWER: Overlay gaps remain. Track names are agent logic.", now=11)
        qs.reclassify(state, now=11)
        qs.record_asked(state, [FOLLOW], now=12)
        tasks = state.get("tasks") or []
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["status"], qs.STATUS_UNANSWERED)
        self.assertIn(QUESTION, tasks[0].get("chain") or [tasks[0]["text"]])

    def test_follow_up_takes_the_same_task_out_of_done(self):
        state = {}
        qs.record_asked(state, [QUESTION], now=10)
        qs.mark_reply(state, "ANSWER: Overlay gaps remain. Track names are agent logic.", now=11)
        qs.reclassify(state, now=11 + HOUR)
        tasks = state.get("tasks") or []
        self.assertEqual(tasks[0]["status"], qs.STATUS_DONE)
        qs.record_asked(state, [FOLLOW], now=12 + HOUR)
        tasks = state.get("tasks") or []
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["status"], qs.STATUS_UNANSWERED)
        self.assertIn(QUESTION, tasks[0].get("chain") or [tasks[0]["text"]])

    def test_question_chain_stays_one_task(self):
        state = {}
        qs.record_asked(state, [CHAIN_A, CHAIN_B], now=10)
        tasks = state.get("tasks") or []
        self.assertEqual(len(tasks), 1)
        chain = tasks[0].get("chain") or []
        self.assertEqual(len(chain), 2)
        self.assertIn(CHAIN_A, chain)
        self.assertIn(CHAIN_B, chain)


if __name__ == "__main__":
    unittest.main()
