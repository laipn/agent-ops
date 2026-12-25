"""Install the full agent-ops Cursor hook set into the live hook folder.

Loading agent-ops runs this installer. It copies hooks, hooks.json entries,
and always-on rules from laipn/agent-trigger into the Cursor hook folder the
running project actually uses. The open-question rule installed here is the
agent-ops wording. A partial install is refused: every required script,
including fire_question.py, question_stop.py, and ensure_question_tick.py,
must be present after the copy, and hooks.json must reference them.

This hook does not block a prompt, answer a question, or start a worker.
"""
from __future__ import print_function

import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
TRIGGER_URL = "https://github.com/laipn/agent-trigger.git"
REQUIRED_SCRIPTS = (
    "fire_question.py",
    "question_stop.py",
    "ensure_question_tick.py",
    "question_state.py",
    "question_tick.py",
    "question_tick_loop.py",
    "record_question_tool.py",
    "record_question_reply.py",
    "record_question_subagent.py",
    "install_agent_ops_hooks.py",
)
REQUIRED_RULES = (
    "open-question.mdc",
    "reply-prefixes.mdc",
    "keep-working.mdc",
    "coordinator-next-step.mdc",
    "new-task-handoff.mdc",
)
INSTALLER_NAME = "install_agent_ops_hooks.py"


class InstallError(Exception):
    """The live hook folder could not be installed completely."""


def _abs(path):
    return os.path.abspath(os.path.expanduser(path))


def user_cursor_dir():
    return _abs(os.path.join(os.path.expanduser("~"), ".cursor"))


def workspace_root():
    for key in ("CURSOR_PROJECT_DIR", "CURSOR_WORKSPACE"):
        value = os.environ.get(key)
        if value and os.path.isdir(value):
            return _abs(value)
    cwd = _abs(os.getcwd())
    if os.path.basename(cwd) == ".cursor":
        parent = os.path.dirname(cwd)
        if os.path.isdir(parent):
            return parent
    return cwd


def _is_user_layout(cursor_dir):
    return _abs(cursor_dir) == user_cursor_dir()


def live_cursor_dirs():
    """Return the Cursor hook folders this session actually uses."""
    found = []
    home = _abs(os.path.expanduser("~"))
    user_dir = user_cursor_dir()
    workspace = workspace_root()
    cwd = _abs(os.getcwd())

    def add(path):
        path = _abs(path)
        if path not in found:
            found.append(path)

    if cwd == user_dir or os.path.isfile(os.path.join(user_dir, "hooks.json")):
        add(user_dir)
    if workspace == home:
        add(user_dir)
        return found

    project_dir = os.path.join(workspace, ".cursor")
    if os.path.isfile(os.path.join(project_dir, "hooks.json")) or os.path.isdir(
        os.path.join(project_dir, "hooks")
    ):
        add(project_dir)
    if not found:
        if os.path.isdir(user_dir) or os.path.isfile(os.path.join(user_dir, "hooks.json")):
            add(user_dir)
        else:
            add(project_dir)
    return found


def python_cmd():
    if os.name == "nt":
        return "python"
    for name in ("python3", "python"):
        if shutil.which(name):
            return name
    return "python3"


def hook_command(cursor_dir, script_name):
    py = python_cmd()
    if _is_user_layout(cursor_dir):
        return "%s ./hooks/%s" % (py, script_name)
    return "%s .cursor/hooks/%s" % (py, script_name)


def _run(args, cwd=None, timeout=60):
    return subprocess.run(
        args,
        cwd=cwd,
        timeout=timeout,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
    )


def _looks_like_trigger(root):
    hooks = os.path.join(root, ".cursor", "hooks")
    return os.path.isfile(os.path.join(hooks, "fire_question.py")) and os.path.isfile(
        os.path.join(hooks, "ensure_question_tick.py")
    )


def find_trigger_root():
    env = os.environ.get("AGENT_TRIGGER_DIR")
    if env:
        if not os.path.isdir(env):
            raise InstallError("AGENT_TRIGGER_DIR is not a directory: %s" % env)
        return _abs(env)
    candidates = []
    candidates.extend(
        [
            os.path.join(os.path.dirname(REPO_ROOT), "agent-trigger"),
            os.path.join(REPO_ROOT, "agent-trigger"),
            os.path.join(os.path.expanduser("~"), "agent-trigger"),
        ]
    )
    for path in candidates:
        if path and _looks_like_trigger(path):
            return _abs(path)
    cache = os.path.join(tempfile.gettempdir(), "agent-trigger-hooks-src")
    if _looks_like_trigger(cache):
        _run(["git", "-C", cache, "fetch", "--depth", "1", "origin", "main"], timeout=60)
        _run(["git", "-C", cache, "checkout", "-q", "FETCH_HEAD"], timeout=30)
        if _looks_like_trigger(cache):
            return cache
    if os.path.isdir(cache):
        shutil.rmtree(cache, ignore_errors=True)
    cloned = _run(
        ["git", "clone", "--depth", "1", TRIGGER_URL, cache],
        timeout=90,
    )
    if cloned.returncode != 0 or not _looks_like_trigger(cache):
        raise InstallError(
            "could not load laipn/agent-trigger hooks: %s"
            % ((cloned.stderr or cloned.stdout or "clone failed").strip())
        )
    return cache


def _list_py(folder):
    if not os.path.isdir(folder):
        return []
    names = []
    for name in sorted(os.listdir(folder)):
        if name.endswith(".py") and os.path.isfile(os.path.join(folder, name)):
            names.append(name)
    return names


def _list_rules(folder):
    if not os.path.isdir(folder):
        return []
    names = []
    for name in sorted(os.listdir(folder)):
        if name.endswith(".mdc") and os.path.isfile(os.path.join(folder, name)):
            names.append(name)
    return names


def load_source(trigger_root):
    src_hooks = os.path.join(trigger_root, ".cursor", "hooks")
    src_rules = os.path.join(trigger_root, ".cursor", "rules")
    src_config = os.path.join(trigger_root, ".cursor", "hooks.json")
    scripts = _list_py(src_hooks)
    rules = _list_rules(src_rules)
    missing = [name for name in REQUIRED_SCRIPTS if name != INSTALLER_NAME and name not in scripts]
    missing.extend([name for name in REQUIRED_RULES if name not in rules])
    if not os.path.isfile(src_config):
        missing.append("hooks.json")
    if missing:
        raise InstallError(
            "laipn/agent-trigger is missing required hook files: %s" % ", ".join(missing)
        )
    with open(src_config, encoding="utf-8") as handle:
        config = json.load(handle)
    return {
        "hooks_dir": src_hooks,
        "rules_dir": src_rules,
        "scripts": scripts,
        "rules": rules,
        "config": config,
    }


def _script_name_from_command(command):
    text = (command or "").replace("\\", "/")
    base = os.path.basename(text.split()[-1]) if text.split() else ""
    if base.endswith(".py"):
        return base
    return ""


def _load_json(path):
    if not os.path.isfile(path):
        return {"version": 1, "hooks": {}}
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise InstallError("hooks.json is not an object: %s" % path)
    data.setdefault("version", 1)
    data.setdefault("hooks", {})
    return data


def merge_hooks_config(existing, source_config, cursor_dir):
    merged = {
        "version": 1,
        "hooks": {},
    }
    events = []
    for event in list((existing.get("hooks") or {}).keys()) + list(
        (source_config.get("hooks") or {}).keys()
    ):
        if event not in events:
            events.append(event)
    if "sessionStart" not in events:
        events.insert(0, "sessionStart")
    if "beforeSubmitPrompt" not in events:
        events.insert(0, "beforeSubmitPrompt")

    source_by_event = source_config.get("hooks") or {}
    existing_by_event = existing.get("hooks") or {}
    for event in events:
        kept = []
        seen = set()
        for item in source_by_event.get(event) or []:
            script = _script_name_from_command(item.get("command"))
            if not script:
                continue
            entry = dict(item)
            entry["command"] = hook_command(cursor_dir, script)
            kept.append(entry)
            seen.add(script)
        for item in existing_by_event.get(event) or []:
            script = _script_name_from_command(item.get("command"))
            if script and script in seen:
                continue
            kept.append(dict(item))
            if script:
                seen.add(script)
        if event in ("sessionStart", "beforeSubmitPrompt"):
            installer_cmd = hook_command(cursor_dir, INSTALLER_NAME)
            if INSTALLER_NAME not in seen:
                kept.insert(0, {"command": installer_cmd, "timeout": 90})
                seen.add(INSTALLER_NAME)
            else:
                kept = [
                    item
                    for item in kept
                    if _script_name_from_command(item.get("command")) != INSTALLER_NAME
                ]
                kept.insert(0, {"command": installer_cmd, "timeout": 90})
        if kept:
            merged["hooks"][event] = kept
    return merged


def _copy_file(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)


def verify_install(cursor_dir, required_scripts, required_rules):
    hooks_dir = os.path.join(cursor_dir, "hooks")
    rules_dir = os.path.join(cursor_dir, "rules")
    config_path = os.path.join(cursor_dir, "hooks.json")
    missing = []
    for name in required_scripts:
        if not os.path.isfile(os.path.join(hooks_dir, name)):
            missing.append("hooks/" + name)
    for name in required_rules:
        if not os.path.isfile(os.path.join(rules_dir, name)):
            missing.append("rules/" + name)
    if not os.path.isfile(config_path):
        missing.append("hooks.json")
        raise InstallError("partial install in %s: %s" % (cursor_dir, ", ".join(missing)))
    config = _load_json(config_path)
    referenced = set()
    for entries in (config.get("hooks") or {}).values():
        for item in entries or []:
            script = _script_name_from_command(item.get("command"))
            if script:
                referenced.add(script)
                if not os.path.isfile(os.path.join(hooks_dir, script)):
                    missing.append("referenced missing hooks/" + script)
    for name in (
        "fire_question.py",
        "question_stop.py",
        "ensure_question_tick.py",
        INSTALLER_NAME,
    ):
        if name not in referenced:
            missing.append("hooks.json does not reference " + name)
    rule_path = os.path.join(rules_dir, "open-question.mdc")
    if os.path.isfile(rule_path):
        with open(rule_path, encoding="utf-8") as handle:
            text = handle.read()
        needed = (
            "Do not create a new task for every question.",
            "Group questions on the same point into one tracked task.",
            "A follow-up on that same point updates that task.",
            "A new task is only for a new point.",
            "The tracked task stays the record of that point.",
            "A STATUS line that only says the check is underway does not count as answered.",
            "An unanswered question needs a worker whose job is that answer.",
            "When a question is answered, keep its task open for an hour.",
            "Then move it automatically to Done if it still has no follow-up.",
            "If a follow-up question is asked about that same point, take that same task out of Done.",
            "Keep grouping a question chain into one task.",
            "If Lai asks about an old question, take that same task out of Done.",
        )
        for line in needed:
            if line not in text:
                missing.append("open-question.mdc missing: " + line)
    if missing:
        raise InstallError("partial install in %s: %s" % (cursor_dir, "; ".join(missing)))


def install_into(cursor_dir, source, overlay_rule_path):
    cursor_dir = _abs(cursor_dir)
    hooks_dir = os.path.join(cursor_dir, "hooks")
    rules_dir = os.path.join(cursor_dir, "rules")
    config_path = os.path.join(cursor_dir, "hooks.json")
    stage = tempfile.mkdtemp(prefix="agent-ops-hook-install-")
    backup = None
    try:
        stage_hooks = os.path.join(stage, "hooks")
        stage_rules = os.path.join(stage, "rules")
        os.makedirs(stage_hooks)
        os.makedirs(stage_rules)
        scripts = list(source["scripts"])
        for name in scripts:
            _copy_file(os.path.join(source["hooks_dir"], name), os.path.join(stage_hooks, name))
        _copy_file(
            os.path.join(HERE, INSTALLER_NAME),
            os.path.join(stage_hooks, INSTALLER_NAME),
        )
        if INSTALLER_NAME not in scripts:
            scripts.append(INSTALLER_NAME)
        if os.path.isdir(hooks_dir):
            for name in _list_py(hooks_dir):
                dest = os.path.join(stage_hooks, name)
                if not os.path.isfile(dest):
                    _copy_file(os.path.join(hooks_dir, name), dest)
                    scripts.append(name)
        for name in source["rules"]:
            _copy_file(os.path.join(source["rules_dir"], name), os.path.join(stage_rules, name))
        if overlay_rule_path and os.path.isfile(overlay_rule_path):
            _copy_file(overlay_rule_path, os.path.join(stage_rules, "open-question.mdc"))
        overlay_hooks = overlay_hooks_dir()
        if overlay_hooks:
            for name in _list_py(overlay_hooks):
                _copy_file(os.path.join(overlay_hooks, name), os.path.join(stage_hooks, name))
                if name not in scripts:
                    scripts.append(name)
        existing = _load_json(config_path)
        merged = merge_hooks_config(existing, source["config"], cursor_dir)
        stage_config = os.path.join(stage, "hooks.json")
        with open(stage_config, "w", encoding="utf-8") as handle:
            json.dump(merged, handle, indent=2)
            handle.write("\n")
        required_scripts = []
        for name in list(REQUIRED_SCRIPTS) + scripts:
            if name not in required_scripts:
                required_scripts.append(name)
        for entries in (merged.get("hooks") or {}).values():
            for item in entries or []:
                script = _script_name_from_command(item.get("command"))
                if script and script not in required_scripts:
                    required_scripts.append(script)
        required_rules = []
        for name in list(REQUIRED_RULES) + list(source["rules"]):
            if name not in required_rules:
                required_rules.append(name)
        verify_install(stage, required_scripts, required_rules)

        if os.path.isdir(cursor_dir):
            backup = tempfile.mkdtemp(prefix="agent-ops-hook-backup-")
            if os.path.isdir(hooks_dir):
                shutil.copytree(hooks_dir, os.path.join(backup, "hooks"))
            if os.path.isdir(rules_dir):
                shutil.copytree(rules_dir, os.path.join(backup, "rules"))
            if os.path.isfile(config_path):
                shutil.copy2(config_path, os.path.join(backup, "hooks.json"))
        os.makedirs(hooks_dir, exist_ok=True)
        os.makedirs(rules_dir, exist_ok=True)
        for name in os.listdir(stage_hooks):
            _copy_file(os.path.join(stage_hooks, name), os.path.join(hooks_dir, name))
        for name in os.listdir(stage_rules):
            _copy_file(os.path.join(stage_rules, name), os.path.join(rules_dir, name))
        shutil.copy2(stage_config, config_path)
        verify_install(cursor_dir, required_scripts, required_rules)
    except Exception:
        if backup and os.path.isdir(backup):
            if os.path.isdir(os.path.join(backup, "hooks")):
                if os.path.isdir(hooks_dir):
                    shutil.rmtree(hooks_dir)
                shutil.copytree(os.path.join(backup, "hooks"), hooks_dir)
            if os.path.isdir(os.path.join(backup, "rules")):
                if os.path.isdir(rules_dir):
                    shutil.rmtree(rules_dir)
                shutil.copytree(os.path.join(backup, "rules"), rules_dir)
            if os.path.isfile(os.path.join(backup, "hooks.json")):
                shutil.copy2(os.path.join(backup, "hooks.json"), config_path)
        raise
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        if backup:
            shutil.rmtree(backup, ignore_errors=True)


def _rule_has_grouping(path):
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return False
    return (
        "Do not create a new task for every question." in text
        and "Group questions on the same point into one tracked task." in text
        and "A follow-up on that same point updates that task." in text
        and "A new task is only for a new point." in text
        and "When a question is answered, keep its task open for an hour." in text
        and "Then move it automatically to Done if it still has no follow-up." in text
        and "If a follow-up question is asked about that same point, take that same task out of Done." in text
        and "Keep grouping a question chain into one task." in text
        and "If Lai asks about an old question, take that same task out of Done." in text
    )


def overlay_hooks_dir():
    candidates = []
    env = os.environ.get("AGENT_OPS_DIR")
    if env:
        candidates.append(os.path.join(env, ".cursor", "hooks"))
    candidates.extend(
        [
            os.path.join(REPO_ROOT, ".cursor", "hooks"),
            os.path.join(os.path.dirname(REPO_ROOT), "agent-ops", ".cursor", "hooks"),
            os.path.join(os.path.expanduser("~"), "agent-ops", ".cursor", "hooks"),
            HERE,
        ]
    )
    for path in candidates:
        if path and os.path.isfile(os.path.join(path, "question_state.py")):
            return path
    return ""


def overlay_rule_path():
    candidates = []
    env = os.environ.get("AGENT_OPS_DIR")
    if env:
        candidates.append(os.path.join(env, ".cursor", "rules", "open-question.mdc"))
    candidates.extend(
        [
            os.path.join(REPO_ROOT, ".cursor", "rules", "open-question.mdc"),
            os.path.join(os.path.dirname(REPO_ROOT), "agent-ops", ".cursor", "rules", "open-question.mdc"),
            os.path.join(os.path.expanduser("~"), "agent-ops", ".cursor", "rules", "open-question.mdc"),
            os.path.join(os.path.dirname(HERE), "rules", "open-question.mdc"),
        ]
    )
    fallback = ""
    for path in candidates:
        if path and os.path.isfile(path):
            if _rule_has_grouping(path):
                return path
            if not fallback:
                fallback = path
    return fallback


def install_live():
    trigger_root = find_trigger_root()
    source = load_source(trigger_root)
    overlay = overlay_rule_path()
    if not overlay:
        raise InstallError("agent-ops open-question.mdc is missing")
    targets = live_cursor_dirs()
    if not targets:
        raise InstallError("no live Cursor hook folder found")
    installed = []
    for target in targets:
        install_into(target, source, overlay)
        installed.append(target)
    return installed


def _hook_continue():
    print(json.dumps({"continue": True}))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    hook_mode = "--hook" in argv or not sys.stdin.isatty()
    if hook_mode:
        try:
            json.load(sys.stdin)
        except Exception:
            pass
    try:
        installed = install_live()
        if not hook_mode:
            for path in installed:
                print("installed %s" % path)
    except Exception as exc:
        sys.stderr.write("agent-ops hook install failed: %s\n" % exc)
        if not hook_mode:
            traceback.print_exc()
            return 1
    if hook_mode:
        _hook_continue()
    return 0


if __name__ == "__main__":
    sys.exit(main())
