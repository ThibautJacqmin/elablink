"""Version-checked main-text edits shared by experiments and resources.

Each operation plans one source splice. The public API never needs to send a
whole record through an AI client, even though eLabFTW stores the body as a
single field. A preflight check reduces, but cannot eliminate, concurrent edits.
"""
from __future__ import annotations

from hashlib import sha256

from ._body_html import HTMLDocument, equivalent


def _snapshot(record, data):
    raw = data.get("body")
    if raw is None:
        raw = ""
    if not isinstance(raw, str):
        raise ValueError("The record did not return a text body.")
    kind = data.get("content_type")
    if kind in (1, "1"):
        fmt = "html"
    elif kind in (2, "2"):
        fmt = "markdown"
    else:
        raise ValueError("Unknown body format. Check this record's editor in eLabFTW.")
    # Identical templates on two records must not make their selectors interchangeable.
    scope = f"{record.entity_type}/{record.ID}/{fmt}\0"
    version = sha256((scope + raw).encode("utf-8")).hexdigest()
    return raw, fmt, version


def _document(source, fmt):
    if fmt == "html":
        return HTMLDocument(source)
    from ._body_markdown import MarkdownDocument

    return MarkdownDocument(source)


def _check(actual, expected):
    if not isinstance(expected, str) or expected != actual:
        raise ValueError("version_mismatch: Body version mismatch. Read the current outline and select the target again.")


def _remember(record, data, version):
    from ._body_history import remember
    remember(record, data, version)


def _open(record, expected_version):
    data = record.refresh()
    source, fmt, version = _snapshot(record, data)
    if expected_version is not None:
        _check(version, expected_version)
    _remember(record, data, version)
    return data, _document(source, fmt), {"format": fmt, "version": version,
                                         "modified_at": data.get("modified_at")}


def outline(record, section_id=None, depth=None, types=None, text_chars=140,
            offset=0, limit=None, expected_version=None):
    from ._body_reads import outline as project
    data, doc, meta = _open(record, expected_version)
    return {**meta, **project(record, data, doc, section_id, depth, types, text_chars, offset, limit)}


def read(record, block_id, expected_version, fields=None, offset=0, limit=None):
    from ._body_reads import read as project
    if expected_version is None:
        raise ValueError("version_mismatch: supply the version from the outline.")
    data, doc, meta = _open(record, expected_version)
    return {**meta, **project(record, data, doc, block_id, fields, offset, limit)}


def find(record, query, regex=False, section_id=None, offset=0, limit=50, expected_version=None):
    from ._body_reads import find as search
    _, doc, meta = _open(record, expected_version)
    return {**meta, **search(doc, query, regex, section_id, offset, limit)}


def _attribute_changes(before, after):
    """Explain changed attributes even when a long file URL fills the excerpt."""
    from html.parser import HTMLParser

    class Start(HTMLParser):
        tag = None

        def handle_starttag(self, tag, attrs):
            self.tag, self.attrs = tag, dict(attrs)

    left, right = Start(), Start()
    left.feed(before)
    right.feed(after)
    if not left.tag or left.tag != right.tag:
        return []
    changes = []
    for key in sorted(left.attrs.keys() | right.attrs.keys()):
        if key in left.attrs and key in right.attrs and left.attrs[key] == right.attrs[key]:
            continue
        old, new = left.attrs.get(key), right.attrs.get(key)
        changes.append(dict(type="attribute", tag=left.tag[:40], attribute=key[:60],
                            before=old[:100] if old is not None else None,
                            after=new[:100] if new is not None else None,
                            truncated=len(old or "") > 100 or len(new or "") > 100))
    return changes


def _verify(proposed, saved, fmt, saved_fmt):
    """Provide specific, bounded evidence of unexpected rewriting after a PATCH."""
    import re
    from difflib import SequenceMatcher
    if fmt == saved_fmt:
        if proposed == saved:
            return True, [], False
        if fmt == "html":
            try:
                if equivalent(proposed, saved):
                    return True, [], False
            except ValueError:
                pass
        elif proposed.replace("\r\n", "\n") == saved.replace("\r\n", "\n"):
            return True, [], False
    # Compare tags and text runs, not all character pairs in a large document.
    def tokens(value):
        return re.findall(r"<[^>]*>|[^<]+|<", value) if fmt == "html" else value.splitlines(True)
    a, b = tokens(proposed), tokens(saved)
    differences = []
    if fmt != saved_fmt:
        differences.append({"type": "format", "before": fmt, "after": saved_fmt})
    for op, i, j, k, n in SequenceMatcher(None, a, b).get_opcodes():
        if op == "equal":
            continue
        if len(differences) >= 6:
            return False, differences, True
        before, after = "".join(a[i:j]), "".join(b[k:n])
        if fmt == "html" and op == "replace" and j == i + 1 and n == k + 1 and before.startswith("<"):
            try:
                details = _attribute_changes(before, after)
            except (ValueError, AssertionError, IndexError):
                details = []
            if details:
                differences.extend(details)
                if len(differences) > 6:
                    return False, differences[:6], True
                continue
        differences.append({"type": op, "before": before[:100], "after": after[:100],
                            "truncated": len(before) > 100 or len(after) > 100})
    return False, differences, any(row.get("truncated") for row in differences)


def apply(record, edits, expected_version, preview=False, reason=None, *, resolve_uploads=True,
          confirm=None):
    """Validate all edits, recheck once, then issue one body-only write.

    Record and upload changes have separate eLabFTW endpoints. An optional
    comment is sent only after the body save has been independently verified.
    """
    from ._body_batch import plan
    if type(preview) is not bool:
        raise ValueError("preview must be a boolean.")
    if reason is not None and (not isinstance(reason, str) or not reason.strip() or len(reason) > 1000):
        raise ValueError("Supply a nonempty edit reason of up to 1000 characters.")
    data = record.refresh()
    source, fmt, version = _snapshot(record, data)
    _check(version, expected_version)
    updated, result = plan(record, data, source, fmt, edits, resolve_uploads)
    result.update(version=version, modified_at=data.get("modified_at"), format=fmt,
                  changed=updated != source, applied=False, preview=preview, stored_equals_sent=None)
    if preview or source == updated:
        return result

    if confirm is not None:
        confirm({**result, "preview": True})
    _remember(record, data, version)
    _check(_snapshot(record, record.refresh())[2], version)
    try:
        if edits[0].get("operation", edits[0].get("op")) == "append_record_body":
            record._sync({"bodyappend": updated[len(source):]})
        else:
            record._sync({"body": updated})
        saved_data = record._data
        saved, saved_fmt, new_version = _snapshot(record, saved_data)
    except Exception as exc:
        from .exceptions import safe_error_message
        raise RuntimeError("Body save unconfirmed. Inspect the record before retrying. "
                           + safe_error_message(exc)) from None
    if new_version == version:
        raise RuntimeError("sanitiser_changed_content: body unchanged after save. Inspect it before retrying.")
    try:
        _remember(record, saved_data, new_version)
    except Exception:
        # A local disk error after a verified save must not invite a second append.
        result.update(history_recorded=False, history_warning="Body saved. Local snapshot unavailable.")
    matches, differences, truncated = _verify(updated, saved, fmt, saved_fmt)
    result.update(applied=True, version=new_version, modified_at=saved_data.get("modified_at"),
                  stored_equals_sent=matches, stored_exact=saved == updated,
                  sanitiser_changes=differences, truncated=result["truncated"] or truncated)
    if not matches:
        result.update(error_code="sanitiser_changed_content", refresh_outline=True,
                      warning="Saved body differs. Inspect the record before retrying.")
    elif reason is not None:
        from html import escape
        try:
            record.add_comment("Edit reason: " + escape(reason.strip()))
            result["reason_recorded"] = True
        except Exception:
            result.update(reason_recorded=False, warning="Body saved. Reason comment not confirmed. Check comments.")
    from ._body_reads import size
    if size(result) > 19500:
        result.update(truncated=True, refresh_outline=True)
        for change in result["changes"]:
            change.pop("before", None)
            change.pop("after", None)
    return result


def edit(record, operation, block_id, expected_version, preview, *, reason=None, **args):
    """Route Python convenience methods through the same planner as MCP batches."""
    from ._body_batch import _ALIASES, _SPECS
    name = _ALIASES[operation]
    return apply(record, [{"operation": name, _SPECS[name][1]: block_id, **args}],
                 expected_version, preview, reason)
