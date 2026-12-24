"""Shared state for the coordinator next-step recorders and stop check.

The recorders write one JSON file per conversation. The stop check reads it.
Nothing here sends a worker the next step.
"""
import hashlib
import json
import os
import re
import tempfile
import time

MISS_PREFIX = "Coordinator next-step miss:"
MISS_MESSAGE = (
    "Coordinator next-step miss: a worker reported unfinished work, and this "
    "turn ended without sending that worker the next step. Send each unfinished "
    "linked worker its next step before you stop. A worker notice is not enough."
)

AGENT_ID = re.compile(
    r"bc-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)
REPORT_HINT = re.compile(
    r"\b(worker|reports?|reported|idle|unfinished|subagent|still working|"
    r"in progress|next step)\b",
    re.IGNORECASE,
)
FINISHED = re.compile(
    r"\b(task is finished|task finished|work is finished|work finished|"
    r"finished its task|completed its task|task is done|work is done)\b|"
    r"\bDONE:(?:\s|$)",
    re.IGNORECASE,
)
UNFINISHED = re.compile(
    r"\b(unfinished|still working|in progress|not finished|idle|"
    r"remaining work)\b",
    re.IGNORECASE,
)
NEGATED_UNFINISHED = re.compile(
    r"\b(not unfinished|no remaining work|nothing unfinished|"
    r"no unfinished)\b",
    re.IGNORECASE,
)
SEND_TOOLS = {
    "sendtoagent",
    "send_to_agent",
    "sendtoagenttool",
}
LAUNCH_TOOLS = {
    "task",
    "creategoal",
}
LOCK_STALE_S = 5.0


class StateError(Exception):
    """Existing conversation state could not be read."""


def state_folder():
    folder = os.path.join(tempfile.gettempdir(), "cursor-coordinator-next-step")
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


def _pid_alive(pid):
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _lock_stale(lock):
    try:
        age = time.time() - os.path.getmtime(lock)
    except OSError:
        return True
    pid = 0
    try:
        with open(lock, encoding="utf-8") as f:
            text = f.read().strip()
        if text.isdigit():
            pid = int(text)
    except OSError:
        return True
    if pid and not _pid_alive(pid):
        return True
    return age >= LOCK_STALE_S and not pid


def _lock(path):
    lock = path + ".lock"
    for _ in range(50):
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, str(os.getpid()).encode())
            except OSError:
                pass
            return fd, lock
        except FileExistsError:
            if _lock_stale(lock):
                try:
                    os.remove(lock)
                except OSError:
                    pass
                continue
            time.sleep(0.02)
    raise OSError("coordinator next-step state lock timed out")


def _unlock(fd, lock):
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        os.remove(lock)
    except OSError:
        pass


def _read_state_file(path):
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as exc:
        raise StateError("coordinator next-step state is unreadable") from exc
    if not isinstance(data, dict):
        raise StateError("coordinator next-step state is unreadable")
    return data


def _clear_fail_marker():
    if os.path.exists(fail_path()):
        try:
            os.remove(fail_path())
        except OSError:
            pass


def _write_fail_marker():
    try:
        with open(fail_path(), "w", encoding="utf-8") as f:
            f.write("save failed\n")
        os.chmod(fail_path(), 0o600)
    except OSError:
        pass


def load_state(conversation_id):
    return _read_state_file(state_path(conversation_id))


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
        _clear_fail_marker()
    except Exception:
        _write_fail_marker()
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
        state = _read_state_file(path)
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
        _clear_fail_marker()
        return state
    except Exception:
        _write_fail_marker()
        raise
    finally:
        _unlock(fd, lock)


def delete_state(conversation_id):
    path = state_path(conversation_id)
    try:
        os.remove(path)
    except OSError:
        pass


def worker_ids(text):
    found = []
    seen = set()
    for match in AGENT_ID.finditer(text or ""):
        worker = match.group(0).lower()
        if worker not in seen:
            seen.add(worker)
            found.append(worker)
    return found


def is_followup_prompt(prompt):
    return (prompt or "").lstrip().startswith(MISS_PREFIX)


def is_worker_report(prompt):
    text = prompt or ""
    if is_followup_prompt(text):
        return False
    if not worker_ids(text):
        return False
    return bool(REPORT_HINT.search(text) or UNFINISHED.search(text) or FINISHED.search(text))


def report_is_finished(text):
    body = NEGATED_UNFINISHED.sub(" ", text or "")
    if UNFINISHED.search(body):
        return False
    return bool(FINISHED.search(body))


def report_slices(prompt):
    text = prompt or ""
    matches = list(AGENT_ID.finditer(text))
    if not matches:
        return []
    slices = []
    for index, match in enumerate(matches):
        start = 0 if index == 0 else matches[index - 1].end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        slices.append((match.group(0).lower(), text[start:end]))
    return slices


def classify_reports(prompt):
    finished = []
    unfinished = []
    slices = report_slices(prompt)
    if len(slices) <= 1:
        worker = slices[0][0] if slices else None
        if worker:
            if report_is_finished(prompt):
                finished.append(worker)
            else:
                unfinished.append(worker)
        return finished, unfinished
    for worker, chunk in slices:
        if report_is_finished(chunk):
            finished.append(worker)
        else:
            unfinished.append(worker)
    return finished, unfinished


def apply_report(state, text):
    if not is_worker_report(text):
        return
    linked = list(state.get("linked") or [])
    unfinished = [w.lower() for w in (state.get("unfinished") or [])]
    sent = [w.lower() for w in (state.get("sent") or [])]
    finished_ids, unfinished_ids = classify_reports(text)
    for worker in finished_ids + unfinished_ids:
        if worker not in linked:
            linked.append(worker)
    for worker in finished_ids:
        unfinished = [w for w in unfinished if w != worker]
        sent = [w for w in sent if w != worker]
    for worker in unfinished_ids:
        if worker not in unfinished:
            unfinished.append(worker)
        sent = [w for w in sent if w != worker]
    state["linked"] = linked
    state["unfinished"] = unfinished
    state["sent"] = sent
    state["report_due"] = bool(unfinished)


def tool_name(event):
    name = event.get("tool_name") or event.get("toolName") or ""
    return re.sub(r"[^a-z0-9_]", "", str(name).lower())


def tool_input(event):
    data = event.get("tool_input") or event.get("arguments") or event.get("input") or {}
    return data if isinstance(data, dict) else {}


def unwrap_tool(event):
    name = tool_name(event)
    payload = tool_input(event)
    if name in {"calldynamictool", "call_dynamic_tool"}:
        inner = payload.get("toolName") or payload.get("tool_name") or ""
        nested = payload.get("arguments") or payload.get("tool_input") or {}
        if not isinstance(nested, dict):
            nested = {}
        return re.sub(r"[^a-z0-9_]", "", str(inner).lower()), nested
    return name, payload


def sent_worker_ids(event):
    name, payload = unwrap_tool(event)
    ids = []
    if name in SEND_TOOLS or name.endswith("sendtoagent"):
        target = payload.get("agent_id") or payload.get("agentId") or payload.get("id")
        if target:
            ids.extend(worker_ids(str(target)))
    if name in LAUNCH_TOOLS:
        resume = payload.get("resume") or payload.get("agent_id") or payload.get("agentId")
        if resume:
            ids.extend(worker_ids(str(resume)))
    cleaned = []
    seen = set()
    for worker in ids:
        worker = str(worker).lower()
        if AGENT_ID.fullmatch(worker) and worker not in seen:
            seen.add(worker)
            cleaned.append(worker)
    return cleaned


def launched_worker_ids(event):
    name, payload = unwrap_tool(event)
    if name not in LAUNCH_TOOLS:
        return []
    if payload.get("resume"):
        return []
    output = event.get("tool_output") or event.get("result") or ""
    return worker_ids(str(output))


def tool_report_text(event):
    output = event.get("tool_output") or event.get("result") or event.get("tool_result") or ""
    if isinstance(output, dict):
        return json.dumps(output)
    return str(output or "")


def missing_next_steps(state):
    unfinished = [w.lower() for w in (state.get("unfinished") or [])]
    sent = {w.lower() for w in (state.get("sent") or [])}
    return [w for w in unfinished if w not in sent]


def save_failed():
    return os.path.exists(fail_path())
