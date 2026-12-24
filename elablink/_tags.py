"""Team tag definitions and record memberships through the authenticated SDK."""

import json
import unicodedata
from urllib.parse import urlsplit

from elabapi_python.rest import ApiException

from .exceptions import InvalidTag, safe_error_message


_ENTITY_TYPES = ("experiments", "items", "experiments_templates", "items_types")


def _name(tag):
    # eLabFTW TagParam silently strips backslashes and replaces pipes with spaces.
    if not isinstance(tag, str) or not tag or tag.strip() != tag:
        raise ValueError("Supply the exact, nonempty tag without surrounding whitespace.")
    if any(c in tag for c in ("|", "\\", "\r", "\n", "\0")):
        raise ValueError("Tag names cannot contain pipes, backslashes, line breaks or NUL.")
    return tag


def _tag_id(value):
    if type(value) is not int or value < 1:
        raise ValueError("The tag ID must be a positive integer.")
    return value


def _rows(response, team_id=None):
    # The record endpoint returns tag_id instead of the generated model's id.
    try:
        rows = json.loads(response.data)
    finally:
        response.release_conn()
    if not isinstance(rows, list):
        raise ValueError("Expected an eLabFTW tag list.")
    seen_ids, seen_tags = set(), set()
    result = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid eLabFTW tag entry.")
        tag_id = _tag_id(row.get("tag_id", row.get("id")))
        tag = row.get("tag")
        if not isinstance(tag, str) or not tag or tag in seen_tags or tag_id in seen_ids:
            raise ValueError("Missing or duplicate eLabFTW tag name or ID.")
        if team_id is not None and row.get("team", team_id) != team_id:
            raise ValueError("The tag catalogue belongs to a different team. Check TEAM_ID.")
        seen_ids.add(tag_id)
        seen_tags.add(tag)
        entry = {"id": tag_id, "tag": tag}
        if team_id is not None and type(row.get("item_count")) is int:
            entry["item_count"] = row["item_count"]
        result.append(entry)
    return result


def list_team_tags(client):
    team_id = client._get_team_id()
    if type(team_id) is not int or team_id < 1:
        raise ValueError("A positive team ID is required.")
    return _rows(client.team_tags.read_team_tags(team_id, _preload_content=False), team_id)


def list_record_tags(client, entity_type, record_id):
    return _rows(client.tags.read_tags(entity_type, record_id, _preload_content=False))


def _similarity_key(text):
    # Some database collations equate case, accents and compatibility characters.
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold())
                   if not unicodedata.combining(c))


def _reject_collision(rows, tag, except_id=None):
    # Renaming onto an existing tag in eLabFTW would merge both IDs across the team.
    key = _similarity_key(tag)
    for row in rows:
        if row["id"] != except_id and _similarity_key(row["tag"]) == key:
            raise ValueError(f"Team tag {row['id']} already has an equivalent name. "
                             "Use its exact name or choose a different one.")


def create_tag(client, tag):
    _name(tag)
    rows = client.list_team_tags()
    for row in rows:
        if row["tag"] == tag:
            return dict(row, created=False)
    _reject_collision(rows, tag)
    _, status, headers = client.team_tags.post_team_tag_with_http_info(
        client._get_team_id(), body={"tag": tag}
    )
    # The documented Location can end in zero if another client added it first.
    location = headers.get("Location") or headers.get("location") or ""
    tail = urlsplit(location).path.rstrip("/").rsplit("/", 1)[-1]
    if status != 201 or (location and not (tail.isascii() and tail.isdecimal())):
        raise RuntimeError("Unexpected tag creation receipt. Refresh the team tag list.")
    receipt = int(tail) if location else None
    for row in client.list_team_tags():
        if row["tag"] == tag and receipt in (None, 0, row["id"]):
            return dict(row, created=receipt != 0)
    raise RuntimeError("Could not verify tag creation. Refresh the team tag list.")


def _find(rows, tag_id):
    return next((row for row in rows if row["id"] == tag_id), None)


def rename_tag(client, tag_id, tag, expected_tag):
    _tag_id(tag_id)
    _name(tag)
    rows = client.list_team_tags()
    current = _find(rows, tag_id)
    if current is None:
        raise ValueError(f"Tag {tag_id} is absent from this team.")
    if current["tag"] == tag:
        return dict(current, renamed=False)
    if expected_tag is not None and current["tag"] != _name(expected_tag):
        raise ValueError("The current tag differs from expected_tag. Refresh the team tag list.")
    _reject_collision(rows, tag, except_id=tag_id)
    # eLabFTW 6.1 returns the entire catalogue, while SDK 6.0 expects one Tag.
    response = client.team_tags.patch_team_tag(
        client._get_team_id(), tag_id, body={"action": "updatetag", "tag": tag},
        _preload_content=False,
    )
    response.close()
    response.release_conn()
    saved = _find(client.list_team_tags(), tag_id)
    if saved is None or saved["tag"] != tag:
        raise RuntimeError(f"Could not verify rename of tag {tag_id}. Refresh the team tag list.")
    return dict(saved, previous_tag=current["tag"], renamed=True)


def delete_tag(client, tag_id, expected_tag):
    _tag_id(tag_id)
    _name(expected_tag)
    current = _find(client.list_team_tags(), tag_id)
    if current is None:
        return {"id": tag_id, "tag": None, "deleted": False}
    if current["tag"] != expected_tag:
        raise ValueError("The current tag differs from expected_tag. Refresh the team tag list.")
    client.team_tags.delete_team_tag(client._get_team_id(), tag_id)
    if _find(client.list_team_tags(), tag_id) is not None:
        raise RuntimeError(f"Could not verify deletion of team tag {tag_id}.")
    return dict(current, deleted=True)


def _missing_entity(error):
    # eLabFTW distinguishes missing parents (404) from restricted ones (403).
    # Fail closed on generic 404s from intermediaries or unsupported routes.
    if error.status != 404:
        return False
    try:
        body = json.loads(error.body)
    except (ValueError, TypeError):
        return False
    return isinstance(body, dict) and body.get("code") == 404


def _check_removals(record, ids):
    # In 6.1.2 unreference filters on (tag_id, item_id), omitting item_type.
    # A tag on another entity of the same numeric ID must never be removed.
    for entity_type in _ENTITY_TYPES:
        if entity_type == record.entity_type:
            continue
        try:
            rows = list_record_tags(record.api, entity_type, record.ID)
        except ApiException as error:
            if _missing_entity(error):
                continue
            raise RuntimeError(
                "Cannot rule out a tag on another record or template with this ID. "
                + safe_error_message(error)
            ) from None
        if ids.intersection(row["id"] for row in rows):
            raise ValueError(
                "Another record or template with the same numeric ID uses this tag. "
                "Removal requires an eLabFTW server that scopes detachment by entity type."
            )


def _plan(record, add, remove):
    add = [] if add is None else add
    remove = [] if remove is None else remove
    if not isinstance(add, list) or not isinstance(remove, list) or not (add or remove):
        raise ValueError("Supply a nonempty list of tags to add or remove.")
    names = [_name(tag) for tag in add + remove]
    if len(set(names)) != len(names):
        raise ValueError("Each tag must appear only once across add and remove.")
    catalog = record.available_tags
    for name in names:
        if name not in catalog:
            raise InvalidTag(name, catalog)
    attached = {row["id"]: row["tag"] for row in record.list_tags()}
    plan = []
    for op, tags in (("add", add), ("remove", remove)):
        for tag in tags:
            tag_id = catalog[tag]
            if ((tag_id in attached and attached[tag_id] != tag)
                    or (tag in attached.values() and tag_id not in attached)):
                raise ValueError("The team and record tag IDs disagree. Refresh the record.")
            change = (tag_id in attached) != (op == "add")
            plan.append({"op": op, "id": tag_id, "tag": tag,
                         "status": "pending" if change else "unchanged"})
    ids = {row["id"] for row in plan if row["op"] == "remove" and row["status"] == "pending"}
    if ids:
        _check_removals(record, ids)
    return plan


def _apply(record, operation):
    tag_id, tag = operation["id"], operation["tag"]
    adding = operation["op"] == "add"
    record._cache = None
    if adding:
        # The server accepts tag text on POST and may implicitly create unknown tags.
        if record.available_tags.get(tag) != tag_id:
            raise ValueError("The team tag changed. Refresh the tag list.")
        record.api.tags.post_tag(record.entity_type, record.ID, body={"tag": tag})
    else:
        record.api.tags.patch_tag(
            record.entity_type, record.ID, tag_id, body={"action": "unreference"}
        )
    saved = _find(record.list_tags(), tag_id)
    if (adding and (saved is None or saved["tag"] != tag)) or (not adding and saved is not None):
        raise RuntimeError(f"Could not verify the membership of tag {tag_id}. Refresh the record.")
    operation["status"] = "applied"


def remove_tag(record, tag):
    entry, = _plan(record, [], [tag])
    if entry["status"] == "pending":
        _apply(record, entry)
    return {"id": entry["id"], "tag": tag, "removed": entry["status"] == "applied"}


def update_tags(record, add, remove):
    results = _plan(record, add, remove)
    status = "completed"
    for entry in results:
        if entry["status"] != "pending":
            continue
        if status != "completed":
            entry["status"] = "skipped"
            continue
        try:
            _apply(record, entry)
        except Exception as error:
            entry.update(status="failed", error=safe_error_message(error))
            status = "partial" if any(r["status"] == "applied" for r in results) else "failed"
    return {"status": status, "results": results}
