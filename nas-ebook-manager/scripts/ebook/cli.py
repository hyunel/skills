import json
from collections.abc import Callable
from typing import Any


def run_cli(handler: Callable[[], tuple[str, dict[str, Any]]]) -> int:
    try:
        message, result = handler()
        print(json.dumps({"ok": True, "message": message, **result}, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "message": str(exc)}, ensure_ascii=False, indent=2))
        return 1
