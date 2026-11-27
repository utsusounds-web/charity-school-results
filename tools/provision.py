"""Create the installed configuration with unique secrets (called by the installer)."""
import argparse
import json
import os
import secrets
import subprocess
from pathlib import Path

APP_VERSION = "1.2.1"


def program_data():
    return Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "SchoolResult"


def restrict(path):
    if os.name != "nt":
        return
    subprocess.run(
        [
            "icacls", str(path), "/inheritance:r",
            "/grant:r", "Administrators:F", "SYSTEM:F",
        ],
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def provision(pg_bin="", https_port=443, http_port=8000, force=False):
    base = program_data()
    base.mkdir(parents=True, exist_ok=True)
    data_dir = base / "data"
    for child in (
        "media", "generated_reports", "backups", "logs", "staticfiles", "tmp", "runtime",
    ):
        (data_dir / child).mkdir(parents=True, exist_ok=True)
    (base / "certs").mkdir(parents=True, exist_ok=True)
    config_path = base / "configuration.json"
    if config_path.is_file() and not force:
        # Keep the existing secrets and paths; only refresh the version stamp so
        # an upgrade shows the new release without touching school data.
        try:
            existing = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return config_path, False
        if existing.get("app_version") != APP_VERSION:
            existing["app_version"] = APP_VERSION
            config_path.write_text(json.dumps(existing, indent=2), encoding="utf-8")
            restrict(config_path)
        return config_path, False
    config = {
        "app_version": APP_VERSION,
        "debug": False,
        "https": True,
        "secret_key": secrets.token_hex(48),
        "data_dir": str(data_dir),
        "cert_dir": str(base / "certs"),
        "backup_keep": 30,
        "server": {
            "host": "0.0.0.0",
            "port": http_port,
            "https_port": https_port,
            "lan_hostname": "schoolresult.local",
            "public_url": "",
        },
        "database": {
            "name": "schoolresult",
            "user": "schooladmin",
            "password": secrets.token_urlsafe(24),
            "host": "127.0.0.1",
            "port": 5544,
        },
        "pg_bin": pg_bin or str(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Charity School Results" / "postgres" / "bin"),
    }
    config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    restrict(config_path)
    return config_path, True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pg-bin", default="")
    parser.add_argument("--https-port", type=int, default=443)
    parser.add_argument("--http-port", type=int, default=8000)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    path, created = provision(args.pg_bin, args.https_port, args.http_port, args.force)
    print(("Created " if created else "Kept ") + str(path))


if __name__ == "__main__":
    main()
