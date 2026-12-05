#!/usr/bin/env python3
import json
import pathlib
import sys


SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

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
                "if spec is None or spec.loader is None:\n"
                "    raise RuntimeError(f'Cannot load cron module: {path}')\n"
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

        print(
            json.dumps(
                {"wakeAgent": wake, "event": event, **result},
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
        return 0


def main() -> int:
    if sys.argv[1:] != ["install"]:
        raise ValueError("Usage: cron_precheck.py install")

    print(
        json.dumps(
            {
                "ok": True,
                "code": "CRON_RUNNERS_INSTALLED",
                "scripts": CronPrecheck.install(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(
            json.dumps(
                {"ok": False, "code": "ERROR", "error": str(exc)},
                ensure_ascii=False,
            )
        )
        raise SystemExit(1)
