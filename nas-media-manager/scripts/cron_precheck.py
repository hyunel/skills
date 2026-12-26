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
    RUNNERS = {
        "subscriptions": "nas-media-subscriptions.py",
        "downloads": "nas-media-downloads.py",
    }

    @classmethod
    def install(cls) -> dict[str, str]:
        target = Config.hermes_home() / "scripts"
        target.mkdir(parents=True, exist_ok=True)
        module_path = str(pathlib.Path(__file__).resolve())

        for mode, filename in cls.RUNNERS.items():
            path = target / filename
            if path.exists() and not path.read_text(
                encoding="utf-8", errors="replace"
            ).startswith(cls.OWNER):
                raise FileExistsError(f"Refusing to replace an unowned runner: {path}")

            path.write_text(
                f"{cls.OWNER}\n"
                "import importlib.util\n"
                "import pathlib\n"
                f"path = pathlib.Path({module_path!r})\n"
                "spec = importlib.util.spec_from_file_location('nas_media_cron', path)\n"
                "module = importlib.util.module_from_spec(spec)\n"
                "spec.loader.exec_module(module)\n"
                f"raise SystemExit(module.CronPrecheck.run_gate({mode!r}))\n",
                encoding="utf-8",
            )
            path.chmod(0o700)

        return cls.RUNNERS.copy()

    @classmethod
    def run_gate(cls, mode: str, manager=None) -> int:
        if mode == "subscriptions":
            if manager is None:
                from subscription import MediaSubscriptions

                manager = MediaSubscriptions()
            result = manager.scan_subscriptions()
            wake = bool(result["rss_items"] or result["search_items"] or result["errors"])
            event = "subscription_actions"
        elif mode == "downloads":
            if manager is None:
                from downloader import DownloadTracker

                manager = DownloadTracker()
            result = manager.scan_downloads()
            wake = bool(result["completed_downloads"] or result["errors"])
            event = "download_actions"
        else:
            raise ValueError(f"Unsupported cron mode: {mode!r}")

        emit({"wakeAgent": wake, "event": event, **result}, compact=True)
        return 0


def _dispatch() -> tuple[str, dict[str, dict[str, str]]]:
    if sys.argv[1:] != ["install"]:
        raise ValueError("Usage: cron_precheck.py install")
    return "Cron runners installed", {"scripts": CronPrecheck.install()}


if __name__ == "__main__":
    raise SystemExit(run_cli(_dispatch))
