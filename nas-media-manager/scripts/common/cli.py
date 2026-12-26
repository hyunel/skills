import json
from collections.abc import Callable
from typing import Any


def emit(payload: dict[str, Any], *, compact: bool = False) -> None:
    print(
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=None if compact else 2,
            separators=(",", ":") if compact else None,
        )
    )


def run_cli(handler: Callable[[], tuple[str, dict[str, Any]]]) -> int:
    try:
        message, result = handler()
        emit({"ok": True, "message": message, **result})
        return 0
    except Exception as exc:
        emit({"ok": False, "message": str(exc)})
        return 1
