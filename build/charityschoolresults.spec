# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build for the single Charity School Results executable.

One windowed executable serves as both the desktop control panel and (with
--server) the background web server, so the installer cannot drift apart.
"""
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))
APPS = [
    "accounts", "school", "academics", "students", "teachers", "assessments",
    "scoring", "results", "reports", "analytics", "audit", "backups", "api", "mobile",
]

hiddenimports = []
for app in APPS:
    hiddenimports += collect_submodules(app)
for module in (
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
):
    hiddenimports += collect_submodules(module)
hiddenimports += [
    "config.settings",
    "config.urls",
    "config.wsgi",
    "django.db.backends.postgresql",
    "django.db.backends.postgresql.base",
    "django.db.backends.postgresql.psycopg_any",
    "psycopg",
    "psycopg.pq",
    "psycopg.rows",
    "psycopg.types",
    "whitenoise.middleware",
    "whitenoise.storage",
    "waitress",
    "waitress.server",
    "waitress.channel",
    "reportlab.pdfbase._fontdata",
    "reportlab.pdfbase.pdfmetrics",
    "reportlab.pdfgen.canvas",
    "reportlab.platypus",
    "reportlab.graphics.barcode",
    "openpyxl",
    "openpyxl.styles",
    "openpyxl.worksheet",
    "PIL._tkinter_finder",
    "qrcode",
    "qrcode.image.pil",
    "cryptography",
    "cryptography.hazmat.backends.openssl",
    "tkinter",
    "tkinter.ttk",
    "tkinter.filedialog",
    "tkinter.messagebox",
]

datas = [
    (str(ROOT / "frontend"), "frontend"),
]
datas += collect_data_files("django")
datas += collect_data_files("reportlab")
datas += collect_data_files("qrcode")

a = Analysis(
    [str(ROOT / "desktop" / "main.py")],
    pathex=[str(ROOT), str(ROOT / "backend"), str(ROOT / "desktop")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="CharitySchoolResults",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    uac_admin=not bool(os.environ.get("SCHOOLRESULT_DEV_BUILD")),
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "build_schoolresult.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="CharitySchoolResults",
)
