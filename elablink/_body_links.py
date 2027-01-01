"""Resolve record-scoped uploads and inspect only real href/src attributes."""
from __future__ import annotations

from collections import defaultdict
from html import escape, unescape
from pathlib import PurePath
import re
from urllib.parse import parse_qs, urlencode, urlsplit

from ._body_html import parse


_TOKEN = re.compile(r"\{\{upload:([1-9]\d*)\}\}")
_ATTR = re.compile(r"""([^\s=/>]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?""")
_IMAGE = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".tif", ".tiff"}


def _key(row):
    return str(row["long_name"]), str(row.get("storage") or 1)


def _urls(source):
    """Yield attribute ranges, never matching URL-like text in code or captions."""
    for node in parse(source).walk():
        name = "src" if node.tag == "img" else "href" if node.tag == "a" else None
        if not name or not node.attrs.get(name):
            continue
        tag = source[node.start:node.inner]
        for attr in _ATTR.finditer(tag, 1 + len(node.tag)):
            if attr[1].lower() != name or attr.lastindex == 1:
                continue
            start, end = attr.span(attr.lastindex)
            yield node.tag, unescape(tag[start:end]), node.start + start, node.start + end


class Uploads:
    """Resolve only active files belonging to the selected experiment or resource."""

    def __init__(self, record, data):
        self.record = record
        self._data = data
        self._rows = None
        self._by_key = None

    @property
    def rows(self):
        if self._rows is None:
            rows = self._data.get("uploads")
            if rows is None:
                rows = self.record.list_files()
                for row in rows:
                    for field in ("item_id", "state"):
                        row.setdefault(field, self.record._get_attr(row.get("raw"), field))
            self._rows = {
                row["id"]: row for row in rows
                if row.get("state") in (None, 1, "1") and row.get("item_id") in (None, self.record.ID)
            }
            self._by_key = {_key(row): row["id"] for row in self._rows.values() if row.get("long_name")}
        return self._rows

    def lookup(self, upload_id):
        if type(upload_id) is not int or upload_id <= 0 or upload_id not in self.rows:
            raise ValueError("upload_not_found: use an active upload ID on this record.")
        row = self.rows[upload_id]
        if not row.get("long_name"):
            raise ValueError("upload_not_found: no download path for this upload.")
        return row

    def url(self, upload_id):
        long_name, storage = _key(self.lookup(upload_id))
        root = self.record.api.configuration.host.rstrip("/").removesuffix("/api/v2")
        return root + "/app/download.php?" + urlencode({"f": long_name, "storage": storage})

    def resolve(self, html):
        if not isinstance(html, str):
            raise ValueError("Supply HTML as a string.")
        value = _TOKEN.sub(lambda m: escape(self.url(int(m[1])), quote=True), html)
        if "{{upload:" in value:
            raise ValueError("upload_not_found: use {{upload:123}} with a positive upload ID.")
        return value

    def image(self, upload_id, width=400, alt=None, caption_html=None):
        row = self.lookup(upload_id)
        filename = row.get("real_name") or row.get("name") or ""
        if PurePath(filename).suffix.casefold() not in _IMAGE:
            raise ValueError("Choose an image upload.")
        if type(width) is not int or not 1 <= width <= 4096:
            raise ValueError("Use an image width from 1 to 4096 pixels.")
        if alt is not None and not isinstance(alt, str):
            raise ValueError("Use a text image description.")
        desc = escape(filename if alt is None else alt, quote=True)
        url = escape(self.url(upload_id), quote=True)
        image = f'<img src="{url}" alt="{desc}" width="{width}" style="max-width: 100%; height: auto;">'
        if caption_html:
            from ._body_html import fragment
            caption = fragment(self.resolve(caption_html), inline=True)
            return f"<figure>{image}<figcaption>{caption}</figcaption></figure>"
        return f"<p>{image}</p>"

    def key_from_url(self, url):
        try:
            parts = urlsplit(url)
        except ValueError:
            return None
        if parts.scheme and parts.scheme not in ("https", "http"):
            return None
        if parts.netloc:
            config = getattr(self.record.api, "configuration", None)
            if not config:
                return None
            host = urlsplit(config.host)
            if parts.netloc.casefold() != host.netloc.casefold():
                return None
        if not re.search(r"(?:^|/)download\.php$", parts.path, re.I):
            return None
        query = parse_qs(parts.query)
        if len(query.get("f", [])) != 1:
            return None
        return query["f"][0], query.get("storage", ["1"])[0]

    def image_info(self, row):
        url = row.pop("src", None)
        if url:
            key = self.key_from_url(url)
            if key and (self._data.get("uploads") is not None or hasattr(self.record.api, "uploads")):
                self.rows
                row["upload_id"] = self._by_key.get(key)
        if row.get("type") == "image":
            row.setdefault("upload_id", None)

    def audit(self, source, offset=0, limit=50):
        from ._body_reads import page
        names = defaultdict(list)
        for key, row in self.rows.items():
            name = row.get("real_name") or row.get("name") or ""
            names[name.casefold()].append(key)
        issues, used = [], set()
        for tag, url, start, _ in _urls(source):
            ref = self.key_from_url(url)
            if ref is None:
                continue
            identifier = self._by_key.get(ref)
            if identifier is None:
                issues.append({"type": "missing", "tag": tag, "source_offset": start, "file": ref[0][:160]})
            else:
                used.add(identifier)
        for key, row in self.rows.items():
            if key not in used:
                issues.append({"type": "unreferenced", "upload_id": key,
                               "name": (row.get("real_name") or row.get("name") or "")[:160]})
        for name, ids in names.items():
            if len(ids) > 1:
                issues.append({"type": "duplicate_name", "name": name[:160], "upload_ids": ids[:100],
                               "count": len(ids), "truncated": len(ids) > 100})
        return {**page(issues, "issues", offset, limit), "referenced_count": len(used),
                "attachment_count": len(self.rows)}

    def rewrite(self, source, previous, new_upload_id):
        """Rewrite URL values in matching HTML attributes without serializing surrounding tags."""
        replacement = escape(self.url(new_upload_id), quote=True)
        spans = [(a, b) for _, url, a, b in _urls(source) if self.key_from_url(url) == _key(previous)]
        for a, b in reversed(spans):
            source = source[:a] + replacement + source[b:]
        return source, len(spans)


def replace_file(record, upload_id, path, *, expected_version, preview, reason, confirm):
    """Replace one upload, then repair only its links if the body still matches.

    The server issues the new upload ID only after replacement. Any failure
    past that point is explicitly partial and must not trigger another POST.
    """
    from . import _body
    from .exceptions import safe_error_message

    data = record.refresh()
    source, fmt, version = _body._snapshot(record, data)
    _body._check(version, expected_version)
    if fmt != "html":
        raise ValueError("Body link updates currently require HTML.")
    if type(preview) is not bool:
        raise ValueError("preview must be a boolean.")
    if reason is not None and (not isinstance(reason, str) or not reason.strip() or len(reason) > 1000):
        raise ValueError("Supply a nonempty edit reason of up to 1000 characters.")
    files = Uploads(record, data)
    old = files.lookup(upload_id)
    prior = _key(old)
    refs = sum(files.key_from_url(url) == prior for _, url, _, _ in _urls(source))
    proposal = dict(previous_upload_id=upload_id, version=version, modified_at=data.get("modified_at"),
                    operation="replace_attachment", preview=True, applied=False, links=refs,
                    before=f"Upload {upload_id}, {refs} HTML references",
                    after=f"Replace with {path.name} and update {refs} references to its new URL")
    if preview:
        return proposal
    if confirm:
        confirm(proposal)
    fresh = record.refresh()
    _body._check(_body._snapshot(record, fresh)[2], version)
    if _key(Uploads(record, fresh).lookup(upload_id)) != prior:
        raise ValueError("version_mismatch: attachment changed before replacement.")
    _body._remember(record, fresh, version)
    try:
        new_id = record.api.replace_upload(record.entity_type, record.ID, upload_id,
                                           file_path=str(path), return_id=True)
    except Exception as error:
        raise RuntimeError("Replacement unconfirmed. Inspect the uploads before retrying. "
                           + safe_error_message(error)) from None
    result = {**proposal, "preview": False, "applied": True, "upload_id": new_id,
              "links_updated": 0, "partial": True}
    try:
        after = record.refresh()
        raw, new_format, actual = _body._snapshot(record, after)
        result.update(version=actual, modified_at=after.get("modified_at"))
        current = Uploads(record, after)
        if new_id in files.rows or _key(current.lookup(new_id)) == prior:
            raise RuntimeError("The server did not confirm a distinct new upload and download URL.")
        updated, count = current.rewrite(source, old, new_id)
        if raw == updated and new_format == fmt:
            result.update(links_updated=count, stored_equals_sent=True, partial=False)
            if reason:
                record.add_comment("Edit reason: " + escape(reason.strip()))
                result["reason_recorded"] = True
            return result
        _body._check(actual, version)
        saved = _body.apply(record, [{"operation": "replace_record_body", "html": updated}],
                            version, False, reason, resolve_uploads=False)
        return {**result, "body_result": saved, "links_updated": count if saved["stored_equals_sent"] else 0,
                "partial": not saved["stored_equals_sent"], "version": saved["version"],
                "modified_at": saved["modified_at"], "stored_equals_sent": saved["stored_equals_sent"]}
    except Exception as error:
        return {**result, "partial": True, "warning": "Upload replaced. Inspect links and comments. "
                "Do not repeat the upload. " + safe_error_message(error)}
