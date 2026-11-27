"""Frozen entry point: one executable that runs either the control panel or the server."""
import os
import sys
from pathlib import Path

import django  # noqa: F401  (lets PyInstaller discover Django for the frozen build)

if getattr(sys, "frozen", False):
    BASE = Path(sys.executable).resolve().parent
else:
    BASE = Path(__file__).resolve().parent.parent
for entry in (str(BASE / "backend"), str(BASE), str(BASE / "desktop")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

if getattr(sys, "frozen", False):
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

SERVER_MODES = {
    "--server", "--provision", "--migrate", "--collect-static", "--make-certs",
    "--backup", "--restore", "--check", "--wait-health",
}


def write_crash_log():
    import time
    import traceback

    root = Path(os.environ.get("PROGRAMDATA") or BASE) / "SchoolResult" / "logs"
    try:
        root.mkdir(parents=True, exist_ok=True)
        with open(root / "crash.log", "a", encoding="utf-8") as handle:
            handle.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} pid={os.getpid()} =====\n")
            handle.write("".join(traceback.format_exc()))
    except OSError:
        pass


def run():
    if any(argument in SERVER_MODES for argument in sys.argv[1:]):
        sys.argv = [arg for arg in sys.argv if arg != "--server"]
        from tools.run_server import main as server_main

        return server_main()
    from control_panel import main

    main()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except SystemExit:
        raise
    except BaseException:
        if getattr(sys, "frozen", False):
            write_crash_log()
        raise
