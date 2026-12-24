"""Shared create-or-reuse checks for the four eLabFTW category/status catalogs."""

import re
from urllib.parse import urlsplit

from .experiment import _read_sdk_json


def _team_rows(read, team_id):
    # The generated Statuslike model drops team, is_current_team and color_fg.
    # A team's catalog may also include public definitions from other teams.
    rows = _read_sdk_json(read(team_id, _preload_content=False))
    if not isinstance(rows, list):
        raise ValueError("Expected a list of team categories or statuses")
    result = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid team category or status")
        if row.get("team", team_id) != team_id or row.get("is_current_team") in (0, "0"):
            continue
        if type(row.get("id")) is not int or row["id"] < 1 or not isinstance(row.get("title"), str):
            raise ValueError("A team category or status is missing a valid ID or title")
        result.append(row)
    return result


def _result(row, created):
    return {
        "id": row["id"],
        "title": row["title"],
        "color": row.get("color"),
        **({"color_fg": row["color_fg"]} if "color_fg" in row else {}),
        "created": created,
    }


def create_definition(client, read, post, name, **colors):
    """Validate before POST, then verify the receipt against this team's catalog."""
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 255:
        raise ValueError("Supply a nonempty name of at most 255 characters")
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        raise ValueError("Use a single-line name without control characters")
    name = name.strip()
    body = {"name": name}
    for key, value in colors.items():
        if not isinstance(value, str) or not re.fullmatch(r"#?[0-9a-fA-F]{6}", value):
            raise ValueError(f"{key} must contain six hexadecimal digits, optionally prefixed by #")
        body[key] = value.lstrip("#").lower()

    team_id = client._get_team_id()
    if type(team_id) is not int or team_id < 1:
        raise ValueError("A positive team ID is required")
    before = _team_rows(read, team_id)
    matches = [row for row in before if row["title"].strip().casefold() == name.casefold()]
    if matches:
        if len(matches) != 1 or matches[0]["title"] != name:
            raise ValueError("A similar or ambiguous name already exists. Inspect the team choices before creating one.")
        return _result(matches[0], False)

    _, status, headers = post(team_id, body=body)
    location = headers.get("Location") or headers.get("location") or ""
    tail = urlsplit(location).path.rstrip("/").rsplit("/", 1)[-1]
    if status != 201 or not re.fullmatch(r"[1-9][0-9]*", tail):
        raise RuntimeError("The server returned no valid creation receipt. Inspect team choices before retrying.")
    new_id = int(tail)
    if any(row["id"] == new_id for row in before):
        raise RuntimeError("The creation receipt reused an existing ID. Inspect team choices before retrying.")
    try:
        after = _team_rows(read, team_id)
    except Exception as exc:
        raise RuntimeError(f"Created ID {new_id}, but verification failed. Inspect team choices before retrying.") from exc
    for row in after:
        if row["id"] == new_id and row["title"] == name:
            return _result(row, True)
    raise RuntimeError(f"Could not verify the new ID {new_id}. Inspect team choices before retrying.")
