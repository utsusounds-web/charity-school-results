"""Production server entry point for Charity School Results (waitress + local HTTPS proxy).

Also hosts the maintenance modes used by the Windows control panel so the whole
application can ship as a single frozen runtime: --backup, --restore, --make-certs.
"""
import atexit
import json
import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

if getattr(sys, "frozen", False):
    PROJECT_ROOT = Path(sys.executable).resolve().parent
else:
    PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND = PROJECT_ROOT / "backend"
for entry in (str(BACKEND), str(PROJECT_ROOT)):
    if entry not in sys.path:
        sys.path.insert(0, entry)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.core.management import call_command  # noqa: E402
from waitress import create_server  # noqa: E402

from config.wsgi import application  # noqa: E402
from tools.tls_proxy import serve_tls  # noqa: E402

PID_FILE = Path(settings.DATA_DIR) / "runtime" / "server.pid"


def write_pid_file():
    PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")

    def _cleanup():
        try:
            data = json.loads(PID_FILE.read_text(encoding="utf-8"))
            if int(data.get("pid")) == os.getpid():
                PID_FILE.unlink(missing_ok=True)
        except (OSError, ValueError, json.JSONDecodeError):
            pass

    atexit.register(_cleanup)


def setup_logging():
    log_dir = Path(settings.DATA_DIR) / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        log_dir / "server.log", maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not any(isinstance(existing, RotatingFileHandler) for existing in root.handlers):
        root.addHandler(handler)
    if sys.stdout and sys.stdout.isatty():
        root.addHandler(logging.StreamHandler())
    return logging.getLogger("schoolresult.server")


def _option(arguments, name, default=""):
    if name in arguments:
        index = arguments.index(name)
        if index + 1 < len(arguments):
            return arguments[index + 1]
    return default


def maintenance(arguments):
    if "--provision" in arguments:
        from tools.provision import provision

        path, created = provision(
            pg_bin=_option(arguments, "--pg-bin"),
            https_port=int(_option(arguments, "--https-port", "443")),
            http_port=int(_option(arguments, "--http-port", "8000")),
            force="--force" in arguments,
        )
        print(("Created " if created else "Kept ") + str(path))
        return 0
    if "--wait-health" in arguments:
        import time

        from tools.tls_proxy import probe_https

        for _ in range(60):
            if settings.USE_HTTPS:
                healthy = probe_https(settings.SERVER["https_port"])
            else:
                import urllib.request

                try:
                    with urllib.request.urlopen(
                        f"http://127.0.0.1:{settings.SERVER['port']}/health/", timeout=3
                    ) as response:
                        healthy = response.status == 200
                except Exception:
                    healthy = False
            if healthy:
                return 0
            time.sleep(1)
        print("The server did not answer its health check.")
        return 1
    if "--migrate" in arguments:
        call_command("migrate", interactive=False)
        return 0
    if "--collect-static" in arguments:
        call_command("collectstatic", interactive=False, verbosity=0)
        return 0
    if "--check" in arguments:
        call_command("check")
        return 0
    if "--make-certs" in arguments:
        from tools.make_certs import build

        result = build(
            settings.CERT_DIR,
            settings.SERVER.get("lan_hostname", "schoolresult.local"),
            force="--force" in arguments,
        )
        print(json.dumps(result, indent=2))
        return 0
    if "--backup" in arguments:
        call_command(
            "run_backup",
            manual="--manual" in arguments,
            note=_option(arguments, "--note", "Control panel backup"),
            operator=_option(arguments, "--operator"),
        )
        return 0
    if "--restore" in arguments:
        from backups.models import BackupRecord
        from backups.services import reconcile_backups

        path = Path(_option(arguments, "--restore")).expanduser()
        if not path.is_file():
            print(f"Backup file not found: {path}")
            return 2
        reconcile_backups()
        record = BackupRecord.objects.filter(filename=path.name).first()
        if record is None:
            print(
                "That file is outside the Charity School Results backup folder and is not registered. "
                "Copy it into the backup folder first."
            )
            return 3
        call_command("restore_backup", record.filename, yes=True, operator=_option(arguments, "--operator"))
        return 0
    return None


def main():
    arguments = sys.argv[1:]
    outcome = maintenance(arguments)
    if outcome is not None:
        return outcome

    logger = setup_logging()
    write_pid_file()
    use_https = settings.USE_HTTPS
    port = settings.SERVER["port"]
    https_port = settings.SERVER["https_port"]
    if use_https:
        cert = Path(settings.HTTPS_CERT)
        key = Path(settings.HTTPS_KEY)
        if not cert.is_file() or not key.is_file():
            logger.error("HTTPS is enabled but certificates are missing in %s", settings.CERT_DIR)
            print(f"Missing certificates in {settings.CERT_DIR}. Run this program with --make-certs first.")
            return 2
        bind_host = "127.0.0.1"
    else:
        bind_host = settings.SERVER["host"]
    server = create_server(
        application,
        host=bind_host,
        port=port,
        threads=12,
        ident="CharitySchoolResults",
        url_scheme="https" if use_https else "http",
        channel_timeout=180,
        asyncore_use_poll=True,
        max_request_body_size=64 * 1024 * 1024,
    )
    worker = threading.Thread(target=server.run, name="waitress", daemon=True)
    worker.start()
    logger.info("Charity School Results %s HTTP on %s:%s (https=%s)", settings.APP_VERSION, bind_host, port, use_https)
    try:
        if use_https:
            serve_tls(
                certfile=str(settings.HTTPS_CERT),
                keyfile=str(settings.HTTPS_KEY),
                listen_host="0.0.0.0",
                listen_port=https_port,
                target_host="127.0.0.1",
                target_port=port,
                logger=logger,
            )
        else:
            worker.join()
    except KeyboardInterrupt:
        logger.info("Server stopping (keyboard interrupt)")
    except Exception:
        logger.exception("Server stopped unexpectedly")
        raise
    finally:
        try:
            server.close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
