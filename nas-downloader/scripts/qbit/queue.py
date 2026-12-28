from contextlib import contextmanager
import datetime
import json
import os
import pathlib
import tempfile
from typing import Any

from qbit.client import QBittorrentClient

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback for local tests
    fcntl = None  # type: ignore[assignment]


class DownloadQueue:
    VERSION = 1
    SETTLED = frozenset({"dispatched", "error"})

    def __init__(
        self,
        path: pathlib.Path | None = None,
        *,
        client_factory=QBittorrentClient,
    ) -> None:
        self._path = path
        self._client_factory = client_factory

    def _state_path(self) -> pathlib.Path:
        if self._path is not None:
            return self._path
        hermes_home = pathlib.Path(os.environ.get("HERMES_HOME") or (pathlib.Path.home() / ".hermes"))
        return hermes_home / "state" / "nas-downloader" / "queue.json"

    def _now(self) -> str:
        return datetime.datetime.now(datetime.timezone.utc).isoformat()

    def _atomic_write(self, path: pathlib.Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, path)
        except Exception:
            pathlib.Path(temp_name).unlink(missing_ok=True)
            raise

    @contextmanager
    def _open(self, *, write: bool = False):
        resolved = self._state_path()
        resolved.parent.mkdir(parents=True, exist_ok=True)
        with resolved.with_name(resolved.name + ".lock").open("a+") as lock:
            if fcntl is not None:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX if write else fcntl.LOCK_SH)
            try:
                data = (
                    json.loads(resolved.read_text(encoding="utf-8"))
                    if resolved.exists()
                    else {"version": self.VERSION, "tasks": {}}
                )
                if data.get("version") != self.VERSION:
                    raise ValueError(f"Unsupported downloader queue version: {data.get('version')!r}")
                yield data["tasks"]
                if write:
                    payload = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
                    self._atomic_write(resolved, payload)
            finally:
                if fcntl is not None:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def track(
        self,
        task_id: str,
        *,
        skill: str,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        cleaned_skill = skill.strip()
        if not cleaned_skill:
            raise ValueError("Target skill name is empty")
        if context is not None and not isinstance(context, dict):
            raise ValueError("Context must be a JSON object")

        client = self._client_factory()
        task = client.status(task_id)
        normalized = task["task_id"]

        if cleaned_skill not in task.get("tags", []):
            client.add_tag(normalized, cleaned_skill)

        now = self._now()
        status = (
            "error"
            if task.get("state") in client.ERROR_STATES
            else "complete"
            if task.get("complete")
            else "pending"
        )
        with self._open(write=True) as tasks:
            created = normalized not in tasks
            previous = tasks.get(normalized) or {}
            record: dict[str, Any] = {
                "skill": cleaned_skill,
                "status": status,
                "created_at": previous.get("created_at", now),
                "updated_at": now,
            }
            if context:
                record["context"] = context
            tasks[normalized] = record

        return {"download": {"task_id": normalized, **record}, "created": created}

    def untrack(self, task_id: str) -> dict[str, Any]:
        normalized = task_id.strip().lower()
        if not normalized:
            raise ValueError("Task ID is empty")
        with self._open(write=True) as tasks:
            removed = tasks.pop(normalized, None)
        return {"task_id": normalized, "removed": removed is not None}

    def delete(self, task_id: str, *, delete_files: bool = False) -> dict[str, Any]:
        client = self._client_factory()
        normalized = client.normalize_task_id(task_id)
        client.delete(normalized, delete_files=delete_files)
        with self._open(write=True) as tasks:
            removed = tasks.pop(normalized, None)
        result: dict[str, Any] = {
            "task_id": normalized,
            "files_deleted": delete_files,
            "queue_removed": removed is not None,
        }
        if removed:
            result["skill"] = removed.get("skill")
            if removed.get("context"):
                result["context"] = removed["context"]
        return result

    def _probe(self, client: Any, task_id: str) -> tuple[str, Any]:
        try:
            task = client.status(task_id, wait=False)
            if task.get("state") in client.ERROR_STATES:
                raise RuntimeError(f"Download is in state {task.get('state')!r}")
            if not task.get("complete"):
                return "pending", None
            mounted = task.get("mounted_content_path")
            if not mounted:
                raise ValueError("Completed download is outside download root")
            content = pathlib.Path(mounted)
            if not content.exists():
                raise FileNotFoundError(f"Mapped download path does not exist: {content}")
            return "ready", {
                "name": task.get("name"),
                "category": task.get("category"),
                "mounted_content_path": str(content),
            }
        except Exception as exc:
            return "error", str(exc)

    def scan(self) -> dict[str, Any]:
        with self._open() as tasks:
            active_ids = [
                task_id
                for task_id, record in sorted(tasks.items())
                if record.get("status") not in self.SETTLED
            ]
        if not active_ids:
            return {"completed_downloads": [], "pending_downloads": 0, "errors": []}

        client = self._client_factory()
        probes = [(task_id, self._probe(client, task_id)) for task_id in active_ids]

        completed: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        pending = 0
        now = self._now()

        with self._open(write=True) as tasks:
            for task_id, (outcome, detail) in probes:
                record = tasks.get(task_id)
                if record is None or record.get("status") in self.SETTLED:
                    continue
                if outcome == "pending":
                    record.update(status="pending", updated_at=now)
                    pending += 1
                elif outcome == "ready":
                    record.update(status="dispatched", updated_at=now)
                    entry: dict[str, Any] = {
                        "task_id": task_id,
                        "skill": record["skill"],
                        **detail,
                    }
                    if record.get("context"):
                        entry["context"] = record["context"]
                    completed.append(entry)
                else:
                    record.update(status="error", error=detail, updated_at=now)
                    err_entry: dict[str, Any] = {
                        "task_id": task_id,
                        "skill": record["skill"],
                        "error": detail,
                    }
                    if record.get("context"):
                        err_entry["context"] = record["context"]
                    errors.append(err_entry)

        return {
            "completed_downloads": completed,
            "pending_downloads": pending,
            "errors": errors,
        }
