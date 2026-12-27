"""Shared state for the reply-prefix recorders and stop check.

The recorders write one JSON file per conversation. The stop check reads it.
Nothing here rewrites a reply.
"""
import hashlib
import json
import os
import re
import tempfile
import time

MISS_PREFIX = "Reply prefix miss:"
MISS_MESSAGE = (
    "Reply prefix miss: the user-visible reply has no prefix line. "
    "Rewrite the reply so it starts with a prefix in the form "
    "`STATUS: [Task](https://cursor.com/agents/<id>):`, using STATUS, PLAN, CHECK, "
    "EDIT, NEED YOU, CLARIFICATION, WARNING, ANSWER, FOLLOW UP, DONE, or SUMMARY. "
    "Put each prefix on its own line."
)

AGENT_ID = r"bc-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
PREFIX_LINE = re.compile(
    r"^(STATUS|PLAN|CHECK|EDIT|NEED YOU|CLARIFICATION|WARNING|ANSWER|FOLLOW UP|DONE|SUMMARY):"
    r"\s*\[[^\]]+\]\(https://cursor\.com/agents/" + AGENT_ID + r"\):\s*$"
)


def state_folder():
    folder = os.path.join(tempfile.gettempdir(), "cursor-reply-prefix")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    try:
        os.chmod(folder, 0o700)
    except OSError:
        pass
    return folder


def state_path(conversation_id):
    key = hashlib.sha256((conversation_id or "none").encode()).hexdigest()[:16]
    return os.path.join(state_folder(), key + ".json")


def fail_path():
    return os.path.join(state_folder(), "save-failed")


def _lock(path):
    lock = path + ".lock"
    for _ in range(50):
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            return fd, lock
        except FileExistsError:
            time.sleep(0.02)
    raise OSError("reply prefix state lock timed out")


def _unlock(fd, lock):
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        os.remove(lock)
    except OSError:
        pass


def load_state(conversation_id):
    path = state_path(conversation_id)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_state(conversation_id, data):
    path = state_path(conversation_id)
    fd, lock = _lock(path)
    tmp = path + "." + str(os.getpid()) + ".tmp"
    try:
        flags = os.O_CREAT | os.O_WRONLY | os.O_TRUNC
        handle = os.open(tmp, flags, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        if os.path.exists(fail_path()):
            os.remove(fail_path())
    except Exception:
        try:
            with open(fail_path(), "w", encoding="utf-8") as f:
                f.write("save failed\n")
            os.chmod(fail_path(), 0o600)
        except OSError:
            pass
        raise
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        _unlock(fd, lock)


def update_state(conversation_id, mutator):
    path = state_path(conversation_id)
    fd, lock = _lock(path)
    try:
        state = {}
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    state = data
            except Exception:
                state = {}
        mutator(state)
        tmp = path + "." + str(os.getpid()) + ".tmp"
        handle = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            json.dump(state, f)
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return state
    except Exception:
        try:
            with open(fail_path(), "w", encoding="utf-8") as f:
                f.write("save failed\n")
        except OSError:
            pass
        raise
    finally:
        _unlock(fd, lock)


def delete_state(conversation_id):
    path = state_path(conversation_id)
    try:
        os.remove(path)
    except OSError:
        pass


def first_line(reply):
    text = (reply or "").lstrip()
    if not text:
        return ""
    return text.splitlines()[0].strip()


def has_prefix(reply):
    first = first_line(reply)
    return bool(first and PREFIX_LINE.match(first))


def is_followup_prompt(prompt):
    return (prompt or "").lstrip().startswith(MISS_PREFIX)


def save_failed():
    return os.path.exists(fail_path())
