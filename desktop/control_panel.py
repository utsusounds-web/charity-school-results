"""CHERITH SCHOOLS Windows control panel (Tkinter, no console needed).

The panel starts and stops the local server, shows the teacher connection QR,
runs backups and restores, and opens logs and data folders. It never exposes a
remote control surface: only a person at the school's server PC can use it.
"""
import json
import os
import subprocess
import sys
import time
import tkinter as tk
import urllib.request
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.make_certs import build as build_certs, load_config, program_data  # noqa: E402
from tools.tls_proxy import probe_https  # noqa: E402

NAVY = "#0b2545"
NAVY_SOFT = "#173a63"
GOLD = "#c9a227"
BLUE = "#2563eb"
PAPER = "#f4f6f9"
INK = "#0f172a"
MUTED = "#5b6b7f"
RED = "#9c1c14"


def config():
    return load_config(str(program_data() / "configuration.json"))


CONFIG = config()
SERVER_CFG = CONFIG.get("server", {})
USE_HTTPS = bool(CONFIG.get("https", False))
HTTP_PORT = int(SERVER_CFG.get("port", 8000))
HTTPS_PORT = int(SERVER_CFG.get("https_port", 8443))
HOSTNAME = SERVER_CFG.get("lan_hostname", "schoolresult.local")
PUBLIC_URL = SERVER_CFG.get("public_url", "").rstrip("/")
DATA_DIR = Path(CONFIG.get("data_dir") or (ROOT / "storage" if (ROOT / "storage").is_dir() else program_data()))
CERT_DIR = Path(CONFIG.get("cert_dir") or (program_data() / "certs"))
LOG_DIR = DATA_DIR / "logs"
BACKUP_DIR = DATA_DIR / "backups"
RUNTIME_DIR = DATA_DIR / "runtime"
PID_FILE = RUNTIME_DIR / "server.pid"


def lan_ip():
    import socket

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            address = sock.getsockname()[0]
            if not address.startswith("127."):
                return address
    except OSError:
        pass
    try:
        for address in __import__("socket").gethostbyname_ex(__import__("socket").gethostname())[2]:
            if address.startswith(("192.168.", "10.", "172.")):
                return address
    except OSError:
        pass
    return "127.0.0.1"


def _format_url(host):
    scheme = "https" if USE_HTTPS else "http"
    port = HTTPS_PORT if USE_HTTPS else HTTP_PORT
    if str(port) in ("443", "80"):
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


def base_url():
    if PUBLIC_URL:
        return PUBLIC_URL
    return _format_url(HOSTNAME if USE_HTTPS else lan_ip())


def ip_url():
    if PUBLIC_URL:
        return PUBLIC_URL
    return _format_url(lan_ip())


def server_command(extra=None):
    extra = extra or []
    if getattr(sys, "frozen", False):
        return [sys.executable, "--server", *extra]
    return [sys.executable, str(ROOT / "tools" / "run_server.py"), *extra]


def spawn_hidden(args):
    flags = 0
    if os.name == "nt":
        flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
    return subprocess.Popen(
        args,
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        creationflags=flags,
        close_fds=True,
    )


def run_command(args, timeout=1800):
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    completed = subprocess.run(
        args,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=flags,
    )
    return completed.returncode, (completed.stdout or "") + (completed.stderr or "")


def health():
    if USE_HTTPS:
        return probe_https(HTTPS_PORT)
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{HTTP_PORT}/health/", timeout=2) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception:
        return None


def server_running():
    return health() is not None


def read_pid():
    try:
        data = json.loads(PID_FILE.read_text(encoding="utf-8"))
        pid = int(data.get("pid"))
        if os.name == "nt":
            result = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                capture_output=True, text=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            return pid if str(pid) in result.stdout else None
        os.kill(pid, 0)
        return pid
    except (OSError, ValueError, json.JSONDecodeError):
        return None


def kill_pid(pid):
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    else:
        import signal

        os.kill(pid, signal.SIGTERM)


def open_path(path):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(str(path))
    else:
        subprocess.Popen(["xdg-open", str(path)])


class Panel(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("CHERITH SCHOOLS — Server control")
        self.configure(bg=PAPER)
        self.geometry("1080x780")
        self.minsize(940, 700)
        self.process = None
        self.qr_window = None
        self._build_style()
        self._build_ui()
        self.after(200, self.refresh)
        self.after(4000, self.poll)

    def _build_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Sidebar.TFrame", background=NAVY)
        style.configure("Sidebar.TLabel", background=NAVY, foreground="#dbe4f0", font=("Segoe UI", 10))
        style.configure("SidebarStrong.TLabel", background=NAVY, foreground="#ffffff", font=("Segoe UI", 11, "bold"))
        style.configure("Card.TFrame", background="#ffffff")
        style.configure("Card.TLabel", background="#ffffff", foreground=MUTED, font=("Segoe UI", 9))
        style.configure("CardStrong.TLabel", background="#ffffff", foreground=INK, font=("Segoe UI", 11, "bold"))
        style.configure("Value.TLabel", background="#ffffff", foreground=NAVY, font=("Segoe UI", 20, "bold"))
        style.configure("Section.TLabel", background=PAPER, foreground=NAVY, font=("Segoe UI", 12, "bold"))
        style.configure("Page.TLabel", background=PAPER, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("TButton", font=("Segoe UI", 9, "bold"), padding=(12, 9))
        style.configure("Primary.TButton", background=NAVY, foreground="#ffffff")
        style.map("Primary.TButton", background=[("active", NAVY_SOFT)])
        style.configure("Gold.TButton", background=GOLD, foreground="#1f2937")
        style.map("Gold.TButton", background=[("active", "#b08d1f")])
        style.configure("Ghost.TButton", background="#ffffff", foreground=NAVY)

    def _build_ui(self):
        sidebar = ttk.Frame(self, style="Sidebar.TFrame", width=250)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        badge = tk.Canvas(sidebar, width=64, height=64, bg=NAVY, highlightthickness=0)
        badge.pack(pady=(20, 10))
        badge.create_oval(3, 3, 61, 61, fill=GOLD, outline="")
        badge.create_text(32, 32, text="CS", fill=NAVY, font=("Segoe UI", 17, "bold"))
        ttk.Label(sidebar, text="CHERITH SCHOOLS", style="SidebarStrong.TLabel").pack()
        ttk.Label(sidebar, text="Offline result server", style="Sidebar.TLabel").pack(pady=(2, 18))
        for label, command in [
            ("  Server overview", self.refresh),
            ("  Start server", self.start_server),
            ("  Stop server", self.stop_server),
            ("  Restart server", self.restart_server),
        ]:
            self._sidebar_button(sidebar, label, command)
        ttk.Label(sidebar, text="CONNECTIVITY", style="Sidebar.TLabel", font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=22, pady=(12, 4))
        self._sidebar_button(sidebar, "  Teacher connection QR", self.show_qr)
        self._sidebar_button(sidebar, "  Open CHERITH SCHOOLS", self.open_app)
        ttk.Label(sidebar, text="DATA", style="Sidebar.TLabel", font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=22, pady=(12, 4))
        self._sidebar_button(sidebar, "  Back up now", self.backup_now)
        self._sidebar_button(sidebar, "  Restore a backup", self.restore_backup)
        self._sidebar_button(sidebar, "  Open data folder", lambda: open_path(DATA_DIR))
        self._sidebar_button(sidebar, "  View logs", self.open_logs)
        self._sidebar_button(sidebar, "  Auto-start at login", self.toggle_startup)
        ttk.Label(sidebar, text="v" + (CONFIG.get("app_version") or "1.2.2"), style="Sidebar.TLabel").pack(side="bottom", pady=18)

        main = tk.Frame(self, bg=PAPER)
        main.pack(side="left", fill="both", expand=True)
        header = tk.Frame(main, bg=PAPER)
        header.pack(fill="x", padx=30, pady=(26, 6))
        tk.Label(header, text="Server control", bg=PAPER, fg=NAVY, font=("Segoe UI", 22, "bold")).pack(anchor="w")
        tk.Label(
            header,
            text="Manage the school's offline server. Teachers use their phones; this panel stays on the school computer.",
            bg=PAPER, fg=MUTED, font=("Segoe UI", 9), wraplength=700, justify="left",
        ).pack(anchor="w", pady=(2, 0))

        status_card = tk.Frame(main, bg="#ffffff", highlightbackground="#dbe3ec", highlightthickness=1)
        status_card.pack(fill="x", padx=30, pady=(16, 12))
        status_left = tk.Frame(status_card, bg="#ffffff")
        status_left.pack(side="left", padx=22, pady=18)
        self.status_dot = tk.Canvas(status_left, width=18, height=18, bg="#ffffff", highlightthickness=0)
        self.status_dot.pack(side="left", padx=(0, 10))
        self.status_dot_id = self.status_dot.create_oval(3, 3, 15, 15, fill="#b45309", outline="")
        self.status_text = tk.Label(status_left, text="Checking server…", bg="#ffffff", fg=INK, font=("Segoe UI", 12, "bold"))
        self.status_text.pack(side="left")
        self.status_detail = tk.Label(status_card, text="", bg="#ffffff", fg=MUTED, font=("Segoe UI", 9))
        self.status_detail.pack(side="left", padx=14)
        self.status_url = tk.Label(status_card, text=base_url() + "/", bg="#ffffff", fg=BLUE, font=("Consolas", 10, "bold"))
        self.status_url.pack(side="right", padx=22)

        metrics = tk.Frame(main, bg=PAPER)
        metrics.pack(fill="x", padx=30)
        self.version_value = self._metric(metrics, "Version", "—", 0)
        self.backup_value = self._metric(metrics, "Last backup", "—", 1)
        self.address_value = self._metric(metrics, "Address to share", base_url() + "/m/", 2)
        self.address_value.configure(text=base_url() + "/m/\nIP fallback: " + ip_url() + "/m/", font=("Segoe UI", 9, "bold"))
        self.storage_value = self._metric(metrics, "Backup storage", "—", 3)

        actions = tk.Frame(main, bg=PAPER)
        actions.pack(fill="x", padx=30, pady=(18, 8))
        ttk.Button(actions, text="Start server", style="Primary.TButton", command=self.start_server).pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Stop server", style="Ghost.TButton", command=self.stop_server).pack(side="left", padx=8)
        ttk.Button(actions, text="Restart", style="Ghost.TButton", command=self.restart_server).pack(side="left", padx=8)
        ttk.Button(actions, text="Teacher QR", style="Gold.TButton", command=self.show_qr).pack(side="left", padx=8)
        ttk.Button(actions, text="Copy join link", style="Ghost.TButton", command=lambda: self._copy_link(base_url() + "/m/join/", "Teacher join link")).pack(side="left", padx=8)
        ttk.Button(actions, text="Open app", style="Ghost.TButton", command=self.open_app).pack(side="left", padx=8)
        ttk.Button(actions, text="Backup now", style="Ghost.TButton", command=self.backup_now).pack(side="right")

        footer = tk.Frame(main, bg=PAPER)
        footer.pack(fill="both", expand=True, padx=30, pady=(6, 20))
        ttk.Label(footer, text="Recent backups", style="Section.TLabel").pack(anchor="w", pady=(8, 6))
        self.backup_list = tk.Listbox(
            footer, height=6, bd=0, highlightthickness=1, highlightbackground="#dbe3ec",
            bg="#ffffff", fg=INK, font=("Consolas", 9), activestyle="none",
        )
        self.backup_list.pack(fill="both", expand=True)
        tk.Label(
            footer,
            text="Certificates: " + str(CERT_DIR) + "\nIf a phone shows a certificate warning, install the CHERITH SCHOOLS local CA on that phone. A QR code cannot install trust by itself.",
            bg=PAPER, fg=MUTED, font=("Segoe UI", 8), justify="left", wraplength=760,
        ).pack(anchor="w", pady=(8, 0))

    def _sidebar_button(self, parent, label, command):
        button = tk.Button(
            parent, text=label, anchor="w", command=command, bg=NAVY, fg="#dbe4f0",
            activebackground=NAVY_SOFT, activeforeground="#ffffff", bd=0,
            font=("Segoe UI", 10), padx=26, pady=7, cursor="hand2",
        )
        button.pack(fill="x")
        button.bind("<Enter>", lambda _event: button.configure(bg=NAVY_SOFT))
        button.bind("<Leave>", lambda _event: button.configure(bg=NAVY))

    def _metric(self, parent, title, value, column):
        card = tk.Frame(parent, bg="#ffffff", highlightbackground="#dbe3ec", highlightthickness=1)
        card.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 10, 0))
        parent.columnconfigure(column, weight=1)
        tk.Label(card, text=title, bg="#ffffff", fg=MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=16, pady=(12, 0))
        label = tk.Label(card, text=value, bg="#ffffff", fg=NAVY, font=("Segoe UI", 11, "bold"), wraplength=220, justify="left")
        label.pack(anchor="w", padx=16, pady=(2, 12))
        return label

    def refresh(self):
        healthy = health()
        if healthy:
            self.status_dot.itemconfigure(self.status_dot_id, fill="#1d4ed8")
            self.status_text.configure(text="Server running")
            self.status_detail.configure(
                text=f"Database {healthy.get('database', '?')} · configured {str(healthy.get('configured')).lower()} · {healthy.get('version', '')}"
            )
        else:
            self.status_dot.itemconfigure(self.status_dot_id, fill="#b45309")
            self.status_text.configure(text="Server stopped")
            self.status_detail.configure(text="Start the server so teachers can sign in.")
        self.status_url.configure(text=base_url() + "/")
        self.address_value.configure(text=base_url() + "/m/\nIP fallback: " + ip_url() + "/m/", font=("Segoe UI", 9, "bold"))
        version = (healthy or {}).get("version") or CONFIG.get("app_version") or "1.2.2"
        self.version_value.configure(text=version)
        backups = sorted(BACKUP_DIR.glob("schoolresult_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True) if BACKUP_DIR.is_dir() else []
        self.backup_list.delete(0, tk.END)
        total_mb = 0.0
        for path in backups[:25]:
            size_mb = path.stat().st_size / (1024 * 1024)
            total_mb += size_mb
            self.backup_list.insert(tk.END, f"{path.name}    {size_mb:,.2f} MB")
        if backups:
            latest = time.strftime("%d %b %Y %H:%M", time.localtime(backups[0].stat().st_mtime))
            self.backup_value.configure(text=latest, font=("Segoe UI", 10, "bold"))
        else:
            self.backup_value.configure(text="No backups yet", font=("Segoe UI", 10, "bold"))
        self.storage_value.configure(text=f"{total_mb:,.2f} MB")

    def poll(self):
        self.after(5000, self.poll)
        try:
            healthy = health()
            if healthy:
                self.status_dot.itemconfigure(self.status_dot_id, fill="#1d4ed8")
                self.status_text.configure(text="Server running")
                self.status_detail.configure(
                    text=f"Database {healthy.get('database', '?')} · configured {str(healthy.get('configured')).lower()} · {healthy.get('version', '')}"
                )
            else:
                self.status_dot.itemconfigure(self.status_dot_id, fill="#b45309")
                self.status_text.configure(text="Server stopped")
                self.status_detail.configure(text="Start the server so teachers can sign in.")
        except tk.TclError:
            pass

    def ensure_certificates(self):
        if not USE_HTTPS:
            return True
        cert = CERT_DIR / "server.crt"
        key = CERT_DIR / "server.key"
        if cert.is_file() and key.is_file():
            return True
        try:
            build_certs(CERT_DIR, HOSTNAME)
        except Exception as exc:
            messagebox.showerror("Certificate error", f"Could not create the HTTPS certificate:\n{exc}")
            return False
        messagebox.showinfo(
            "Certificate created",
            "A local HTTPS certificate was created.\n\n"
            f"Trust it on teacher phones by installing:\n{CERT_DIR / 'schoolresult-ca.crt'}\n\n"
            "A QR code can open the site but cannot install certificate trust.",
        )
        return True

    def start_server(self, quiet=False):
        if health():
            if not quiet:
                messagebox.showinfo("Already running", "The CHERITH SCHOOLS server is already running.")
            return
        if not self.ensure_certificates():
            return
        try:
            self.process = spawn_hidden(server_command())
        except OSError as exc:
            messagebox.showerror("Could not start", f"The server could not start:\n{exc}")
            return
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        PID_FILE.write_text(json.dumps({"pid": self.process.pid, "started": time.time()}), encoding="utf-8")
        for _ in range(30):
            time.sleep(0.5)
            if health():
                if not quiet:
                    messagebox.showinfo("Server started", f"CHERITH SCHOOLS is available at:\n{base_url()}/")
                self.refresh()
                return
        messagebox.showerror(
            "Server did not start",
            "The server did not answer within 15 seconds. Open View logs to see the error.",
        )

    def stop_server(self, quiet=False):
        pid = read_pid()
        if pid:
            kill_pid(pid)
        if self.process is not None:
            try:
                self.process.terminate()
            except OSError:
                pass
            self.process = None
        try:
            PID_FILE.unlink(missing_ok=True)
        except OSError:
            pass
        if not quiet:
            messagebox.showinfo("Server stopped", "Teachers can no longer reach CHERITH SCHOOLS until the server is started again.")
        self.refresh()

    def restart_server(self):
        self.stop_server(quiet=True)
        time.sleep(1)
        self.start_server(quiet=True)

    def open_app(self):
        import webbrowser

        webbrowser.open(base_url() + "/")

    def _copy_link(self, text, label):
        self.clipboard_clear()
        self.clipboard_append(text)
        self.update()
        messagebox.showinfo("Copied", f"{label} copied:\n{text}")

    def show_qr(self):
        try:
            import qrcode
            from PIL import ImageTk
        except Exception as exc:
            messagebox.showerror("QR unavailable", f"The QR library could not load:\n{exc}")
            return
        target = base_url() + "/m/"
        image = qrcode.make(target)
        image = image.resize((300, 300))
        window = tk.Toplevel(self)
        window.title("Teacher connection")
        window.configure(bg="#ffffff")
        window.resizable(False, False)
        frame = tk.Frame(window, bg="#ffffff", padx=26, pady=22)
        frame.pack()
        tk.Label(frame, text="Scan once on the school Wi-Fi", bg="#ffffff", fg=NAVY, font=("Segoe UI", 14, "bold")).pack(anchor="w")
        tk.Label(
            frame, text="Open the camera, scan, then add the page to the home screen.",
            bg="#ffffff", fg=MUTED, font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(2, 14))
        photo = ImageTk.PhotoImage(image)
        qr_label = tk.Label(frame, image=photo, bg="#ffffff")
        qr_label.image = photo
        qr_label.pack()
        tk.Label(frame, text=target, bg="#ffffff", fg=BLUE, font=("Consolas", 10, "bold")).pack(pady=(12, 2))
        tk.Label(
            frame,
            text="If the phone warns about the certificate, install the CHERITH SCHOOLS CA from the server's data folder.\n"
                 "The QR code only opens the address; it does not install trust.",
            bg="#ffffff", fg=MUTED, font=("Segoe UI", 8), justify="center", wraplength=340,
        ).pack(pady=(8, 12))
        ttk.Button(frame, text="Open certificate folder", command=lambda: open_path(CERT_DIR)).pack()
        copy_row = tk.Frame(frame, bg="#ffffff")
        copy_row.pack(pady=(10, 0))
        ttk.Button(
            copy_row, text="Copy join link",
            command=lambda: self._copy_link(base_url() + "/m/join/", "Teacher join link"),
        ).pack(side="left", padx=(0, 8))
        ttk.Button(
            copy_row, text="Copy portal link",
            command=lambda: self._copy_link(base_url() + "/m/", "Teacher portal link"),
        ).pack(side="left")
        self.qr_window = window

    def backup_now(self):
        code, output = run_command(server_command(["--backup", "--manual", "--note", "From control panel"]))
        if code == 0:
            messagebox.showinfo("Backup complete", output.strip() or "Backup created.")
            self.refresh()
        else:
            messagebox.showerror("Backup failed", output.strip() or "The backup command failed.")

    def restore_backup(self):
        if health():
            messagebox.showwarning(
                "Stop the server first",
                "Stop the server before restoring so no teacher writes to the database during the restore.",
            )
            return
        path = filedialog.askopenfilename(
            title="Choose a CHERITH SCHOOLS backup",
            initialdir=str(BACKUP_DIR) if BACKUP_DIR.is_dir() else str(ROOT),
            filetypes=[("CHERITH SCHOOLS backup", "schoolresult_*.zip"), ("ZIP archives", "*.zip")],
        )
        if not path:
            return
        if not messagebox.askyesno(
            "Restore this backup?",
            f"{Path(path).name}\n\nThis replaces the current school database and files.\n"
            "A safety copy is taken first. Continue?",
            icon="warning",
        ):
            return
        code, output = run_command(server_command(["--restore", str(path)]))
        if code == 0:
            messagebox.showinfo("Restore complete", output.strip() + "\n\nStart the server when you are ready.")
            self.refresh()
        else:
            messagebox.showerror("Restore failed", output.strip() or "The restore command failed.")

    def open_logs(self):
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        log_file = LOG_DIR / "server.log"
        if log_file.is_file() and os.name == "nt":
            os.startfile(str(log_file))
        else:
            open_path(LOG_DIR)

    def toggle_startup(self):
        if os.name != "nt":
            messagebox.showinfo("Windows only", "Auto-start is managed by Windows Task Scheduler.")
            return
        task = "SchoolResult Server"
        query = subprocess.run(
            ["schtasks", "/Query", "/TN", task],
            capture_output=True, text=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if query.returncode == 0:
            subprocess.run(
                ["schtasks", "/Delete", "/TN", task, "/F"],
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            messagebox.showinfo("Auto-start disabled", "CHERITH SCHOOLS will no longer start when this PC signs in.")
            return
        if getattr(sys, "frozen", False):
            target = f'"{sys.executable}" --server'
        else:
            target = f'"{sys.executable}" "{ROOT / "tools" / "run_server.py"}"'
        result = subprocess.run(
            [
                "schtasks", "/Create", "/TN", task, "/SC", "ONLOGON", "/RL", "HIGHEST",
                "/TR", target, "/F",
            ],
            capture_output=True, text=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if result.returncode == 0:
            messagebox.showinfo("Auto-start enabled", "The server will start when this Windows account signs in.")
        else:
            messagebox.showerror("Could not enable auto-start", (result.stderr or result.stdout or "").strip())


def main():
    if "--server" in sys.argv:
        sys.argv = [arg for arg in sys.argv if arg != "--server"]
        from tools.run_server import main as server_main

        raise SystemExit(server_main())
    if "--autostart" in sys.argv:
        app = Panel()
        app.after(800, lambda: app.start_server(quiet=True))
        app.mainloop()
        return
    app = Panel()
    app.mainloop()


if __name__ == "__main__":
    main()
