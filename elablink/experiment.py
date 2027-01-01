# -*- coding: utf-8 -*-
"""Experiment helper for the eLabFTW API.

This module defines :class:`Experiment`, a convenience wrapper around
remote eLabFTW experiments and their attachments, tags, steps, and comments.

@author Thibaut Jacqmin
"""

from __future__ import annotations

from . import _body
from ._body_history import BodyHistory
from .exceptions import (
    InvalidStatus, InvalidCategory, InvalidTag, DeletedExperiment,
    OwnershipTransferError,
)
from .step import Step
from datetime import date, datetime
from html import escape
import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Mapping, Optional
from urllib.parse import urlencode, urlsplit

import elabapi_python as ep

if TYPE_CHECKING:
    from .relationships import LinkGraph


def _read_sdk_json(response):
    """Keep JSON fields missing from the installed SDK's generated models."""
    try:
        return json.loads(response.data)
    finally:
        try:
            response.close()
        finally:
            response.release_conn()


def _read_record_json(getter, record_id: int, **request_options) -> dict[str, Any]:
    """Read one authenticated SDK detail response, keeping the server's JSON fields."""
    record = _read_sdk_json(getter(record_id, _preload_content=False, **request_options))
    if (not isinstance(record, dict) or type(record.get("id")) is not int
            or record["id"] != record_id):
        raise ValueError("The eLabFTW response did not identify the requested record")
    return record


class Experiment(BodyHistory):
    """Represents a remote eLabFTW experiment with convenience helpers."""

    entity_type = "experiments"

    def __init__(
        self,
        api=None,
        ID: int = None,  # use ID instead of id (python built in function)
        *,
        title: str = None,
        category: str | int = None,
        config_path: str | Path | None = None,
    ):
        """Create a record, or open an existing record by ID.

        Args:
            api: Optional shared :class:`Client`. Otherwise read ``config_path``.
            ID: Existing record identifier. Omit to create a new record.
            title: Title for a new record; defaults to "Untitled experiment"
                ("Untitled resource" for resources).
            category: Category name or ID for a new record.
            config_path: Optional configuration override when ``api`` is omitted.
                Otherwise use the root project's configuration setting.

        New records are created immediately on the server. Supplying both ``api``
        and ``ID`` binds a wrapper without fetching; this is also used by Client.
        """
        if ID is not None and (title is not None or category is not None):
            raise ValueError(
                "Use either ID to open a record or title/category to create one"
            )
        load_existing = api is None and ID is not None
        if api is None:
            from .client import Client

            api = Client(config_path)
        entity = None
        if load_existing:
            load = (
                api.load_resource if self.entity_type == "items" else api.load_experiment
            )
            entity = load(ID=ID)
        elif ID is None:
            create = (
                api.create_resource if self.entity_type == "items" else api.create_experiment
            )
            default_title = (
                "Untitled resource" if self.entity_type == "items" else "Untitled experiment"
            )
            entity = create(
                title=default_title if title is None else title, category=category
            )
        if entity is not None:
            ID = entity.ID
        self.api = api
        self.ID = ID
        self._cache: Optional[dict[str, Any]] = (
            entity._cache if entity is not None else None
        )

    def _load(self):
        """Fetch this experiment or resource and refresh its cached fields."""
        if self.ID is None:
            raise DeletedExperiment()
        getter = (
            self.api.items.get_item if self.entity_type == "items"
            else self.api.experiments.get_experiment
        )
        endpoint = getattr(getter, "__self__", None)
        if isinstance(endpoint, (ep.ExperimentsApi, ep.ItemsApi)):
            data = self._read_sdk_record(getter, endpoint.api_client)
        else:
            data = getter(self.ID).to_dict()
        self._cache = data
        return self._cache

    def _read_sdk_record(self, getter, api_client) -> dict[str, Any]:
        # SDK 6.0.1 drops Entity.team and dynamic metadata keys while decoding.
        # Parse the single response, preserving SDK normalization for other fields.
        record = _read_record_json(getter, self.ID)
        metadata = record.pop("metadata", None)
        model = api_client.deserialize(SimpleNamespace(data=json.dumps(record)), "Entity")
        data = model.to_dict()
        data.update(metadata=metadata, team=record.get("team"), userid=record.get("userid"))
        return data

    def refresh(self) -> dict[str, Any]:
        """Refresh and return the cached experiment data."""
        return self._load()

    def _sync(self, updates: dict):
        """Patch experiment attributes on the server and refresh cache."""
        self.api.experiments.patch_experiment(id=self.ID, body=updates)
        self._load()

    @staticmethod
    def _validate_ownership_id(value: int, name: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"{name} must be a positive integer user/team ID")
        return value

    def transfer_ownership(self, user_id: int, *, team_id: int | None = None) -> None:
        """Transfer to an existing user and verify owner/team with a fresh read.

        The destination defaults to the client's current team. The server
        enforces account membership and permission to transfer. Populate the
        record first: transferring may remove your read or write access.
        A successful PATCH followed by a failed read raises
        OwnershipTransferError; inspect the record before retrying.
        """
        if self.ID is None:
            raise DeletedExperiment()
        user_id = self._validate_ownership_id(user_id, "user_id")
        team_id = self._validate_ownership_id(
            self.api._get_team_id() if team_id is None else team_id, "team_id"
        )
        patch = (
            self.api.items.patch_item if self.entity_type == "items"
            else self.api.experiments.patch_experiment
        )
        try:
            patch(
                id=self.ID,
                body={"action": "updateowner", "userid": user_id, "team": team_id},
            )
        finally:
            # Even a failed request can have reached the server. Do not retain
            # cached ownership after an attempted transfer or retry it blindly.
            self._cache = None
        expected = {"id": self.ID, "userid": user_id, "team": team_id}
        try:
            data = self._load()
        except Exception as exc:
            self._cache = None
            raise OwnershipTransferError(
                self.entity_type, self.ID,
                "The server accepted the ownership transfer, but it could not "
                "be verified. Read access may have changed. Inspect this ID "
                "before retrying.",
            ) from exc
        if any(
            type(data.get(key)) is not int or data[key] != value
            for key, value in expected.items()
        ):
            self._cache = None
            raise OwnershipTransferError(
                self.entity_type, self.ID,
                "The server did not confirm the record ID, owner and team. "
                "Inspect this ID before retrying.",
            )

    @property
    def owner_id(self) -> int | None:
        """User ID of the owner; call refresh() to reload external changes."""
        return self._data.get("userid")

    def _category_values(self) -> dict[str, int]:
        return self.api.category_dict

    def _status_values(self) -> dict[str, int]:
        return self.api.status_dict

    def add_file(self, file_path: str, comment: str = "Uploaded via API"):
        """Attach a file to the experiment via a simple upload."""
        self.api.uploads.post_upload(
            self.entity_type, self.ID, file=file_path, comment=comment
        )
        self._load()

    def upload_file(
        self,
        file_path: str,
        comment: str = "Uploaded via API",
        *,
        replace_if_exists: bool = True,
        use_hash: bool = True,
        use_filesize_fallback: bool = False,
    ) -> None:
        """
        Unified user-facing upload method.

        Default behavior is idempotent: create if missing, replace if existing,
        and avoid transfer when content is unchanged.
        """
        if replace_if_exists:
            self.upsert_file(
                file_path=file_path,
                comment=comment,
                use_hash=use_hash,
                use_filesize_fallback=use_filesize_fallback,
            )
            return
        self.add_file(file_path=file_path, comment=comment)

    @staticmethod
    def _sha256_file(path: str, chunk_size: int = 1024 * 1024) -> str:
        """Streamed sha256 to avoid loading big files in memory."""
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(chunk_size), b""):
                h.update(chunk)
        return h.hexdigest()

    @staticmethod
    def _get_attr(obj: Any, name: str, default: Any = None) -> Any:
        """Support both OpenAPI model objects (attrs) and dicts (keys)."""
        if hasattr(obj, name):
            return getattr(obj, name)
        if isinstance(obj, dict):
            return obj.get(name, default)
        return default

    @staticmethod
    def _resolve_name_from_dict(
        values: dict[str, int], target_id: Any
    ) -> Optional[str]:
        """Resolve an ID to its name using a {name: id} mapping."""
        if target_id is None:
            return None
        try:
            target = int(target_id)
        except (TypeError, ValueError):
            return None
        for name, value in values.items():
            try:
                if int(value) == target:
                    return name
            except (TypeError, ValueError):
                continue
        return None

    @staticmethod
    def _resolve_existing_id(
        selection: str | int,
        values: dict[str, int],
        invalid_exc,
    ) -> int:
        """Resolve a name or ID to a valid ID or raise."""
        if isinstance(selection, int) and not isinstance(selection, bool):
            if selection in (int(value) for value in values.values()):
                return selection
            raise invalid_exc(str(selection), values)
        if not isinstance(selection, str):
            raise invalid_exc(str(selection), values)
        selected_id = values.get(selection)
        if selected_id is None:
            folded = str(selection).casefold()
            selected_id = next(
                (value for name, value in values.items() if name.casefold() == folded),
                None,
            )
        if selected_id is None:
            try:
                numeric_id = int(selection)
            except ValueError:
                numeric_id = None
            if numeric_id is not None and numeric_id in (
                int(value) for value in values.values()
            ):
                return numeric_id
            raise invalid_exc(selection, values)
        return int(selected_id)

    def _select_existing_upload(self, uploads: Any, real_name: str) -> Optional[Any]:
        """
        Pick the 'best' matching upload among duplicates:
        - match by real_name
        - if created_at exists, take the newest
        - else take the first match
        """
        matches = []
        for u in uploads or []:
            if self._get_attr(u, "real_name") == real_name:
                matches.append(u)
        if not matches:
            return None

        def key(u: Any) -> str:
            return self._get_attr(u, "created_at", "") or ""

        matches.sort(key=key, reverse=True)
        return matches[0]

    def upsert_file(
        self,
        file_path: str,
        comment: str = "Uploaded via API",
        *,
        use_hash: bool = True,
        use_filesize_fallback: bool = False,
    ) -> None:
        """
        Idempotent attachment:
        - If an upload with the same real_name exists and has same content -> do nothing (0 transfer)
        - Else replace existing upload (no duplication), or create if none exists.

        Notes:
        - Best case: server returns hash+hash_algorithm -> we can skip upload when identical.
        - If your server doesn't return hash, you may enable use_filesize_fallback (less safe).
        """
        file_path = str(file_path)
        real_name = Path(file_path).name
        local_size = Path(file_path).stat().st_size

        try:
            uploads = self.get_files()
        except Exception:
            uploads = None

        existing = self._select_existing_upload(uploads, real_name)
        if existing is None:
            # First time: create
            self.api.uploads.post_upload(
                self.entity_type, self.ID, file=file_path, comment=comment
            )
            self._load()
            return

        existing_id = self._get_attr(existing, "id")
        server_hash = self._get_attr(existing, "hash")
        server_alg = (self._get_attr(existing, "hash_algorithm") or "").lower()
        server_size = self._get_attr(existing, "filesize")

        # Skip upload if identical
        if use_hash and server_hash and ("sha256" in server_alg or server_alg == ""):
            local_hash = self._sha256_file(file_path)
            if str(server_hash).lower() == local_hash.lower():
                return  # identical -> 0 transfer
        elif use_filesize_fallback and server_size is not None:
            # Optional: can avoid transfers when server doesn't expose hash,
            # but may miss changes with identical size.
            try:
                if int(server_size) == int(local_size):
                    return
            except Exception:
                pass

        # Replace existing upload (no duplication)
        if existing_id is None:
            # Worst case fallback: create new
            self.api.uploads.post_upload(
                self.entity_type, self.ID, file=file_path, comment=comment
            )
            self._load()
            return

        self.api.replace_upload(
            self.entity_type,
            self.ID,
            int(existing_id),
            file_path=file_path,
            comment=comment,
        )
        self._load()

    def get_files(self):
        """Return the raw uploads list for this experiment."""
        return self.api.uploads.read_uploads(self.entity_type, self.ID)

    def list_files(self) -> list[dict[str, Any]]:
        """Return normalized metadata for all experiment uploads."""
        files = []
        for upload in self.get_files() or []:
            upload_id = self._get_attr(upload, "id")
            real_name = self._get_attr(upload, "real_name")
            display_name = self._get_attr(upload, "name", real_name)
            files.append(
                {
                    "id": upload_id,
                    "name": display_name,
                    "real_name": real_name,
                    "filesize": self._get_attr(upload, "filesize"),
                    "hash": self._get_attr(upload, "hash"),
                    "hash_algorithm": self._get_attr(upload, "hash_algorithm"),
                    "created_at": self._get_attr(upload, "created_at"),
                    "long_name": self._get_attr(upload, "long_name"),
                    "storage": self._get_attr(upload, "storage"),
                    "comment": self._get_attr(upload, "comment"),
                    "raw": upload,
                }
            )
        return files

    def get_file(self, filename: str) -> Optional[dict[str, Any]]:
        """Find one attachment by file name (matches real_name or display name)."""
        for upload in self.list_files():
            if filename in {upload.get("name"), upload.get("real_name")}:
                return upload
        return None

    def download_file(self, file_id: int, destination: str | Path) -> Path:
        """Stream one upload to a local path, publishing only a complete file."""
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(prefix=".elablink-", suffix=".part", dir=destination.parent)
        temporary = Path(name)
        response = None
        complete = False
        try:
            with os.fdopen(descriptor, "wb") as output:
                response = self.api.uploads.read_upload(
                    self.entity_type, self.ID, int(file_id), format="binary", _preload_content=False,
                )
                headers = response.headers
                encoded = str(headers.get("Content-Encoding") or "identity").lower() != "identity"
                try:
                    length = int(headers["Content-Length"]) if not encoded else None
                except (KeyError, ValueError, TypeError):
                    length = None
                done = 0
                while True:
                    block = response.read(1024 * 1024, decode_content=True)
                    if not block:
                        break
                    output.write(block)
                    done += len(block)
                if length is not None and length >= 0 and done != length:
                    raise OSError(f"Incomplete download; expected {length} bytes, received {done}.")
                complete = True
            os.replace(temporary, destination)
            return destination
        finally:
            try:
                if response is not None:
                    try:
                        if not complete:
                            response.close()
                    finally:
                        response.release_conn()
            finally:
                temporary.unlink(missing_ok=True)

    def browse_files(self, folder: str | Path | None = None):
        """Open the Attachment Browser without blocking Python.

        Returns the browser process; transfers run independently of notebook
        cells and acquisitions.
        """
        from .attachment_browser import browse_files

        return browse_files(self, folder=folder)

    def browse_relationships(self, folder: str | Path | None = None):
        """Open this record's relationship diagram in the attachment browser."""
        from .attachment_browser import browse_files

        return browse_files(self, folder=folder, relationships=True)

    def add_step(self, text: str, *, checked: bool = False) -> Step:
        """Append a step, optionally check its box, and return that exact step."""
        if not isinstance(checked, bool):
            raise TypeError("checked must be True or False")
        text = self._validate_step_text(text)
        step_id = self._post_step(text)
        self._load()
        step = self.steps_by_id.get(step_id)
        if step is None or step.text != text:
            raise RuntimeError(f"Could not verify newly created step {step_id}. Refresh before retrying.")
        if checked and not step.status:
            step.status = True
        return step

    @staticmethod
    def _validate_step_text(text: str, *, editing: bool = False) -> str:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Step text must be a nonempty string")
        # Match eLabFTW's single-line filter. Edits silently strip pipe characters.
        text = text.strip().replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
        if editing and "|" in text:
            raise ValueError("eLabFTW removes '|' from edited steps. Replace it before updating.")
        if len(text.encode("utf-8")) > 65535:
            raise ValueError("Step text exceeds eLabFTW's 65535-byte UTF-8 limit")
        return text

    def _post_step(self, text: str) -> int:
        """POST validated text, returning the receipt before any follow-up request."""
        _, _, headers = self.api.steps.post_step_with_http_info(
            self.entity_type, self.ID, body={"body": text}
        )
        location = headers.get("Location") or headers.get("location")
        if not location:
            raise RuntimeError(
                "The server created a step but returned no Location header"
            )
        path = urlsplit(location).path.strip("/").split("/")
        if path[:-1] not in ([], ["steps"]) and path[-4:-1] != [self.entity_type, str(self.ID), "steps"]:
            raise RuntimeError("The step creation receipt points to a different record")
        tail = path[-1]
        if not tail.isascii() or not tail.isdecimal() or int(tail) < 1:
            raise RuntimeError("The server created a step but returned no valid step ID")
        return int(tail)

    def _step_rows(self) -> list[dict]:
        """Read current membership and order, including group IDs omitted by SDK 6.0."""
        if isinstance(self.api.steps, ep.StepsApi):
            rows = _read_sdk_json(
                self.api.steps.read_steps(self.entity_type, self.ID, _preload_content=False)
            )
        else:
            rows = self.api.steps.read_steps(self.entity_type, self.ID)
        if not isinstance(rows, list):
            raise ValueError("Expected an eLabFTW list of steps")
        seen = set()
        for row in rows:
            if not isinstance(row, dict) or row.get("item_id", self.ID) != self.ID:
                raise ValueError("The server returned a step for another record")
            step_id = row.get("id")
            if type(step_id) is not int or step_id < 1 or step_id in seen:
                raise ValueError("The server returned an invalid or duplicate step ID")
            if not isinstance(row.get("body"), str) or row.get("finished") not in (0, 1, "0", "1"):
                raise ValueError(f"Missing or invalid text or status for step {step_id}")
            group_id = row.get("group_id")
            if group_id is not None and (type(group_id) is not int or group_id < 1):
                raise ValueError(f"Invalid group ID for step {step_id}")
            seen.add(step_id)
        if self._cache is not None:
            # Bulk validation simulates inserts and deletions on the returned list.
            self._cache["steps"] = rows.copy()
        return rows

    def _find_step_row(self, step_id: int) -> dict | None:
        if type(step_id) is not int or step_id < 1:
            raise ValueError("Step ID must be a positive integer")
        return next((row for row in self._step_rows() if row["id"] == step_id), None)

    def update_step(
        self, step_id: int, *, text: str | None = None, checked: bool | None = None
    ) -> Step:
        """Edit a member step in place. Omitted text and checkbox state are preserved."""
        if text is None and checked is None:
            raise ValueError("Supply text, checked, or both for a step update")
        if checked is not None and type(checked) is not bool:
            raise TypeError("checked must be True or False")
        if text is not None:
            text = self._validate_step_text(text, editing=True)
        row = self._find_step_row(step_id)
        if row is None:
            raise KeyError(f"Step {step_id} does not belong to {self.entity_type}/{self.ID}")
        if text is not None and row["body"] != text:
            if row.get("is_immutable") in (1, "1"):
                raise ValueError(f"Cannot edit immutable step {step_id}")
            self.api.steps.patch_step(self.entity_type, self.ID, step_id, body={"body": text})
            saved = self._find_step_row(step_id)
            if (saved is None or saved["body"] != text
                    or saved.get("ordering") != row.get("ordering")
                    or saved.get("group_id") != row.get("group_id")
                    or self._step_status(saved) != self._step_status(row)):
                raise RuntimeError(f"Could not verify the edit to step {step_id}. Refresh before retrying.")
            row = saved
        if checked is None:
            return self._step(row)
        step = self._update_step(row, checked)
        if step.text != row["body"]:
            raise RuntimeError(f"Step {step_id} changed during the checkbox update. Refresh before retrying.")
        return step

    def delete_step(self, step_id: int) -> Step | None:
        """Delete a member step and return its previous values, or None if absent."""
        row = self._find_step_row(step_id)
        if row is None:
            return None
        if row.get("is_immutable") in (1, "1"):
            raise ValueError(f"Cannot delete immutable step {step_id}")
        try:
            self.api.steps.delete_step(self.entity_type, self.ID, step_id)
        except ep.rest.ApiException as exc:
            # A concurrent deletion is harmless only if this record is still readable.
            if exc.status == 404 and self._find_step_row(step_id) is None:
                return None
            raise
        if self._find_step_row(step_id) is not None:
            raise RuntimeError(f"Could not verify deletion of step {step_id}. Refresh before retrying.")
        return self._step(row)

    def _require_step_ordering(self) -> None:
        """Check support when a bulk plan is reordering only newly created steps."""
        info = _read_sdk_json(ep.InfoApi(self.api.api_client).get_info(_preload_content=False))
        if int(info.get("elabftw_version_int") or 0) < 60100:
            raise NotImplementedError("Native step reordering requires eLabFTW 6.1 or later.")

    @staticmethod
    def _validate_step_order(rows: list[dict], step_ids: list[int]) -> None:
        if not isinstance(step_ids, list) or any(type(i) is not int or i < 1 for i in step_ids):
            raise ValueError("step_ids must be an ordered list of positive integer step IDs")
        by_id = {row["id"]: row for row in rows}
        if len(step_ids) != len(rows) or set(step_ids) != by_id.keys():
            raise ValueError("Supply every step ID on this record exactly once")
        if step_ids == list(by_id):
            return
        if any("group_id" not in row for row in rows):
            raise NotImplementedError("Native step reordering requires eLabFTW 6.1 or later.")
        for current, step_id in zip(rows, step_ids):
            if current["group_id"] != by_id[step_id]["group_id"]:
                raise ValueError("Reorder steps within each group. Preserve the existing group order.")
            if current["id"] != step_id and current.get("is_immutable") in (1, "1"):
                raise ValueError(f"Cannot move immutable step {current['id']}")

    def reorder_steps(self, step_ids: list[int]) -> list[Step]:
        """Apply a full permutation of step IDs within their existing eLabFTW groups."""
        rows = self._step_rows()
        self._validate_step_order(rows, step_ids)
        by_id = {row["id"]: row for row in rows}
        if step_ids == list(by_id):
            return [self._step(row) for row in rows]
        grouped = {}
        changed = set()
        for current, step_id in zip(rows, step_ids):
            group_id = current["group_id"]
            grouped.setdefault(group_id, []).append(step_id)
            if current["id"] != step_id:
                changed.add(group_id)
        # SDK 6.0 has no collection PATCH. Use its authenticated transport.
        self.api.api_client.call_api(
            "/{entity_type}/{id}/steps", "PATCH",
            path_params={"entity_type": self.entity_type, "id": self.ID},
            header_params={"Accept": "application/json", "Content-Type": "application/json"},
            body={"grouped_ordering": [
                {"group_id": group_id, "step_ids": ids}
                for group_id, ids in grouped.items() if group_id in changed
            ]},
            auth_settings=["token"],
            _return_http_data_only=True,
        )
        saved = self._step_rows()
        if [row["id"] for row in saved] != step_ids or any(
            row.get(field) != by_id[row["id"]].get(field)
            for row in saved for field in ("group_id", "body", "finished")
        ):
            raise RuntimeError("Could not verify step order and content. Refresh before retrying.")
        return [self._step(row) for row in saved]

    def _read_steps(self) -> list[Any]:
        rows = list(self.api.steps.read_steps(self.entity_type, self.ID) or [])
        if self._cache is not None:
            self._cache["steps"] = rows
        return rows

    @staticmethod
    def _step_status(row: Any) -> bool:
        value = Experiment._get_attr(row, "finished", 0)
        if isinstance(value, str):
            return value.lower() in ("1", "true")
        return value in (True, 1)

    def _step(self, row: Any) -> Step:
        return Step(
            int(self._get_attr(row, "id")),
            self._get_attr(row, "body", ""),
            self._step_status(row),
            self._set_step_status,
        )

    def _update_step(self, row: Any, checked: bool) -> Step:
        step_id = int(self._get_attr(row, "id"))
        if self._step_status(row) != checked:
            self.api.steps.patch_step(
                self.entity_type,
                self.ID,
                step_id,
                body={"action": "finish"},
            )
            self._load()
            confirmed = self.steps_by_id.get(step_id)
            if confirmed is None:
                raise KeyError(f"Step {step_id} disappeared while updating its checkbox")
            if confirmed.status != checked:
                state = "checked" if confirmed.status else "unchecked"
                raise RuntimeError(
                    f"Could not confirm the checkbox update for step {step_id}: "
                    f"it is currently {state}. It may have changed concurrently; "
                    "refresh before trying again."
                )
            return confirmed
        return self._step(row)

    def _set_step_status(self, step_id: int, checked: bool) -> Step:
        return self.check_step(step_id, checked=checked)

    def check_step(
        self,
        text: str | int,
        *,
        checked: bool = True,
        occurrence: int | None = None,
    ) -> Step:
        """Set an existing step's checkbox, without creating or blindly toggling it.

        Use exact text or a stable step ID. Repeated labels require an explicit
        zero-based ``occurrence`` or an ID, so another step is never chosen silently.
        """
        if not isinstance(checked, bool):
            raise TypeError("checked must be True or False")
        if isinstance(text, bool) or not isinstance(text, (str, int)):
            raise TypeError("Use the exact step text or its integer ID")
        if occurrence is not None and (
            isinstance(occurrence, bool)
            or not isinstance(occurrence, int)
            or occurrence < 0
        ):
            raise ValueError("occurrence must be a nonnegative integer")
        if isinstance(text, int) and occurrence is not None:
            raise ValueError("occurrence applies to step text, not an ID")
        field = "id" if isinstance(text, int) else "body"
        matches = [
            row for row in self._read_steps() if self._get_attr(row, field) == text
        ]
        if not matches:
            raise KeyError(f"No step matches {text!r}")
        if occurrence is None and len(matches) > 1:
            raise ValueError(f"Several steps match {text!r}; specify an occurrence or ID")
        index = 0 if occurrence is None else occurrence
        if index >= len(matches):
            raise IndexError(f"Step {text!r} has no occurrence {index}")
        return self._update_step(matches[index], checked)

    def bulk_update_steps(self, operations: list[dict], *, request_id: str) -> dict:
        """Validate and apply an ordered batch. Reuse its request ID and payload on retry."""
        from ._step_batch import bulk_update_steps

        return bulk_update_steps(self, operations, request_id)

    def add_comment(self, text: str):
        """Append a comment to the experiment."""
        self.api.comments.post_entity_comments(
            self.entity_type, self.ID, body={"comment": text}
        )
        self._load()

    def add_tag(self, tag: str):
        """Attach an existing team tag; reject unknown names without creating tags."""
        available = self.available_tags
        if not isinstance(tag, str) or tag not in available:
            raise InvalidTag(str(tag), available)
        self.api.tags.post_tag(self.entity_type, self.ID, body={"tag": tag})
        self._load()

    def list_tags(self) -> list[dict]:
        """Read the current record's tag IDs and names directly from eLabFTW."""
        from ._tags import list_record_tags

        return list_record_tags(self.api, self.entity_type, self.ID)

    def remove_tag(self, tag: str) -> dict:
        """Detach one existing team tag by exact name and keep the shared definition."""
        from ._tags import remove_tag

        return remove_tag(self, tag)

    def update_tags(
        self, *, add: list[str] | None = None, remove: list[str] | None = None
    ) -> dict:
        """Validate all tag changes, preserve other tags and report each result."""
        from ._tags import update_tags

        return update_tags(self, add, remove)

    def has_tag(self, tag_name: str) -> bool:
        """Return True if a tag is present on the experiment."""
        return tag_name in self.tags

    @property
    def _data(self):
        """Internal cached experiment payload."""
        if self._cache is None:
            return self._load()
        return self._cache

    @property
    def title(self):
        """Experiment title (server-backed)."""
        return self._data.get("title")

    @title.setter
    def title(self, value: str):
        self._sync({"title": value})

    @property
    def category(self):
        """Experiment category name or ID (server-backed)."""
        category_title = self._data.get("category_title")
        if category_title:
            return category_title
        category_id = self._data.get("category")
        if category_id in (None, 0, "0"):
            return None
        try:
            resolved = self._resolve_name_from_dict(
                self._category_values(), category_id
            )
        except Exception:
            resolved = None
        if resolved:
            return resolved
        return str(category_id)

    @category.setter
    def category(self, category_name: str | int):
        category_id = self._resolve_existing_id(
            category_name,
            self._category_values(),
            InvalidCategory,
        )
        self._sync({"category": category_id})

    def _clear_choice(self, field: str) -> bool:
        """Clear one classification without modifying its shared team definition."""
        current = self._load()
        if field not in current:
            raise RuntimeError(f"The record did not include its {field}. No change was made.")
        if current[field] in (None, 0, "0"):
            return False
        # eLabFTW v2 converts zero to NULL for category and status.
        self._sync({field: 0})
        if field not in self._data or self._data[field] not in (None, 0, "0"):
            raise RuntimeError(f"Unable to verify that the record's {field} was cleared. Refresh before retrying.")
        return True

    def clear_category(self) -> bool:
        """Remove the record's category. Return False if already uncategorized."""
        return self._clear_choice("category")

    @property
    def available_tags(self) -> dict[str, int]:
        """Available team tag names and IDs, distinct from this record's tags."""
        return dict(self.api.tag_dict)

    @property
    def tags(self):
        """Experiment tags as a list of strings."""
        tags = self._data.get("tags")
        if isinstance(tags, str):
            names = [value for value in tags.split("|") if value]
            if names:
                return names

        tags_api = getattr(self.api, "tags", None)
        if tags_api is None or not hasattr(tags_api, "read_tags"):
            return []
        try:
            remote_tags = tags_api.read_tags(self.entity_type, self.ID)
        except Exception:
            return []
        names = []
        for tag in remote_tags or []:
            name = self._get_attr(tag, "tag")
            if name:
                names.append(name)
        return names

    @property
    def steps_by_id(self) -> dict[int, Step]:
        """Steps keyed by stable ID, including repeated step texts."""
        rows = self._data.get("steps")
        if rows is None:
            rows = self._read_steps()
        return {
            int(self._get_attr(row, "id")): self._step(row)
            for row in rows
            if self._get_attr(row, "body") is not None
        }

    @property
    def steps(self):
        """Steps keyed by exact text; edit a checkbox with ``steps[text].status``.

        Dictionary reads use cached steps when available. Call ``refresh()`` to
        reload external edits. Duplicate labels are rejected, not overwritten;
        ``steps_by_id`` and ``check_step(text, occurrence=...)`` still work.
        """
        result = {}
        for step in self.steps_by_id.values():
            text = step.text
            if text in result:
                raise ValueError(
                    f"Several steps match {text!r}; "
                    "use steps_by_id or check_step with an ID or occurrence"
                )
            result[text] = step
        return result

    @property
    def categories(self) -> dict[str, int]:
        """Available category names and IDs, suitable for ``category = categories[name]``."""
        return dict(self._category_values())

    @property
    def statuses(self) -> dict[str, int]:
        """Available status names and IDs, suitable for ``status = statuses[name]``."""
        return dict(self._status_values())

    @property
    def comments(self):
        """Experiment comments as a list of strings."""
        comments = self._data.get("comments")
        if comments is not None:
            return [
                self._get_attr(data, "comment")
                for data in comments
                if self._get_attr(data, "comment") is not None
            ]
        comments_api = getattr(self.api, "comments", None)
        if comments_api is None or not hasattr(comments_api, "read_entity_comments"):
            return []
        try:
            remote_comments = comments_api.read_entity_comments(
                self.entity_type, self.ID
            )
        except Exception:
            return []
        return [
            self._get_attr(data, "comment")
            for data in remote_comments or []
            if self._get_attr(data, "comment") is not None
        ]

    @property
    def main_text(self):
        """Main body text of the experiment."""
        return self._data.get("body", "")

    @main_text.setter
    def main_text(self, value: str):
        self._sync({"body": value})

    @property
    def body(self):
        """Alias for :attr:`main_text`."""
        return self.main_text

    @body.setter
    def body(self, value: str):
        self.main_text = value

    def body_outline(
        self, *, section_id=None, depth=None, types=None, text_chars=140,
        offset=0, limit=None, expected_version=None,
    ) -> dict:
        """List blocks in source order. Depth zero selects only the subtree root."""
        return _body.outline(self, section_id, depth, types, text_chars, offset, limit, expected_version)

    def get_body_block(
        self, block_id: str, *, expected_version: str, fields=None, offset=0, limit=None,
    ) -> dict:
        """Read selected fields of one block. HTML tables include raw cells_html."""
        return _body.read(self, block_id, expected_version, fields, offset, limit)

    def find_in_record_body(
        self, query: str, *, regex=False, section_id=None, offset=0, limit=50, expected_version=None,
    ) -> dict:
        """Return block IDs and excerpts matching a literal phrase or a time-limited regex."""
        return _body.find(self, query, regex, section_id, offset, limit, expected_version)

    def apply_record_edits(self, edits: list[dict], *, expected_version: str,
                           preview=False, reason=None, confirm=None) -> dict:
        """Plan up to 50 operations against one outline and save the resulting body once."""
        return _body.apply(self, edits, expected_version, preview, reason, confirm=confirm)

    def check_record_links(self, *, offset=0, limit=50) -> dict:
        """Report missing, unreferenced and duplicate uploads without following URLs."""
        from ._body_links import Uploads

        data = self.refresh()
        raw, fmt, version = _body._snapshot(self, data)
        if fmt != "html":
            raise ValueError("Attachment link inspection currently requires HTML.")
        return {"version": version, **Uploads(self, data).audit(raw, offset, limit)}

    def replace_attachment_and_links(
        self, upload_id: int, path, *, expected_version: str, preview=False, reason=None, confirm=None,
    ) -> dict:
        """Replace an upload and repair its HTML links, reporting any partial success."""
        from ._body_links import replace_file

        source = Path(path)
        if not source.is_file():
            raise FileNotFoundError(source)
        return replace_file(self, upload_id, source, expected_version=expected_version,
                            preview=preview, reason=reason, confirm=confirm)

    def replace_section(
        self,
        section_id: str, html: str | None = None, *, markdown: str | None = None,
        include_subsections: bool = False, expected_version: str, preview: bool = False,
        reason: str | None = None,
    ) -> dict:
        """Replace an introduction, preserving the title and optionally subsections."""
        return _body.edit(
            self, "replace_section", section_id, expected_version, preview, reason=reason,
            html=html, markdown=markdown, include_subsections=include_subsections,
        )

    def insert_section(
        self,
        block_id: str, title: str, html: str | None = None, *, markdown: str | None = None,
        level: int = 2, accordion: bool = False, position: str = "after", expected_version: str,
        preview: bool = False, reason: str | None = None,
    ) -> dict:
        """Insert a heading and content. HTML supports a collapsible accordion."""
        return _body.edit(
            self, "insert_section", block_id, expected_version, preview, reason=reason,
            title=title, html=html, markdown=markdown, level=level, accordion=accordion,
            position=position,
        )

    def rename_heading(
        self,
        section_id: str, text: str, *, expected_version: str, preview: bool = False,
        reason: str | None = None,
    ) -> dict:
        """Rename an ordinary heading or an accordion summary."""
        return _body.edit(
            self, "rename_heading", section_id, expected_version, preview, reason=reason,
            text=text,
        )

    def replace_text(
        self,
        block_id: str, old: str, new: str, *, expected_version: str, preview: bool = False,
        reason: str | None = None,
    ) -> dict:
        """Replace one exact, unique visible phrase without crossing markup."""
        return _body.edit(
            self, "replace_text", block_id, expected_version, preview, reason=reason,
            old=old, new=new,
        )

    def replace_paragraph(
        self,
        paragraph_id: str, html: str | None = None, *, markdown: str | None = None,
        expected_version: str, preview: bool = False, reason: str | None = None,
    ) -> dict:
        """Replace paragraph contents without changing its outer attributes."""
        return _body.edit(
            self, "replace_paragraph", paragraph_id, expected_version, preview, reason=reason,
            html=html, markdown=markdown,
        )

    def insert_paragraph(
        self,
        block_id: str, text: str | None = None, *, html: str | None = None, position: str = "after",
        expected_version: str, preview: bool = False, reason: str | None = None,
    ) -> dict:
        """Insert either literal text or inline HTML as a new paragraph."""
        return _body.edit(
            self, "insert_paragraph", block_id, expected_version, preview, reason=reason,
            text=text, html=html, position=position,
        )

    def delete_body_block(
        self,
        block_id: str, *, expected_version: str, preview: bool = False, reason: str | None = None,
    ) -> dict:
        """Remove a block, including all descendants of a section."""
        return _body.edit(
            self, "delete_body_block", block_id, expected_version, preview, reason=reason,
        )

    def update_table_cell(
        self,
        table_id: str, row: int, column: int, text: str | None = None, *, html: str | None = None,
        expected_version: str, preview: bool = False, reason: str | None = None,
    ) -> dict:
        """Edit a one-based cell, including header rows. Supply text or inline HTML."""
        return _body.edit(
            self, "update_table_cell", table_id, expected_version, preview, reason=reason,
            row=row, column=column, text=text, html=html,
        )

    def add_table_row(
        self,
        table_id: str, values: list[str] | None = None, *, values_html: list[str] | None = None,
        expected_version: str, preview: bool = False, reason: str | None = None,
    ) -> dict:
        """Append one row of plain strings or HTML fragments, inheriting row styling."""
        return _body.edit(
            self, "add_table_row", table_id, expected_version, preview, reason=reason,
            values=values, values_html=values_html,
        )

    def insert_table_row(
        self,
        table_id: str, index: int, values: list[str] | None = None, *,
        values_html: list[str] | None = None, expected_version: str, preview: bool = False,
        reason: str | None = None,
    ) -> dict:
        """Insert a row at a one-based index. Pass values or values_html."""
        return _body.edit(
            self, "insert_table_row", table_id, expected_version, preview, reason=reason,
            index=index, values=values, values_html=values_html,
        )

    def delete_table_row(
        self,
        table_id: str, index: int, *, expected_version: str, preview: bool = False,
        reason: str | None = None,
    ) -> dict:
        """Delete one row of a simple HTML table by one-based index."""
        return _body.edit(
            self, "delete_table_row", table_id, expected_version, preview, reason=reason,
            index=index,
        )

    def replace_table(
        self,
        table_id: str, html: str, *, expected_version: str, preview: bool = False,
        reason: str | None = None,
    ) -> dict:
        """Replace an entire table with complete table markup."""
        return _body.edit(
            self, "replace_table", table_id, expected_version, preview, reason=reason,
            html=html,
        )

    def replace_list(
        self,
        list_id: str, html: str, *, expected_version: str, preview: bool = False,
        reason: str | None = None,
    ) -> dict:
        """Replace a list with a complete ordered or unordered list."""
        return _body.edit(
            self, "replace_list", list_id, expected_version, preview, reason=reason,
            html=html,
        )

    def insert_list_item(
        self,
        list_id: str, index: int, text: str | None = None, *, html: str | None = None,
        expected_version: str, preview: bool = False, reason: str | None = None,
    ) -> dict:
        """Insert an item at a one-based position, retaining the surrounding list."""
        return _body.edit(
            self, "insert_list_item", list_id, expected_version, preview, reason=reason,
            index=index, text=text, html=html,
        )

    def replace_list_item(
        self,
        item_id: str, text: str | None = None, *, html: str | None = None, expected_version: str,
        preview: bool = False, reason: str | None = None,
    ) -> dict:
        """Set an item's inner content without removing child lists."""
        return _body.edit(
            self, "replace_list_item", item_id, expected_version, preview, reason=reason,
            text=text, html=html,
        )

    def delete_list_item(
        self,
        item_id: str, *, expected_version: str, preview: bool = False, reason: str | None = None,
    ) -> dict:
        """Delete an item and its nested content."""
        return _body.edit(
            self, "delete_list_item", item_id, expected_version, preview, reason=reason,
        )

    def insert_block(
        self,
        block_id: str, html: str, *, position: str = "after", expected_version: str,
        preview: bool = False, reason: str | None = None,
    ) -> dict:
        """Insert an HTML fragment at a block boundary or at 'end'."""
        return _body.edit(
            self, "insert_block", block_id, expected_version, preview, reason=reason,
            html=html, position=position,
        )

    def insert_image(
        self,
        block_id: str, upload_id: int, *, width: int = 400, alt: str | None = None,
        caption_html: str | None = None, position: str = "after", expected_version: str,
        preview: bool = False, reason: str | None = None,
    ) -> dict:
        """Insert an image from this record, optionally with a linked HTML caption."""
        return _body.edit(
            self, "insert_image", block_id, expected_version, preview, reason=reason,
            upload_id=upload_id, width=width, alt=alt, caption_html=caption_html, position=position,
        )

    def move_block(
        self,
        block_id: str, target_block_id: str, *, position: str = "after", expected_version: str,
        preview: bool = False, reason: str | None = None,
    ) -> dict:
        """Move an intact block including any subsections before or after a target."""
        return _body.edit(
            self, "move_block", block_id, expected_version, preview, reason=reason,
            target_block_id=target_block_id, position=position,
        )

    @property
    def status(self):
        """Experiment status name or ID (server-backed)."""
        status_title = self._data.get("status_title")
        if status_title:
            return status_title
        status_id = self._data.get("status")
        if status_id in (None, 0, "0"):
            return None
        try:
            resolved = self._resolve_name_from_dict(self._status_values(), status_id)
        except Exception:
            resolved = None
        if resolved:
            return resolved
        return str(status_id)

    @status.setter
    def status(self, status_name: str | int):
        status_id = self._resolve_existing_id(
            status_name,
            self._status_values(),
            InvalidStatus,
        )
        self._sync({"status": status_id})

    def clear_status(self) -> bool:
        """Remove the record's status. Return False if already unset."""
        return self._clear_choice("status")

    @property
    def creation_date(self):
        """Creation timestamp for the experiment."""
        return self._data.get("created_at")

    @property
    def date(self):
        """The editable eLabFTW ``Started on`` date."""
        return self._data.get("date") or self._data.get("_date")

    @date.setter
    def date(self, value: str | date | datetime):
        if isinstance(value, datetime):
            value = value.date()
        if isinstance(value, date):
            value = value.isoformat()
        self._sync({"date": str(value)})

    @property
    def started_on(self):
        """Alias for :attr:`date`."""
        return self.date

    @started_on.setter
    def started_on(self, value: str | date | datetime):
        self.date = value

    @property
    def metadata(self) -> dict[str, Any]:
        """Return metadata as a dictionary, rejecting malformed/non-object JSON."""
        raw = self._data.get("metadata")
        if raw is None or raw == "":
            return {}
        if isinstance(raw, dict):
            return dict(raw)
        try:
            value = json.loads(raw)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError("eLabFTW metadata must be a JSON object") from exc
        if not isinstance(value, dict):
            raise ValueError("eLabFTW metadata must be a JSON object")
        return value

    @metadata.setter
    def metadata(self, value: Mapping[str, Any] | str):
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError("Metadata must be a JSON object") from exc
            if not isinstance(parsed, dict):
                raise ValueError("Metadata must be a JSON object")
            payload = value
        elif isinstance(value, Mapping):
            payload = json.dumps(dict(value), ensure_ascii=False)
        else:
            raise ValueError("Metadata must be a JSON object or mapping")
        self._sync({"metadata": payload})

    @staticmethod
    def _extra_field(value: Any) -> dict[str, Any]:
        if isinstance(value, dict) and "value" in value:
            return dict(value)
        if isinstance(value, bool):
            field_type = "checkbox"
        elif isinstance(value, (int, float)):
            field_type = "number"
        elif isinstance(value, datetime):
            field_type = "datetime-local"
            value = value.isoformat()
        elif isinstance(value, date):
            field_type = "date"
            value = value.isoformat()
        else:
            field_type = "text"
        return {"type": field_type, "value": value}

    def set_extra_fields(self, fields: Mapping[str, Any], *, merge: bool = True):
        """Create or update custom fields, fetching current metadata before merging.

        Plain values preserve existing field settings; explicit definitions update
        the settings supplied. ``merge=False`` replaces the metadata payload.
        """
        if not isinstance(fields, Mapping):
            raise TypeError("Custom fields must be a mapping of names to values")
        if merge:
            self.refresh()
        metadata = self.metadata if merge else {}
        extra_fields = metadata.get("extra_fields", {})
        if not isinstance(extra_fields, Mapping) or any(
            not isinstance(field, Mapping) for field in extra_fields.values()
        ):
            raise ValueError("eLabFTW extra_fields must be an object of field definitions")
        extra_fields = {name: dict(field) for name, field in extra_fields.items()}
        for name, value in fields.items():
            name = str(name)
            field = self._extra_field(value)
            if name in extra_fields:
                if not (isinstance(value, dict) and "value" in value):
                    field = {"value": field["value"]}
                extra_fields[name].update(field)
            else:
                extra_fields[name] = field
        metadata["extra_fields"] = extra_fields
        self.metadata = metadata

    def link_graph(self, depth: int = 1) -> LinkGraph:
        """Read the directed graph of visible record links, to the given hop depth."""
        from .relationships import build_link_graph

        if self.ID is None:
            raise DeletedExperiment()
        return build_link_graph(self.api, self.entity_type, self.ID, depth=depth)

    def _linked_ids(self, kind: str) -> set[int]:
        api = (
            self.api.experiment_links if kind == "experiments" else self.api.item_links
        )
        reader = (
            api.read_entity_experiments_links
            if kind == "experiments"
            else api.read_entity_items_links
        )
        if isinstance(api, (ep.LinksToExperimentsApi, ep.LinksToItemsApi)):
            # Validate target IDs before the SDK has a chance to coerce them.
            links = _read_sdk_json(reader(self.entity_type, self.ID, _preload_content=False))
        else:
            links = reader(self.entity_type, self.ID)
        if not isinstance(links, list):
            raise ValueError("Expected an eLabFTW list of links")
        result = set()
        for link in links:
            value = self._get_attr(link, "entityid")
            if isinstance(value, str) and value.isascii() and value.isdecimal():
                value = int(value)
            if type(value) is not int or value < 1:
                raise ValueError(f"Invalid entityid in eLabFTW {kind} links")
            result.add(value)
        return result

    def link_experiment(self, experiment_id: int) -> bool:
        """Link an experiment, skipping an already existing link."""
        experiment_id = int(experiment_id)
        if experiment_id in self._linked_ids("experiments"):
            return False
        self.api.experiment_links.post_entity_experiments_links(
            self.entity_type, self.ID, experiment_id
        )
        self._load()
        return True

    def link_resource(self, resource_id: int) -> bool:
        """Link a resource/item, skipping an already existing link."""
        resource_id = int(resource_id)
        if resource_id in self._linked_ids("items"):
            return False
        self.api.item_links.post_entity_items_links(
            self.entity_type, self.ID, resource_id
        )
        self._load()
        return True

    def _unlink(self, target_kind: str, target_id: int) -> bool:
        if self.ID is None:
            raise DeletedExperiment()
        if type(self.ID) is not int or self.ID < 1 or type(target_id) is not int or target_id < 1:
            raise ValueError("Source and target IDs must be positive integers")
        if target_id not in self._linked_ids(target_kind):
            return False
        if target_kind == "experiments":
            delete = self.api.experiment_links.delete_entity_experiments_link
        else:
            api = self.api.item_links
            # The item DELETE operation ID in the 6.1 API spec spells it 'entitiy'.
            delete = getattr(api, "delete_entity_items_link", None) or api.delete_entitiy_items_link
        try:
            delete(self.entity_type, self.ID, target_id)
        except ep.rest.ApiException as exc:
            if exc.status == 404 and target_id not in self._linked_ids(target_kind):
                self._cache = None
                return False
            raise
        self._cache = None
        if target_id in self._linked_ids(target_kind):
            raise RuntimeError(f"Could not verify removal of the link to {target_kind}/{target_id}")
        return True

    def unlink_experiment(self, experiment_id: int) -> bool:
        """Remove only this outgoing experiment link. Return False if already absent."""
        return self._unlink("experiments", experiment_id)

    def unlink_resource(self, resource_id: int) -> bool:
        """Remove only this outgoing resource link. Return False if already absent."""
        return self._unlink("items", resource_id)

    def uploaded_file_url(self, filename: str) -> str:
        """Return the eLabFTW download URL used for an uploaded file."""
        upload = self.get_file(filename)
        if upload is None:
            raise FileNotFoundError(filename)
        long_name = upload.get("long_name")
        if not long_name:
            raise ValueError(f"Upload {filename!r} has no long_name")
        host = self.api.configuration.host.rstrip("/")
        if host.endswith("/api/v2"):
            host = host[:-7]
        storage = upload.get("storage")
        query = urlencode(
            {"f": long_name, "storage": 1 if storage is None else storage}
        )
        return f"{host}/app/download.php?{query}"

    def inline_image_html(self, filename: str, alt: str | None = None) -> str:
        """Build HTML that displays an uploaded image in the main text."""
        url = self.uploaded_file_url(filename)
        return f'<img src="{escape(url, quote=True)}" alt="{escape(alt or filename, quote=True)}">'

    def upload_inline_image(
        self,
        file_path: str | Path,
        alt: str | None = None,
        comment: str = "Imported image",
    ) -> str:
        """Upload an image and return its inline HTML element."""
        self.upload_file(str(file_path), comment=comment)
        return self.inline_image_html(Path(file_path).name, alt=alt)

    @property
    def last_modification(self):
        """Last modification timestamp for the experiment."""
        return self._data.get("modified_at")

    def __repr__(self):
        """Return a compact human-readable representation."""
        return f"""Experiment title: {self.title}
    ID: {self.ID}
    category: {self.category}
    creation date: {self.creation_date}"""
