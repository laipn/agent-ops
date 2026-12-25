"""Tests for the agent-ops live Cursor hook installer."""
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(ROOT, ".cursor", "hooks")
sys.path.insert(0, HOOKS)
import install_agent_ops_hooks as inst  # noqa: E402


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="hook-install-test-")
        self.home = os.path.join(self.tmp, "home")
        self.user_cursor = os.path.join(self.home, ".cursor")
        os.makedirs(self.user_cursor)
        self.trigger = os.path.join(self.tmp, "agent-trigger")
        shutil.copytree(os.path.join(ROOT, ".cursor"), os.path.join(self.trigger, ".cursor"))
        self.old_home = os.environ.get("HOME")
        self.old_userprofile = os.environ.get("USERPROFILE")
        self.old_trigger = os.environ.get("AGENT_TRIGGER_DIR")
        self.old_project = os.environ.get("CURSOR_PROJECT_DIR")
        os.environ["HOME"] = self.home
        os.environ["USERPROFILE"] = self.home
        os.environ["AGENT_TRIGGER_DIR"] = self.trigger
        os.environ.pop("CURSOR_PROJECT_DIR", None)

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self.old_home
        if self.old_userprofile is None:
            os.environ.pop("USERPROFILE", None)
        else:
            os.environ["USERPROFILE"] = self.old_userprofile
        if self.old_trigger is None:
            os.environ.pop("AGENT_TRIGGER_DIR", None)
        else:
            os.environ["AGENT_TRIGGER_DIR"] = self.old_trigger
        if self.old_project is None:
            os.environ.pop("CURSOR_PROJECT_DIR", None)
        else:
            os.environ["CURSOR_PROJECT_DIR"] = self.old_project
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _partial_user_install(self):
        hooks = os.path.join(self.user_cursor, "hooks")
        os.makedirs(hooks, exist_ok=True)
        shutil.copy2(
            os.path.join(ROOT, ".cursor", "hooks", "fire_question.py"),
            os.path.join(hooks, "fire_question.py"),
        )
        shutil.copy2(
            os.path.join(ROOT, ".cursor", "hooks", "question_stop.py"),
            os.path.join(hooks, "question_stop.py"),
        )
        _write(
            os.path.join(self.user_cursor, "hooks.json"),
            json.dumps(
                {
                    "version": 1,
                    "hooks": {
                        "beforeSubmitPrompt": [
                            {"command": "python ./hooks/fire_question.py", "timeout": 10}
                        ],
                        "stop": [
                            {"command": "python ./hooks/question_stop.py", "timeout": 10}
                        ],
                    },
                }
            ),
        )
        _write(
            os.path.join(self.user_cursor, "rules", "open-question.mdc"),
            "answer each Loom question or assign a worker\n",
        )

    def test_partial_user_install_becomes_complete(self):
        self._partial_user_install()
        os.environ["CURSOR_PROJECT_DIR"] = self.home
        installed = inst.install_live()
        self.assertEqual(installed, [os.path.abspath(self.user_cursor)])
        hooks = os.path.join(self.user_cursor, "hooks")
        for name in (
            "fire_question.py",
            "question_stop.py",
            "ensure_question_tick.py",
            "question_tick_loop.py",
            "install_agent_ops_hooks.py",
        ):
            self.assertTrue(os.path.isfile(os.path.join(hooks, name)), name)
        with open(os.path.join(self.user_cursor, "hooks.json"), encoding="utf-8") as handle:
            config = json.load(handle)
        commands = []
        for entries in config["hooks"].values():
            commands.extend(item["command"] for item in entries)
        joined = "\n".join(commands)
        self.assertIn("ensure_question_tick.py", joined)
        self.assertIn("fire_question.py", joined)
        self.assertIn("question_stop.py", joined)
        self.assertIn("./hooks/", joined)
        with open(
            os.path.join(self.user_cursor, "rules", "open-question.mdc"), encoding="utf-8"
        ) as handle:
            rule = handle.read()
        self.assertIn("Do not create a new task for every question.", rule)
        self.assertIn("Group questions on the same point into one tracked task.", rule)
        self.assertIn("A follow-up on that same point updates that task.", rule)
        self.assertIn("A new task is only for a new point.", rule)
        self.assertIn("When a question is answered, keep its task open for an hour.", rule)
        self.assertIn("Then move it automatically to Done if it still has no follow-up.", rule)
        self.assertIn("If a follow-up question is asked about that same point, take that same task out of Done.", rule)
        self.assertIn("Keep grouping a question chain into one task.", rule)
        self.assertIn("If Lai asks about an old question, take that same task out of Done.", rule)
        self.assertNotIn("move its task to Done right away", rule)
        self.assertNotIn("answer each Loom question or assign a worker", rule)

    def test_missing_source_script_does_not_write_partial(self):
        self._partial_user_install()
        os.remove(os.path.join(self.trigger, ".cursor", "hooks", "ensure_question_tick.py"))
        os.environ["CURSOR_PROJECT_DIR"] = self.home
        with self.assertRaises(inst.InstallError):
            inst.install_live()
        self.assertFalse(
            os.path.isfile(os.path.join(self.user_cursor, "hooks", "ensure_question_tick.py"))
        )
        with open(
            os.path.join(self.user_cursor, "rules", "open-question.mdc"), encoding="utf-8"
        ) as handle:
            self.assertIn("answer each Loom question", handle.read())

    def test_project_layout_keeps_extra_hook(self):
        project = os.path.join(self.tmp, "proj")
        cursor = os.path.join(project, ".cursor")
        os.makedirs(os.path.join(cursor, "hooks"))
        _write(
            os.path.join(cursor, "hooks.json"),
            json.dumps(
                {
                    "version": 1,
                    "hooks": {
                        "afterFileEdit": [
                            {"command": "python3 .cursor/hooks/after_build_edit.py", "timeout": 120}
                        ]
                    },
                }
            ),
        )
        _write(os.path.join(cursor, "hooks", "after_build_edit.py"), "print('build')\n")
        os.environ["CURSOR_PROJECT_DIR"] = project
        inst.install_live()
        with open(os.path.join(cursor, "hooks.json"), encoding="utf-8") as handle:
            config = json.load(handle)
        after = [item["command"] for item in config["hooks"]["afterFileEdit"]]
        self.assertTrue(any("after_build_edit.py" in command for command in after))
        before = [item["command"] for item in config["hooks"]["beforeSubmitPrompt"]]
        self.assertTrue(any(".cursor/hooks/ensure_question_tick.py" in command for command in before))
        self.assertTrue(
            os.path.isfile(os.path.join(cursor, "hooks", "ensure_question_tick.py"))
        )


if __name__ == "__main__":
    unittest.main()
