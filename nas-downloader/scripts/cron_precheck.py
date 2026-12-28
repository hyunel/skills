#!/usr/bin/env python3
import json
import os
import pathlib
import sys

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from qbit import DownloadQueue


class CronPrecheck:
    OWNER = 'OWNER = "nas-downloader cron runner"'
    RUNNER_NAME = "nas-downloads.py"

    def install(self) -> dict[str, str]:
        hermes_home = pathlib.Path(os.environ.get("HERMES_HOME") or (pathlib.Path.home() / ".hermes"))
        target = hermes_home / "scripts"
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
            "spec = importlib.util.spec_from_file_location('nas_downloader_cron', path)\n"
            "module = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(module)\n"
            "raise SystemExit(module.CronPrecheck().run_gate())\n",
            encoding="utf-8",
        )
        path.chmod(0o700)
        return {"downloads": self.RUNNER_NAME}

    def run_gate(self, queue: DownloadQueue | None = None) -> int:
        result = (queue or DownloadQueue()).scan()
        wake = bool(result["completed_downloads"] or result["errors"])
        print(
            json.dumps(
                {"wakeAgent": wake, "event": "download_actions", **result},
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
        return 0


def main() -> int:
    try:
        if sys.argv[1:] != ["install"]:
            raise ValueError("Usage: cron_precheck.py install")
        print(
            json.dumps(
                {"ok": True, "message": "Cron runner installed", "scripts": CronPrecheck().install()},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "message": str(exc)}, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
