"""Plan versioned edits entirely in memory. All selectors address the original outline."""
from __future__ import annotations

from ._body_reads import size, span
from ._body_links import Uploads

# Public tool name -> source splice name, selector, accepted parameters.
_SPECS = {
    "replace_record_section": ("replace_section", "section_id", "html markdown include_subsections"),
    "insert_record_section": ("insert_section", "block_id", "title html markdown level accordion position"),
    "rename_record_heading": ("rename_heading", "section_id", "text"),
    "replace_record_text": ("replace_text", "block_id", "old new"),
    "replace_record_paragraph": ("replace_paragraph", "paragraph_id", "html markdown"),
    "insert_record_paragraph": ("insert_paragraph", "block_id", "position text html"),
    "delete_record_block": ("delete_body_block", "block_id", ""),
    "update_table_cell": ("update_table_cell", "table_id", "row column text html"),
    "add_table_row": ("add_table_row", "table_id", "values values_html"),
    "insert_table_row": ("insert_table_row", "table_id", "index values values_html"),
    "delete_table_row": ("delete_table_row", "table_id", "index"),
    "replace_record_table": ("replace_table", "table_id", "html"),
    "replace_record_list": ("replace_list", "list_id", "html"),
    "insert_record_list_item": ("insert_list_item", "list_id", "index text html"),
    "replace_record_list_item": ("replace_list_item", "item_id", "text html"),
    "delete_record_list_item": ("delete_list_item", "item_id", ""),
    "insert_record_block": ("insert_block", "block_id", "position html"),
    "insert_record_image": ("insert_image", "block_id", "position upload_id width alt caption_html"),
    "move_record_block": ("move_block", "block_id", "target_block_id position"),
    "replace_record_body": ("replace_body", None, "html markdown"),
    "append_record_body": ("append_body", None, "html markdown"),
}
_DEFAULTS = dict(position="after", include_subsections=False, level=2, accordion=False)
_ALIASES = {op: name for name, (op, _, _) in _SPECS.items()}


def _prepare(edit, fmt, uploads, resolve):
    """Reject extraneous keys before execution, especially nested kinds, IDs and approvals."""
    if not isinstance(edit, dict):
        raise ValueError("Each edit must be an object.")
    params = dict(edit)
    name = params.pop("operation", None) if "operation" in params else params.pop("op", None)
    if not isinstance(name, str) or name not in _SPECS:
        raise ValueError("Use the name of a supported body editing tool as operation.")
    op, selector, fields = _SPECS[name]
    key = params.pop(selector, None) if selector else "body"
    if not isinstance(key, str) or not key:
        raise ValueError(f"block_not_found: supply {selector}.")
    allowed = fields.split()
    if set(params) - set(allowed):
        raise ValueError(f"Unexpected arguments for {name}.")
    args = {k: v for k, v in params.items() if v is not None}
    for k in allowed:
        if k not in args and k in _DEFAULTS:
            args[k] = _DEFAULTS[k]
        if k in ("old", "new", "row", "column", "index", "title", "target_block_id", "upload_id") and k not in args:
            raise ValueError(f"Missing {k} for {name}.")
    for k in ("include_subsections", "accordion"):
        if k in args and type(args[k]) is not bool:
            raise ValueError(f"{k} must be a boolean.")
    for k in ("text", "old", "new", "title", "html", "markdown", "target_block_id", "alt", "caption_html"):
        if k in args and not isinstance(args[k], str):
            raise ValueError(f"Supply {k} as a string.")
    if "position" in args and args["position"] not in ("before", "after"):
        raise ValueError("Choose 'before' or 'after'.")
    if "level" in args and (type(args["level"]) is not int or not 1 <= args["level"] <= 6):
        raise ValueError("Choose a heading level from 1 through 6.")
    if op in ("insert_section", "rename_heading"):
        title = args.get("title", args.get("text", ""))
        if not title.strip() or "\n" in title or "\r" in title:
            raise ValueError("Supply a nonempty, single-line heading.")
    if "text" in allowed and "html" in allowed and ("text" in args) == ("html" in args):
        raise ValueError("Supply exactly one of text or html.")
    if op == "insert_paragraph" and not args.get("text", args.get("html", "")).strip():
        raise ValueError("Supply a nonempty paragraph.")
    if "values" in allowed:
        if ("values" in args) == ("values_html" in args):
            raise ValueError("Supply exactly one of values or values_html.")
        values = args.get("values", args.get("values_html"))
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise ValueError("Supply an array of strings for this row.")
    if fmt == "markdown" and ("html" in args or "values_html" in args or op in {
        "insert_block", "insert_image", "move_block", "replace_table", "insert_table_row",
        "delete_table_row", "replace_list", "insert_list_item", "replace_list_item", "delete_list_item",
    }):
        raise ValueError("This rich edit requires an HTML record.")
    if resolve:
        if "html" in args:
            args["html"] = uploads.resolve(args["html"])
        if "values_html" in args:
            args["values_html"] = [uploads.resolve(v) for v in args["values_html"]]
    if "markdown" in allowed:
        if fmt not in args or ("html" in args and "markdown" in args):
            raise ValueError(f"This record uses {fmt}. Supply only the {fmt} parameter.")
        args["content"] = args.pop(fmt)
    elif "html" in allowed and "text" not in allowed and "html" not in args:
        raise ValueError("Supply an HTML fragment.")
    if op == "insert_image":
        position = args.pop("position")
        args = dict(position=position, html=uploads.image(**args))
        op = "insert_block"
    return name, op, key, args


def _remap(old, new, aliases, start, end, inserted, op, key):
    """Track surviving source starts through a splice, including both halves of a move."""
    starts = {span(b)[0]: k for k, b in new.blocks.items()}
    mapping = {}
    if op == "move_block":
        left, right = span(old.blocks[key])
    for original, current in aliases.items():
        block = old.blocks[current]
        pos, _ = span(block)
        if pos >= end:
            pos += inserted - (end - start)
        elif pos >= start:
            if op == "move_block":
                if left <= pos < right:
                    pos += (end - right) if left == start else (start - left)
                else:
                    pos += (right - left) * (1 if pos < left else -1)
            elif not (pos == start and key == current and op in
                      ("replace_table", "replace_list", "replace_paragraph", "replace_text")):
                continue
        found = starts.get(pos)
        if found and found[0] == current[0]:
            mapping[original] = found
    return mapping


def _excerpt(text, maximum=500):
    return text if len(text) <= maximum else text[:maximum // 2] + " … " + text[-maximum // 2:]


def _at(aliases, key):
    if key == "end":
        return key
    if key not in aliases:
        raise ValueError("block_not_found: target is absent or was removed by an earlier edit.")
    return aliases[key]


def _source(doc, key):
    a, b = span(doc.blocks[key])
    return doc.source[a:b]


def plan(record, data, source, fmt, edits, resolve=True):
    """Return one new body and a bounded preview. No write can occur during planning."""
    from ._body import _document
    if not isinstance(edits, list) or not edits or len(edits) > 50:
        raise ValueError("too_large: supply between 1 and 50 edits.")
    uploads = Uploads(record, data)
    prepared = [_prepare(edit, fmt, uploads, resolve) for edit in edits]
    whole = any(op in ("replace_body", "append_body") for _, op, _, _ in prepared)
    if whole and len(edits) != 1:
        raise ValueError("Apply an entire body replacement or append separately.")
    # Whole-body and legacy append must also work on records with unsupported markup.
    original = doc = None if whole else _document(source, fmt)
    aliases = {} if whole else {key: key for key in doc.blocks}
    changes = []
    truncated = False
    max_chars = max(10, min(500, 3000 // len(edits)))
    for name, op, key, args in prepared:
        if whole:
            start = 0 if op == "replace_body" else len(source)
            end, part = len(source), args["content"]
        else:
            current = _at(aliases, key)
            if "target_block_id" in args:
                args["target_block_id"] = _at(aliases, args["target_block_id"])
            try:
                start, end, part = doc.edit(op, current, **args)
            except ValueError as exc:
                message = str(exc)
                if "unique" in message and not message.startswith("match_"):
                    raise ValueError("match_not_unique: " + message) from exc
                raise
            if not 0 <= start <= end <= len(source):
                raise ValueError("Unsafe body range. Read the current outline again.")
        before = source[start:end]
        source = source[:start] + part + source[end:]
        if not whole and before != part:
            new = _document(source, fmt)
            aliases = _remap(doc, new, aliases, start, end, len(part), op, current)
            doc = new
        changes.append(dict(operation=name, block_id=key, before=_excerpt(before, max_chars),
                            after=_excerpt(part, max_chars), changed=before != part))
        truncated |= max(len(before), len(part)) > max_chars
    if whole:
        changed, added, removed, renumbered = ["body"], [], [], {}
    else:
        changed = [aliases[k] for k in aliases if _source(original, k) != _source(doc, aliases[k])]
        surviving = set(aliases.values())
        added = [k for k in doc.blocks if k not in surviving]
        removed = [k for k in original.blocks if k not in aliases]
        renumbered = {k: v for k, v in aliases.items() if k != v}
    if size(changes) > 10500:
        for change in changes:
            change["before"] = _excerpt(change["before"], 10)
            change["after"] = _excerpt(change["after"], 10)
        truncated = True
    result = dict(changes=changes, truncated=truncated, changed_block_ids=changed,
                  added_block_ids=added, removed_block_ids=removed, renumbered=renumbered)
    if len(changes) == 1:
        result.update(changes[0])
    else:
        result.update(before=f"{len(changes)} planned edits", after="See changes for each source splice.")
    if size(result) > 16500:
        result.update(truncated=True, refresh_outline=True, changed_block_ids=changed[:40],
                      added_block_ids=added[:40], removed_block_ids=removed[:40],
                      renumbered=dict(list(renumbered.items())[:40]))
    return source, result
