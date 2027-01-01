"""Compact, paginated projections of record bodies. Raw source never enters an outline."""

from __future__ import annotations

import json
import re
import subprocess
import sys

from ._body_links import Uploads


def size(value):
    return len(json.dumps(value, ensure_ascii=False, default=str).encode("utf-8"))


def page(rows, name, offset, limit, budget=16500):
    """Stop at a UTF-8 byte budget as well as a row count. Never skip omitted rows."""
    if type(offset) is not int or offset < 0:
        raise ValueError("Use a nonnegative offset.")
    if limit is not None and (type(limit) is not int or not 1 <= limit <= 500):
        raise ValueError("Use a limit from 1 to 500.")
    selected = []
    remaining = budget
    for row in rows[offset:] if limit is None else rows[offset:offset + limit]:
        remaining -= size(row) + 2
        if limit is not None and remaining < 0:
            if not selected:
                raise ValueError("too_large: one row exceeds the result budget. Request fewer fields.")
            break
        selected.append(row)
    next_offset = offset + len(selected)
    more = next_offset < len(rows)
    return {name: selected, "offset": offset, "total": len(rows),
            "truncated": more, "next_offset": next_offset if more else None}


def span(block):
    return (block.node.start if hasattr(block, "node") else block.start), block.end


def _selected(doc, section_id, depth=None, types=None):
    if section_id is not None and (section_id not in doc.blocks or doc.blocks[section_id].type != "section"):
        raise ValueError("block_not_found: choose a section ID from this record.")
    if depth is not None and (type(depth) is not int or depth < 0):
        raise ValueError("Use a nonnegative depth.")
    allowed = {"paragraph", "table", "section", "list", "list_item", "image"}
    if types is not None and (not isinstance(types, list) or not types or not set(types) <= allowed):
        raise ValueError("Choose a nonempty list of supported block types.")
    levels = {None: -1} if section_id is None else {}
    for key, block in doc.blocks.items():
        if key == section_id:
            levels[key] = 0
        elif block.parent in levels:
            levels[key] = levels[block.parent] + 1
        else:
            continue
        if (depth is None or levels[key] <= depth) and (types is None or block.type in types):
            yield key


def outline(record, data, doc, section_id, depth, types, text_chars, offset, limit):
    if type(text_chars) is not int or not 0 <= text_chars <= 500:
        raise ValueError("text_chars must be between 0 and 500.")
    uploads = Uploads(record, data)
    ids = set(_selected(doc, section_id, depth, types))
    rows = []
    for row in doc.outline(text_chars=text_chars):
        if row["id"] not in ids:
            continue
        block = doc.blocks[row["id"]]
        a, b = span(block)
        row["source_length"] = b - a
        if "has_math" not in row:
            content = doc.source[a:b]
            row.update(has_math=bool(re.search(r"\$|\\[\[\(]", content)),
                       has_image=bool(re.search(r"<img\b|!\[", content, re.I)),
                       has_link=bool(re.search(r"<a\b|\]\(", content, re.I)))
        uploads.image_info(row)
        for key in ("text", "alt"):
            if key in row and isinstance(row[key], str):
                row[key] = row[key][:text_chars]
        rows.append(row)
    return page(rows, "blocks", offset, limit, 4350 if section_id else 16500)


def read(record, data, doc, block_id, fields, offset, limit):
    if block_id not in doc.blocks:
        raise ValueError("block_not_found: read the current outline.")
    if type(offset) is not int or offset < 0 or (
        limit is not None and (type(limit) is not int or not 1 <= limit <= 20000)
    ):
        raise ValueError("Use a nonnegative offset and a limit from 1 to 20000.")
    row = doc.read(block_id)
    Uploads(record, data).image_info(row)
    a, b = span(doc.blocks[block_id])
    row["source_length"] = b - a
    if fields is not None:
        if not isinstance(fields, list) or not fields or not set(fields) <= row.keys():
            raise ValueError("Select fields present on this block, such as text, html or cells_html.")
        row = {k: v for k, v in row.items() if k in fields or k in ("id", "type")}
    if limit is None and not offset:
        return row
    if not offset and size(row) <= 16500 and all(
        len(row.get(k, "")) <= (limit or 16000) for k in ("html", "markdown", "text", "cells", "cells_html")
    ):
        return {**row, "truncated": False, "next_offset": None}
    # Single-field projections are losslessly pageable. For a large mixed result
    # use a named projection to avoid cutting a cell or skipping a text fragment.
    content = [k for k in ("html", "markdown", "text", "cells", "cells_html") if k in row]
    if not content:
        raise ValueError("too_large: select a smaller projection.")
    key = content[0]
    value = row[key]
    if isinstance(value, list):
        result = page(value, key, offset, min(limit or 100, 500))
    else:
        take = min(limit or 16000, len(value[offset:]))
        while size(value[offset:offset + take]) > 16000:
            take = take * 3 // 4
        end = offset + take
        result = {key: value[offset:end], "offset": offset, "total": len(value),
                  "truncated": end < len(value), "next_offset": end if end < len(value) else None}
    if len(content) > 1:
        result.update(truncated=True, omitted_fields=content[1:])
    return {"id": block_id, "type": row["type"], **result}


# Bound the time spent evaluating a user-supplied pattern across a large notebook.
# The isolated interpreter receives only plain text, never the API configuration.
_REGEX_WORKER = """
import json,re,sys
query,lines=json.loads(sys.stdin.buffer.read())
pattern=re.compile(query,re.I)
print(json.dumps([m.span() if (m:=pattern.search(s)) else None for s in lines]))
"""


def _matches(lines, query, regex):
    if not isinstance(query, str) or not query or len(query) > 512:
        raise ValueError("Use a nonempty query of at most 512 characters.")
    if type(regex) is not bool:
        raise ValueError("regex must be a boolean.")
    if not regex:
        pattern = re.compile(re.escape(query), re.I)
        return [m.span() if (m := pattern.search(line)) else None for line in lines]
    try:
        proc = subprocess.run([sys.executable, "-I", "-S", "-c", _REGEX_WORKER],
                              input=json.dumps([query, lines]).encode(), capture_output=True,
                              timeout=2, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as exc:
        raise ValueError("too_large: regex search exceeded two seconds.") from exc
    if proc.returncode:
        raise ValueError("Invalid regular expression.")
    return json.loads(proc.stdout)


def find(doc, query, regex, section_id, offset, limit):
    """Match one snippet per block, avoiding redundant parent section results."""
    ids = list(_selected(doc, section_id))
    # Section titles only. Body paragraphs, table cells and list items have
    # their own IDs, so reporting their parents again would hide useful hits.
    def searchable(key):
        block = doc.blocks[key]
        if block.type == "section":
            if hasattr(block, "title"):
                from ._body_html import text
                return text(block.title, doc.source)
            return block.label
        if block.type == "image":
            row = doc.read(key)
            return " ".join(filter(None, (row.get("alt"), row.get("text"))))
        return doc.read(key)["text"]
    ids = [key for key in ids if doc.blocks[key].type != "list"]
    lines = [searchable(key) for key in ids]
    rows = []
    for key, line, hit in zip(ids, lines, _matches(lines, query, regex)):
        if hit is None:
            continue
        start, end = hit
        rows.append({"block_id": key, "type": doc.blocks[key].type,
                     "snippet": line[max(0, start - 60):min(start + 180, end + 60)]})
    return page(rows, "matches", offset, limit)
