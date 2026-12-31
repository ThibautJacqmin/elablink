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
        raise ValueError("Body version mismatch. Read the current outline and select the target again.")


def outline(record):
    source, fmt, version = _snapshot(record, record.refresh())
    return {"format": fmt, "version": version, "blocks": _document(source, fmt).outline()}


def read(record, block_id, expected_version):
    source, fmt, version = _snapshot(record, record.refresh())
    _check(version, expected_version)
    block = _document(source, fmt).read(block_id)
    return {**block, "format": fmt, "version": version}


def _validate(operation, fmt, args):
    """Distinguish literal text from rich fragments and reject accidental conversion."""
    if "html" in args:
        html = args.pop("html")
        markdown = args.pop("markdown")
        content, wrong = (html, markdown) if fmt == "html" else (markdown, html)
        if not isinstance(content, str) or wrong is not None:
            raise ValueError(f"This record uses {fmt}. Supply only the {fmt} parameter.")
        args["content"] = content
    for name in ("include_subsections", "accordion"):
        if name in args and type(args[name]) is not bool:
            raise ValueError(f"{name} must be a boolean.")
    for name in ("text", "old", "new", "title"):
        if name in args and not isinstance(args[name], str):
            raise ValueError(f"{name} must be a string.")
    if "position" in args and args["position"] not in ("before", "after"):
        raise ValueError("Choose 'before' or 'after'.")
    if "level" in args and (type(args["level"]) is not int or not 1 <= args["level"] <= 6):
        raise ValueError("Choose a heading level from 1 through 6.")
    if operation in ("insert_section", "rename_heading"):
        title = args.get("title", args.get("text"))
        if not title.strip() or "\n" in title or "\r" in title:
            raise ValueError("Supply a nonempty, single-line heading.")
    if operation == "insert_paragraph" and not args["text"].strip():
        raise ValueError("Supply a nonempty paragraph.")


def _snippet(text):
    return text if len(text) <= 500 else text[:245] + " … " + text[-245:]


def edit(record, operation, block_id, expected_version, preview, **args):
    """Plan, optionally preview, then recheck and save exactly one body field."""
    if type(preview) is not bool:
        raise ValueError("preview must be a boolean.")
    source, fmt, version = _snapshot(record, record.refresh())
    _check(version, expected_version)
    _validate(operation, fmt, args)
    document = _document(source, fmt)
    start, end, replacement = document.edit(operation, block_id, **args)
    if not 0 <= start <= end <= len(source):
        raise ValueError("Unsafe body range. Read the current outline again.")
    updated = source[:start] + replacement + source[end:]
    changed = updated != source
    result = {
        "version": version, "format": fmt, "block_id": block_id, "preview": preview,
        "changed": changed, "applied": False, "before": _snippet(source[start:end]),
        "after": _snippet(replacement), "truncated": max(end - start, len(replacement)) > 500,
    }
    if not changed:
        return result

    # Parse the complete proposal before writing, including new section boundaries.
    _document(updated, fmt)
    if preview:
        return result

    _check(_snapshot(record, record.refresh())[2], version)
    # Both record kinds re-read the server in _sync. A failed verification can
    # mean the change is already saved. Never repeat or roll back automatically.
    record._sync({"body": updated})
    saved, saved_fmt, new_version = _snapshot(record, record._data)
    matches = saved_fmt == fmt and saved == updated
    if not matches and saved_fmt == fmt == "html":
        try:
            matches = equivalent(updated, saved)
        except ValueError:
            matches = False
    if not matches:
        raise RuntimeError(
            "The saved body differs from the proposed edit. Inspect the record before retrying."
        )
    return {**result, "version": new_version, "applied": True}
