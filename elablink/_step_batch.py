"""Validated, resumable step operations for one eLabFTW record."""

from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile

from .exceptions import safe_error_message


_FIELDS = {
    "create": {"op", "ref", "text", "checked"},
    "update": {"op", "step_id", "text", "checked"},
    "delete": {"op", "step_id"},
    "reorder": {"op", "step_ids"},
}


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@contextmanager
def _journal(record, request_id):
    """Serialize local writers per record, including processes started by other MCP clients."""
    directory = Path.home() / ".elablink" / "step-requests"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    identity = [record.api.configuration.host.rstrip("/"), record.entity_type, record.ID]
    lock = directory / (_digest(identity) + ".lock")
    with lock.open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError("Another step batch may be active. Retry with the same request_id.") from error
        yield directory / (_digest([identity, request_id]) + ".json")


def _save(path, state):
    # Only IDs, operation progress and a digest are kept, never the API key or step text.
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(json.dumps(state).encode())
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def _resolve_order(values, refs):
    if not isinstance(values, list):
        raise ValueError("Supply the complete ordered list of step IDs.")
    ids = []
    for value in values:
        if isinstance(value, str) and value in refs:
            ids.append(refs[value])
        elif type(value) is int and value > 0:
            ids.append(value)
        else:
            raise ValueError("Use positive step IDs or a ref from an earlier create.")
    return ids


def _validate(record, operations, state):
    """Simulate all remaining operations before issuing any writes."""
    rows = list(record._step_rows())
    legacy = any("group_id" not in row for row in rows)
    original_ids = {row["id"] for row in rows}
    refs = {}
    seen_refs = set()
    placeholder = max(original_ids, default=0)
    for index, operation in enumerate(operations):
        if not isinstance(operation, dict):
            raise ValueError(f"Operation {index + 1} must be a mapping.")
        op = operation.get("op")
        if not isinstance(op, str) or op not in _FIELDS or operation.keys() - _FIELDS[op]:
            raise ValueError(f"Invalid operation or unexpected fields at operation {index + 1}.")
        if "checked" in operation and type(operation["checked"]) is not bool:
            raise ValueError(f"Operation {index + 1} requires a boolean checked value.")
        if op == "create" or "text" in operation:
            record._validate_step_text(operation.get("text"), editing=op == "update")
        ref = operation.get("ref")
        if "ref" in operation:
            if not isinstance(ref, str) or not ref.strip() or ref in seen_refs:
                raise ValueError("Each create ref must be a unique, nonempty string.")
            seen_refs.add(ref)
        if index < len(state["results"]):
            if ref:
                refs[ref] = state["results"][index]["id"]
            continue
        if op == "create":
            if index == len(state["results"]) and "created_id" in state:
                step_id = state["created_id"]
                if step_id not in original_ids:
                    raise ValueError(f"Created step {step_id} is missing. Inspect the record before continuing.")
            else:
                placeholder += 1
                step_id = placeholder
                # eLabFTW appends to Default before any named groups.
                pos = next((i for i, row in enumerate(rows) if row.get("group_id") is not None), len(rows))
                rows.insert(pos, {"id": step_id, "body": operation["text"], "group_id": None, "is_immutable": 0})
            if ref:
                refs[ref] = step_id
            continue
        by_id = {row["id"]: row for row in rows}
        if op == "reorder":
            ids = _resolve_order(operation.get("step_ids"), refs)
            if any(type(value) is int and value not in original_ids for value in operation["step_ids"]):
                raise ValueError("Unknown step ID. Use a create ref to order a new step.")
            if legacy and ids != list(by_id):
                raise NotImplementedError("Native step reordering requires eLabFTW 6.1 or later.")
            if not original_ids and ids != list(by_id):
                record._require_step_ordering()
            record._validate_step_order(rows, ids)
            rows = [by_id[value] for value in ids]
            continue
        step_id = operation.get("step_id")
        if type(step_id) is not int or step_id <= 0:
            raise ValueError(f"Operation {index + 1} requires a positive step_id.")
        if step_id not in original_ids or step_id not in by_id:
            if op == "delete" and state.get("deleting") == step_id and index == len(state["results"]):
                continue
            raise ValueError(f"Step {step_id} is absent from this record at operation {index + 1}.")
        row = by_id[step_id]
        if op == "update" and "text" not in operation and "checked" not in operation:
            raise ValueError("An update needs text or checked.")
        if index == len(state["results"]) and state.get("text_confirmed"):
            expected = record._validate_step_text(operation["text"], editing=True)
            if row["body"] != expected:
                raise ValueError(f"Step {step_id} changed since the edit. Review the current step before continuing.")
        if row.get("is_immutable") in (1, "1") and (op == "delete" or "text" in operation):
            raise ValueError(f"Step {step_id} is immutable.")
        if op == "delete":
            rows.remove(row)
    return original_ids


def _create(record, operation, state, path, known_ids):
    if "created_id" not in state:
        # A crash or lost response after POST must never trigger a blind second POST.
        state["posting"] = True
        _save(path, state)
        try:
            step_id = record._post_step(record._validate_step_text(operation["text"]))
            if step_id in known_ids:
                raise RuntimeError("The server returned a previously existing step ID.")
        except Exception as error:
            if getattr(error, "status", None) in (400, 401, 403, 404, 405, 422, 429):
                del state["posting"]
                _save(path, state)
            raise
        del state["posting"]
        state["created_id"] = step_id
        _save(path, state)
    step_id = state["created_id"]
    row = next((row for row in record._step_rows() if row["id"] == step_id), None)
    if row is None or row["body"] != record._validate_step_text(operation["text"]):
        raise RuntimeError(f"Created step {step_id} could not be verified. Inspect it before retrying.")
    checked = record._step_status(row)
    if "checked" in operation and operation["checked"] != checked:
        checked = record.update_step(step_id, checked=operation["checked"]).status
    known_ids.add(step_id)
    return {"id": step_id, "checked": checked}


def _apply(record, operation, state, path, refs, known_ids):
    op = operation["op"]
    if op == "create":
        return _create(record, operation, state, path, known_ids)
    if op == "reorder":
        ordered = record.reorder_steps(_resolve_order(operation["step_ids"], refs))
        return {"step_ids": [step.ID for step in ordered]}
    step_id = operation["step_id"]
    if op == "delete":
        state["deleting"] = step_id
        _save(path, state)
        deleted = record.delete_step(step_id)
        return {"id": step_id, "deleted": deleted is not None}
    if "text" in operation and not state.get("text_confirmed"):
        step = record.update_step(step_id, text=operation["text"])
        if "checked" not in operation:
            return {"id": step.ID, "checked": step.status}
        # A combined update takes two eLabFTW writes. Resume at the checkbox
        # without overwriting an intervening change to the text.
        state["text_confirmed"] = True
        _save(path, state)
    step = record.update_step(step_id, checked=operation["checked"])
    if "text" in operation and step.text != record._validate_step_text(operation["text"], editing=True):
        raise RuntimeError(f"Step {step_id} changed during the checkbox update. Review the current step.")
    return {"id": step.ID, "checked": step.status}


def bulk_update_steps(record, operations, request_id):
    if not isinstance(request_id, str) or not request_id.strip():
        raise ValueError("Supply a unique nonempty request_id and reuse it for retries.")
    if not isinstance(operations, list) or not operations:
        raise ValueError("Supply a nonempty list of step operations.")
    digest = _digest([record.api.configuration.api_key["Authorization"], operations])
    with _journal(record, request_id) as path:
        state = {"digest": digest, "results": []}
        if path.exists():
            state = json.loads(path.read_bytes())
            if state["digest"] != digest:
                raise ValueError("This request_id is already bound to different operations or credentials.")
        done = state["results"]
        start = len(done)
        if start == len(operations):
            return {"request_id": request_id, "status": "completed", "results": done, "replayed": True}
        try:
            if state.get("posting"):
                raise RuntimeError("The previous creation has no confirmed ID.")
            known_ids = _validate(record, operations, state)
        except Exception as error:
            if not path.exists():
                raise
            return _failure(request_id, state, operations, error)
        if not path.exists():
            _save(path, state)
        refs = {op["ref"]: result["id"] for op, result in zip(operations, done) if "ref" in op}
        for operation in operations[start:]:
            try:
                result = _apply(record, operation, state, path, refs, known_ids)
                if "ref" in operation:
                    refs[operation["ref"]] = result["id"]
                applied = {"op": operation["op"], "status": "applied", **result}
                next_state = {"digest": digest, "results": [*done, applied]}
                try:
                    _save(path, next_state)
                except OSError:
                    state["unsaved"] = applied
                    raise
                state = next_state
                done = state["results"]
            except Exception as error:
                return _failure(request_id, state, operations, error)
        return {"request_id": request_id, "status": "completed", "results": done, "replayed": False}


def _failure(request_id, state, operations, error):
    results = list(state["results"])
    index = len(results)
    failed = {"op": operations[index]["op"], "status": "failed", "error": safe_error_message(error)}
    if "step_id" in operations[index]:
        failed["id"] = operations[index]["step_id"]
    if "created_id" in state:
        failed.update(id=state["created_id"], status="partial")
    if state.get("text_confirmed"):
        failed.update(status="partial", text_confirmed=True, checked_confirmed=False)
    if state.get("posting"):
        failed["status"] = "uncertain"
        failed["error"] += " Creation may have succeeded. Check the step list. This request will not post it again."
    if "unsaved" in state:
        failed.update(state["unsaved"], status="partial", error="Applied but receipt could not be saved. Check the step list.")
    status = "partial" if results or failed["status"] != "failed" else "failed"
    results.append(failed)
    results.extend({"op": op["op"], "status": "skipped"} for op in operations[index + 1:])
    return {"request_id": request_id, "status": status, "results": results}
