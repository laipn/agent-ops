"""Shared state for the new-task handoff recorders and stop check.

The recorders write one JSON file per conversation. The stop check reads it.
Nothing here starts a session.
"""
import hashlib
import json
import os
import re
import tempfile

MISS_PREFIX = "New-task handoff miss:"
MISS_MESSAGE = (
    "New-task handoff miss: the user gave a new task while work was already running, "
    "and the reply has no new worker link. Start a new session to finish the current "
    "work, take the new task in this session, and put the new worker chat URL in the "
    "reply. This check does not start the session."
)

WORKER_LINK = re.compile(
    r"https?://(?:www\.)?cursor\.com/agents/[A-Za-z0-9._~-]+",
    re.IGNORECASE,
)
WORK_RUNNING = re.compile(r"(?m)^\s*PLAN:")
ACKS = {
    "yes", "y", "ok", "okay", "sure", "thanks", "thank you", "continue",
    "go ahead", "do it", "lgtm", "sounds good", "please continue", "no",
}
STATUS = {
    "status", "update", "progress", "ping", "status please", "update please",
    "how's it going", "how is it going", "what's the status", "whats the status",
    "any update", "any progress",
}


def state_path(conversation_id):
    key = hashlib.sha256((conversation_id or "none").encode()).hexdigest()[:16]
    folder = os.path.join(tempfile.gettempdir(), "cursor-new-task-handoff")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, key + ".json")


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
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def worker_links(text):
    found = []
    for match in WORKER_LINK.finditer(text or ""):
        url = match.group(0).rstrip(").,;]")
        if url not in found:
            found.append(url)
    return found


def work_running(reply):
    return bool(WORK_RUNNING.search(reply or ""))


def is_followup_prompt(prompt):
    return (prompt or "").lstrip().startswith(MISS_PREFIX)


def is_new_task(prompt):
    text = (prompt or "").strip()
    if not text or is_followup_prompt(text):
        return False
    low = re.sub(r"\s+", " ", text.lower()).rstrip("?.!").strip()
    if low in ACKS or low in STATUS:
        return False
    if re.fullmatch(r"(status|update|progress|ping)(\s+please)?", low):
        return False
    if re.match(r"^(how('?s| is)|what('?s| is) the) (status|progress)\b", low):
        return False
    return True


def new_worker_links(reply, previous_links):
    previous = set(previous_links or [])
    return [url for url in worker_links(reply) if url not in previous]
