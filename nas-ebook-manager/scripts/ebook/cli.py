import json
from collections.abc import Callable
from typing import Any


def run_cli(handler: Callable[[], tuple[str, dict[str, Any]]]) -> int:
    try:
        message, result = handler()
        ok = bool(result.pop("ok", True))
        print(json.dumps({"ok": ok, "message": message, **result}, ensure_ascii=False, indent=2))
        return 0 if ok else 1
    except Exception as exc:
        print(json.dumps({"ok": False, "message": str(exc)}, ensure_ascii=False, indent=2))
        return 1
