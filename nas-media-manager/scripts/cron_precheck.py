#!/usr/bin/env python3
import pathlib
import sys

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common.cli import emit, run_cli
from common.config import Config


class CronPrecheck:
    OWNER = 'OWNER = "nas-media-manager cron runner"'
    RUNNER_NAME = "nas-media-subscriptions.py"

    def install(self) -> dict[str, str]:
        target = Config.hermes_home() / "scripts"
        target.mkdir(parents=True, exist_ok=True)
        path = target / self.RUNNER_NAME

        if path.exists() and not path.read_text(encoding="utf-8", errors="replace").startswith(self.OWNER):
            raise FileExistsError(f"Refusing to replace an unowned runner: {path}")

        module_path = str(pathlib.Path(__file__).resolve())
        path.write_text(
            f"{self.OWNER}\n"
            "import importlib.util\n"
            "import pathlib\n"
            f"path = pathlib.Path({module_path!r})\n"
            "spec = importlib.util.spec_from_file_location('nas_media_cron', path)\n"
            "module = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(module)\n"
            "raise SystemExit(module.CronPrecheck().run_gate())\n",
            encoding="utf-8",
        )
        path.chmod(0o700)
        return {"subscriptions": self.RUNNER_NAME}

    def run_gate(self, manager=None) -> int:
        if manager is None:
            from subscription import MediaSubscriptions

            manager = MediaSubscriptions()
        result = manager.scan_subscriptions()
        wake = bool(result["rss_items"] or result["search_items"] or result["errors"])
        emit({"wakeAgent": wake, "event": "subscription_actions", **result}, compact=True)
        return 0


def _dispatch() -> tuple[str, dict[str, dict[str, str]]]:
    if sys.argv[1:] != ["install"]:
        raise ValueError("Usage: cron_precheck.py install")
    return "Cron runner installed", {"scripts": CronPrecheck().install()}


if __name__ == "__main__":
    raise SystemExit(run_cli(_dispatch))
