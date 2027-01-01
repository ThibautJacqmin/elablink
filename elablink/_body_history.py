"""Read eLabFTW body revisions and remember exact versions observed between calls.

The authenticated detail endpoint is checked before returning any cached data.
Python clients keep a small memory cache by default. Local MCP clients configure
a private directory, allowing version comparisons between separate processes.
Receipts store digests and small completion facts, never keys or comment bodies.
"""

from __future__ import annotations

from contextlib import contextmanager
from difflib import SequenceMatcher
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import time
import zlib

import elabapi_python as ep

from . import _body
from ._body_reads import page, span


def _digest(*values):
    return sha256(json.dumps(values, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _location(record, *, receipt=False):
    """Use separate local stores for different API servers and credentials."""
    directory = vars(record.api).get("body_history_dir")
    if directory is None and not receipt:
        return None
    if directory is None:
        directory = Path.home() / ".elablink" / "body-history"
    config = getattr(record.api, "configuration", None)
    if config is None:
        config = record.api.api_client.configuration
    key = config.api_key.get("Authorization")
    if not key:
        raise ValueError("A scoped API credential is required for persistent history.")
    return Path(directory) / (_digest(config.host.rstrip("/"), key) + ".sqlite3")


@contextmanager
def _store(path, *, write=False):
    """Open briefly, using read-only SQLite for all preview and lookup paths."""
    if not write and not path.is_file():
        yield None
        return
    if path.is_symlink() or (path.exists() and path.stat().st_nlink != 1):
        raise ValueError("Invalid local history file.")
    if write:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.touch(mode=0o600, exist_ok=True)
    if not path.is_file():
        raise ValueError("Invalid local history file.")
    db = sqlite3.connect(path.resolve().as_uri() + ("?mode=rw" if write else "?mode=ro"), uri=True)
    try:
        if write:
            db.execute("CREATE TABLE IF NOT EXISTS bodies "
                       "(record, version, format, modified, seen, body, PRIMARY KEY(record,version))")
            db.execute("CREATE TABLE IF NOT EXISTS receipts "
                       "(key TEXT PRIMARY KEY, digest TEXT, result TEXT)")
        with db:
            yield db
    finally:
        db.close()


def _record(record):
    return f"{record.entity_type}/{record.ID}"


def remember(record, data, version):
    """Retain up to 12 versions per record, limited to 64 MiB per credential."""
    if not hasattr(getattr(record, "api", None), "__dict__"):
        return
    source = data.get("body") or ""
    if not isinstance(source, str) or not isinstance(version, str):
        return
    fmt = "markdown" if str(data.get("content_type")) == "2" else "html"
    modified = data.get("modified_at")
    key = _record(record)
    path = _location(record)
    if path is None:
        history = vars(record.api).setdefault("_body_versions", {})
        history.pop((key, version), None)
        history[key, version] = fmt, modified, source
        while len(history) > 12:
            del history[next(iter(history))]
        return
    with _store(path, write=True) as db:
        now = time.time_ns()
        existing = db.execute("UPDATE bodies SET seen=?, modified=? WHERE record=? AND version=?",
                              (now, modified, key, version))
        if existing.rowcount:
            return
        data = zlib.compress(source.encode("utf-8"))
        if len(data) > 64 * 1024**2:
            return
        db.execute("INSERT INTO bodies VALUES (?,?,?,?,?,?)", (key, version, fmt, modified, now, data))
        db.execute("DELETE FROM bodies WHERE rowid IN (SELECT rowid FROM bodies WHERE record=? "
                   "ORDER BY seen DESC LIMIT -1 OFFSET 12)", (key,))
        db.execute("DELETE FROM bodies WHERE rowid IN (SELECT rowid FROM "
                   "(SELECT rowid, sum(length(body)) OVER (ORDER BY seen DESC) AS bytes FROM bodies) "
                   "WHERE bytes>?)", (64 * 1024**2,))


def _history(record, version=None):
    """Read metadata for the list, decompressing only a specifically selected body."""
    key = _record(record)
    path = _location(record)
    if path is None:
        entries = getattr(record.api, "__dict__", {}).get("_body_versions", {})
        return [(v, fmt, modified, body if version else None)
                for (k, v), (fmt, modified, body) in reversed(entries.items())
                if k == key and (version is None or v == version)]
    with _store(path) as db:
        if db is None:
            return []
        if version is None:
            return db.execute("SELECT version,format,modified,NULL FROM bodies "
                              "WHERE record=? ORDER BY seen DESC", (key,)).fetchall()
        row = db.execute("SELECT version,format,modified,body FROM bodies "
                         "WHERE record=? AND version=?", (key, version)).fetchone()
        return [(*row[:3], zlib.decompress(row[3]).decode("utf-8"))] if row else []


def _receipt(record, operation, key, payload, *, reserve=False):
    """Reserve a key before dispatch. Interrupted requests require manual review."""
    if not isinstance(key, str) or not key.strip() or len(key) > 256:
        raise ValueError("Use a nonempty idempotency_key of up to 256 characters.")
    request = _digest(_record(record), operation, key)
    digest = _digest(payload)
    path = _location(record, receipt=True)
    with _store(path, write=reserve) as db:
        if db is None:
            return None
        if reserve and db.execute("INSERT OR IGNORE INTO receipts VALUES (?,?,NULL)",
                                  (request, digest)).rowcount:
            return None
        found = db.execute("SELECT digest,result FROM receipts WHERE key=?", (request,)).fetchone()
        if found is None:
            return None
        if found[0] != digest:
            raise ValueError("idempotency_conflict: this key already identifies different content.")
        if found[1] is None:
            raise RuntimeError("idempotency_uncertain: an earlier request may have been sent. "
                               "Inspect the record before doing anything else.")
        return {**json.loads(found[1]), "replayed": True, "applied": False}


def _finish(record, operation, key, result):
    """Keep the confirmed server result even when finalising a local receipt fails."""
    if key is None:
        return result
    summary = {k: result[k] for k in ("version", "modified_at", "format", "changed",
               "preview", "stored_equals_sent", "error_code", "reason_recorded") if k in result}
    try:
        with _store(_location(record, receipt=True), write=True) as db:
            updated = db.execute("UPDATE receipts SET result=? WHERE key=? AND result IS NULL",
                                 (json.dumps(summary, default=str), _digest(_record(record), operation, key)))
            if updated.rowcount != 1:
                raise ValueError("Missing idempotency reservation.")
    except (OSError, sqlite3.Error, ValueError):
        warning = "Server write completed, but the local retry receipt could not be saved. Do not retry."
        return {**result, "receipt_recorded": False, "replayed": False,
                "warning": (result.get("warning", "") + " " + warning).strip()}
    return {**result, "receipt_recorded": True, "replayed": False}


def _server_rows(record):
    from .experiment import _read_sdk_json

    try:
        rows = _read_sdk_json(ep.RevisionsApi(record.api.api_client).read_entity_revisions(
            record.entity_type, record.ID, _preload_content=False))
    except ep.rest.ApiException as exc:
        if exc.status in (404, 405, 501):
            return None
        raise
    if not isinstance(rows, list) or not all(isinstance(r, dict) and type(r.get("id")) is int for r in rows):
        raise ValueError("Unexpected eLabFTW revisions response.")
    return rows


def _historical(record, from_version, revision, current):
    if (revision is None) == (from_version is None):
        raise ValueError("Select exactly one revision ID or observed from_version.")
    if revision is not None:
        from .experiment import _read_sdk_json

        if type(revision) is not int or revision <= 0:
            raise ValueError("Supply a positive revision ID.")
        rows = _server_rows(record)
        if rows is None:
            raise ValueError("The server does not expose revisions. Use an observed from_version.")
        if not any(row["id"] == revision for row in rows):
            raise ValueError("revision_not_found: this revision is not listed on this record.")
        row = _read_sdk_json(ep.RevisionsApi(record.api.api_client).read_entity_revision(
            record.entity_type, record.ID, revision, _preload_content=False))
        if (not isinstance(row, dict) or row.get("id") != revision
                or row.get("item_id", record.ID) != record.ID or "body" not in row):
            raise ValueError("Revision result does not match the requested record and revision.")
        return _body._snapshot(record, row)
    if not isinstance(from_version, str) or not from_version:
        raise ValueError("Use an observed body version from this record.")
    if from_version == current[2]:
        return current
    rows = _history(record, from_version)
    if not rows:
        raise ValueError("version_not_found: version unavailable locally. Choose a server revision.")
    version, fmt, _, body = rows[0]
    saved = _body._snapshot(record, {"body": body, "content_type": 1 if fmt == "html" else 2})
    if saved[2] != version:
        raise ValueError("Invalid local body snapshot.")
    return saved


def _parts(snapshot):
    """Exclude child spans so an inserted block does not change all its ancestors."""
    source, fmt, _ = snapshot
    try:
        doc = _body._document(source, fmt)
    except ValueError:
        return [("body", "body", source)]
    children = {}
    for block in doc.blocks.values():
        children.setdefault(block.parent, []).append(span(block))

    def own(key, start, end):
        pieces = []
        for left, right in children.get(key, ()):
            pieces.append(source[start:left])
            start = right
        pieces.append(source[start:end])
        return "".join(pieces).strip()

    parts = [(b.id, b.type, own(b.id, *span(b))) for b in doc.blocks.values()]
    rest = own(None, 0, len(source))
    if rest:
        parts.append((None, "fragment", rest))
    return parts


def _changes(old, new):
    before, after = _parts(old), _parts(new)

    def keys(parts):
        return [(kind, snippet) for _, kind, snippet in parts]

    def entry(a=None, b=None):
        left = a[2] if a else ""
        right = b[2] if b else ""
        start = 0
        if a and b:
            while start < min(len(left), len(right)) and left[start] == right[start]:
                start += 1
        left_edge = max(0, start - 60)
        return {
            "change": "changed" if a and b else "removed" if a else "added",
            "type": (b or a)[1], "before_id": a[0] if a else None, "after_id": b[0] if b else None,
            "before": left[left_edge:left_edge + 180], "after": right[left_edge:left_edge + 180],
            "snippet_truncated": max(len(left), len(right)) > 180,
        }

    matcher = SequenceMatcher(None, keys(before), keys(after))
    for op, i, j, k, l in matcher.get_opcodes():
        if op == "equal":
            continue
        while i < j and k < l and before[i][1] == after[k][1]:
            yield entry(before[i], after[k])
            i += 1
            k += 1
        for a in before[i:j]:
            yield entry(a=a)
        for b in after[k:l]:
            yield entry(b=b)


class _CompletedRetry(Exception):
    """Stop the plan if an identical request completed while approval was pending."""


def _body_write(record, operation, content, *, expected_version, preview, reason, confirm,
                idempotency_key=None, historical_format=None):
    if type(preview) is not bool:
        raise ValueError("preview must be a boolean.")
    if not isinstance(content, str) or (operation == "append_record_body" and not content.strip()):
        raise ValueError("Supply the main text as a string, nonempty when appending.")
    current = _body._snapshot(record, record.refresh())
    _, fmt, version = current
    if historical_format and historical_format != fmt:
        raise ValueError("Restore requires a revision in the same editor format.")
    request = [content, reason]
    if idempotency_key is not None and not preview:
        done = _receipt(record, operation, idempotency_key, request)
        if done is not None:
            return done
    if expected_version is not None:
        _body._check(version, expected_version)

    def before_save(plan):
        if confirm is not None:
            confirm(plan)
        if idempotency_key is not None:
            done = _receipt(record, operation, idempotency_key, request, reserve=True)
            if done is not None:
                raise _CompletedRetry(done)

    # One plan freezes resolved upload URLs before consent. Never expand tokens
    # in a historical snapshot, including literal examples in code blocks.
    try:
        result = _body.apply(record, [{"operation": operation, fmt: content}],
                             version, preview, reason, resolve_uploads=historical_format is None,
                             confirm=before_save if confirm or idempotency_key is not None else None)
    except _CompletedRetry as completed:
        return completed.args[0]
    if not result["applied"]:
        return result
    return _finish(record, operation, idempotency_key, result)


class BodyHistory:
    """Version-aware body history and retry guards shared by both record kinds."""

    def get_record_state(self) -> dict:
        """Read a small snapshot, counting current attachments only."""
        data = self.refresh()
        source, fmt, version = _body._snapshot(self, data)
        remember(self, data, version)
        uploads = data.get("uploads")
        if uploads is None:
            uploads = self.get_files() or []
        count = sum(self._get_attr(u, "state") in (None, 1, "1") for u in uploads)
        return {"version": version, "format": fmt, "modified_at": data.get("modified_at"),
                "body_length": len(source), "attachment_count": count}

    def list_record_revisions(self, *, offset=0, limit=25, expected_version=None) -> dict:
        """List server revisions and recent local snapshots, without their bodies."""
        data = self.refresh()
        current = _body._snapshot(self, data)
        if expected_version is not None:
            _body._check(current[2], expected_version)
        remember(self, data, current[2])
        rows = _server_rows(self)
        fields = ("id", "created_at", "userid", "fullname", "content_type", "parent_id")
        revisions = [{"source": "server", **{k: row[k] for k in fields if k in row}}
                     for row in rows or []]
        revisions.extend({"source": "local", "version": version, "format": fmt,
                          "modified_at": modified, "current": version == current[2]}
                         for version, fmt, modified, _ in _history(self))
        return {"version": current[2], "server_revisions": rows is not None,
                **page(revisions, "revisions", offset, limit)}

    def diff_record_body(self, *, from_version=None, revision=None, offset=0, limit=25,
                         expected_version=None) -> dict:
        """Compare a locally observed version or server revision to the current body."""
        data = self.refresh()
        current = _body._snapshot(self, data)
        if expected_version is not None:
            _body._check(current[2], expected_version)
        old = _historical(self, from_version, revision, current)
        remember(self, data, current[2])
        changes = list(_changes(old, current)) if old[2] != current[2] else []
        if not changes and old[2] != current[2]:
            changes = [{"change": "changed", "type": "body", "before_id": None, "after_id": None,
                        "before": old[0][:180], "after": current[0][:180], "snippet_truncated": True}]
        return {"from_version": old[2], "version": current[2], "modified_at": data.get("modified_at"),
                **page(changes, "changes", offset, limit)}

    def restore_record_revision(self, revision=None, *, from_version=None, expected_version,
                                preview=False, reason=None, confirm=None) -> dict:
        """Read a revision and restore only its body using the normal guarded edit path."""
        current = _body._snapshot(self, self.refresh())
        _body._check(current[2], expected_version)
        raw, fmt, _ = _historical(self, from_version, revision, current)
        return _body_write(self, "replace_record_body", raw, expected_version=expected_version,
                           historical_format=fmt, preview=preview, reason=reason, confirm=confirm)

    def append_record_body(self, html, *, expected_version=None, preview=False,
                           idempotency_key=None, reason=None, confirm=None) -> dict:
        """Append in the record's original format. Reuse an idempotency key on retry."""
        return _body_write(self, "append_record_body", html, expected_version=expected_version,
                           preview=preview, reason=reason, confirm=confirm,
                           idempotency_key=idempotency_key)

    def replace_record_body(self, html, *, expected_version=None, preview=False,
                            reason=None, confirm=None) -> dict:
        """Replace the entire source, optionally checking an earlier version first."""
        return _body_write(self, "replace_record_body", html, expected_version=expected_version,
                           preview=preview, reason=reason, confirm=confirm)

    def add_record_comment(self, text, *, expected_version=None, idempotency_key=None,
                           preview=False) -> dict:
        """Post a comment once per key and body version guard, without changing body text."""
        if not isinstance(text, str) or not text.strip() or type(preview) is not bool:
            raise ValueError("Supply a nonempty comment and a boolean preview.")
        data = self.refresh()
        version = _body._snapshot(self, data)[2]
        operation = "add_record_comment"
        if preview:
            if expected_version is not None:
                _body._check(version, expected_version)
            return {"version": version, "applied": False, "preview": True,
                    "after": text[:500], "truncated": len(text) > 500}
        if idempotency_key is not None:
            done = _receipt(self, operation, idempotency_key, text)
            if done is not None:
                return done
        if expected_version is not None:
            _body._check(version, expected_version)
        if idempotency_key is not None:
            done = _receipt(self, operation, idempotency_key, text, reserve=True)
            if done is not None:
                return done
        self.add_comment(text)
        result = {"version": _body._snapshot(self, self._data)[2],
                  "modified_at": self._data.get("modified_at"), "applied": True, "preview": False}
        return _finish(self, operation, idempotency_key, result)
