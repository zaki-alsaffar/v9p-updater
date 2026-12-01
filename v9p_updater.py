import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.request
import webbrowser
import tkinter as tk
from tkinter import ttk, messagebox

VERSION = "0.2.0"
GITHUB_USER = "zaki-alsaffar"
GITHUB_REPO = "v9p-updater"
EXE_NAME = "V9PUpdater.exe"
NO_WINDOW = 0x08000000  # hides the console flash on Windows
SETTINGS_FILE = os.path.join(
    os.environ.get("APPDATA", os.path.expanduser("~")), "V9PUpdater", "settings.json"
)

LIGHT = {"bg": "#f0f0f0", "fg": "#000000", "field": "#ffffff", "select": "#cce4f7"}
DARK = {"bg": "#202124", "fg": "#e8eaed", "field": "#2b2d31", "select": "#3d5a80"}


def load_settings():
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_settings(data):
    try:
        os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        pass


def version_tuple(text):
    parts = []
    for piece in text.strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def run_winget(args):
    """Run winget and return its text output."""
    result = subprocess.run(
        ["winget"] + args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=NO_WINDOW,
    )
    return result.stdout


def parse_upgrade_table(text):
    """Turn the winget upgrade table into a list of dicts."""
    lines = [l for l in text.splitlines() if l.strip()]
    header_index = None
    for i, line in enumerate(lines):
        if line.startswith("Name") and "Id" in line and "Version" in line:
            header_index = i
            break
    if header_index is None:
        return []

    header = lines[header_index]
    col_id = header.index("Id")
    col_version = header.index("Version")
    col_available = header.index("Available")
    col_source = header.find("Source")

    apps = []
    for line in lines[header_index + 2:]:
        if line.startswith("---") or "upgrades available" in line:
            continue
        if len(line) < col_available:
            continue
        name = line[:col_id].strip()
        app_id = line[col_id:col_version].strip()
        current = line[col_version:col_available].strip()
        if col_source > 0:
            available = line[col_available:col_source].strip()
            source = line[col_source:].strip()
        else:
            available = line[col_available:].strip()
            source = ""
        if name and app_id:
            apps.append(
                {
                    "name": name,
                    "id": app_id,
                    "current": current,
                    "available": available,
                    "source": source,
                }
            )
    return apps


def download_page(app):
    """Best guess at where to get the update by hand."""
    if app["source"].lower() == "msstore":
        return "https://apps.microsoft.com/search?query=" + app["name"].replace(" ", "%20")
    return "https://winget.run/search?query=" + app["name"].replace(" ", "%20")


def latest_release():
    """Ask GitHub for the newest release. Returns (version, exe_url, page_url)."""
    url = f"https://api.github.com/repos/{GITHUB_USER}/{GITHUB_REPO}/releases/latest"
    req = urllib.request.Request(url, headers={"User-Agent": "V9PUpdater"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    exe_url = None
    for asset in data.get("assets", []):
        if asset.get("name", "").lower() == EXE_NAME.lower():
            exe_url = asset.get("browser_download_url")
    return data.get("tag_name", "0"), exe_url, data.get("html_url", "")


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"V9P Updater {VERSION}")
        self.geometry("860x480")
        self.apps = []
        self.settings = load_settings()
        self.dark = tk.BooleanVar(value=self.settings.get("dark", False))
        self.style = ttk.Style(self)
        self.style.theme_use("clam")

        top = ttk.Frame(self)
        top.pack(fill="x", padx=10, pady=8)
        self.scan_btn = ttk.Button(top, text="Scan for updates", command=self.scan)
        self.scan_btn.pack(side="left")
        self.update_btn = ttk.Button(top, text="Update selected", command=self.update_selected)
        self.update_btn.pack(side="left", padx=6)
        self.all_btn = ttk.Button(top, text="Update all", command=self.update_all)
        self.all_btn.pack(side="left")
        self.page_btn = ttk.Button(top, text="Open download page", command=self.open_page)
        self.page_btn.pack(side="left", padx=6)

        # Settings button on the right, with a drop-down menu
        self.menu = tk.Menu(self, tearoff=0)
        self.menu.add_checkbutton(label="Dark theme", variable=self.dark, command=self.toggle_theme)
        self.menu.add_separator()
        self.menu.add_command(label="Check for V9P Updater update", command=self.check_self_update)
        self.settings_btn = ttk.Button(top, text="Settings \u25be", command=self.show_menu)
        self.settings_btn.pack(side="right")

        cols = ("name", "current", "available", "source")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", selectmode="extended")
        for c, w in zip(cols, (360, 130, 130, 120)):
            self.tree.heading(c, text=c.capitalize())
            self.tree.column(c, width=w)
        self.tree.pack(fill="both", expand=True, padx=10)

        self.status = tk.StringVar(value="Ready. Click Scan for updates.")
        ttk.Label(self, textvariable=self.status).pack(fill="x", padx=10, pady=6)

        self.apply_theme()

    # ---------- theme ----------
    def apply_theme(self):
        c = DARK if self.dark.get() else LIGHT
        self.configure(bg=c["bg"])
        s = self.style
        s.configure(".", background=c["bg"], foreground=c["fg"], fieldbackground=c["field"])
        s.configure("TFrame", background=c["bg"])
        s.configure("TLabel", background=c["bg"], foreground=c["fg"])
        s.configure("TButton", background=c["field"], foreground=c["fg"])
        s.map("TButton", background=[("active", c["select"])])
        s.configure("Treeview", background=c["field"], foreground=c["fg"], fieldbackground=c["field"])
        s.configure("Treeview.Heading", background=c["bg"], foreground=c["fg"])
        s.map("Treeview", background=[("selected", c["select"])], foreground=[("selected", c["fg"])])
        self.menu.configure(bg=c["field"], fg=c["fg"], activebackground=c["select"], activeforeground=c["fg"])

    def toggle_theme(self):
        self.apply_theme()
        self.settings["dark"] = self.dark.get()
        save_settings(self.settings)

    def show_menu(self):
        x = self.settings_btn.winfo_rootx()
        y = self.settings_btn.winfo_rooty() + self.settings_btn.winfo_height()
        self.menu.tk_popup(x, y)

    # ---------- scanning and updating apps ----------
    def set_busy(self, busy):
        state = "disabled" if busy else "normal"
        for b in (self.scan_btn, self.update_btn, self.all_btn, self.page_btn, self.settings_btn):
            b.config(state=state)

    def scan(self):
        self.set_busy(True)
        self.status.set("Scanning with winget, this can take a minute...")
        threading.Thread(target=self._scan_worker, daemon=True).start()

    def _scan_worker(self):
        try:
            text = run_winget(["upgrade", "--include-unknown", "--accept-source-agreements"])
            self.apps = parse_upgrade_table(text)
        except FileNotFoundError:
            self.after(0, lambda: messagebox.showerror("winget missing", "winget was not found. Install App Installer from the Microsoft Store."))
            self.apps = []
        self.after(0, self._scan_done)

    def _scan_done(self):
        self.tree.delete(*self.tree.get_children())
        for i, a in enumerate(self.apps):
            self.tree.insert("", "end", iid=str(i), values=(a["name"], a["current"], a["available"], a["source"]))
        self.status.set(f"Found {len(self.apps)} app(s) with updates.")
        self.set_busy(False)

    def selected_apps(self):
        return [self.apps[int(i)] for i in self.tree.selection()]

    def update_selected(self):
        chosen = self.selected_apps()
        if not chosen:
            messagebox.showinfo("Nothing selected", "Select one or more apps first.")
            return
        self._run_updates(chosen)

    def update_all(self):
        if self.apps:
            self._run_updates(self.apps)

    def _run_updates(self, chosen):
        self.set_busy(True)
        threading.Thread(target=self._update_worker, args=(chosen,), daemon=True).start()

    def _update_worker(self, chosen):
        failed = []
        for n, app in enumerate(chosen, 1):
            self.after(0, lambda a=app, n=n: self.status.set(f"Updating {a['name']} ({n}/{len(chosen)})..."))
            out = run_winget(["upgrade", "--id", app["id"], "--silent", "--accept-package-agreements", "--accept-source-agreements"])
            if "Successfully installed" not in out:
                failed.append(app)
        self.after(0, lambda: self._update_done(failed))

    def _update_done(self, failed):
        self.set_busy(False)
        if failed:
            names = ", ".join(a["name"] for a in failed)
            self.status.set(f"Could not update: {names}. Select one and click Open download page.")
        else:
            self.status.set("All selected updates finished. Click Scan to refresh.")

    def open_page(self):
        chosen = self.selected_apps()
        if not chosen:
            messagebox.showinfo("Nothing selected", "Select an app first.")
            return
        webbrowser.open(download_page(chosen[0]))

    # ---------- self-update ----------
    def check_self_update(self):
        self.set_busy(True)
        self.status.set("Checking GitHub for a newer V9P Updater...")
        threading.Thread(target=self._self_check_worker, daemon=True).start()

    def _self_check_worker(self):
        try:
            tag, exe_url, page = latest_release()
        except Exception as e:
            self.after(0, lambda: self._self_check_failed(str(e)))
            return
        self.after(0, lambda: self._self_check_done(tag, exe_url, page))

    def _self_check_failed(self, reason):
        self.set_busy(False)
        self.status.set("Could not reach GitHub.")
        messagebox.showerror("Update check failed", f"Could not check GitHub:\n{reason}")

    def _self_check_done(self, tag, exe_url, page):
        self.set_busy(False)
        if version_tuple(tag) <= version_tuple(VERSION):
            self.status.set(f"V9P Updater {VERSION} is up to date.")
            messagebox.showinfo("Up to date", f"You have the newest version ({VERSION}).")
            return
        self.status.set(f"New version {tag} is available.")
        if not getattr(sys, "frozen", False) or not exe_url:
            if messagebox.askyesno("Update available", f"Version {tag} is available.\nOpen the download page?"):
                webbrowser.open(page or f"https://github.com/{GITHUB_USER}/{GITHUB_REPO}/releases")
            return
        if messagebox.askyesno("Update available", f"Version {tag} is available (you have {VERSION}).\nDownload and install it now?"):
            self.set_busy(True)
            self.status.set("Downloading the new version...")
            threading.Thread(target=self._self_update_worker, args=(exe_url,), daemon=True).start()

    def _self_update_worker(self, exe_url):
        try:
            new_path = os.path.join(tempfile.gettempdir(), "V9PUpdater_new.exe")
            urllib.request.urlretrieve(exe_url, new_path)
            current = sys.executable
            bat = os.path.join(tempfile.gettempdir(), "v9p_swap.bat")
            with open(bat, "w") as f:
                f.write("@echo off\n")
                f.write("ping 127.0.0.1 -n 3 >nul\n")
                f.write(f'move /Y "{new_path}" "{current}"\n')
                f.write(f'start "" "{current}"\n')
                f.write('del "%~f0"\n')
            subprocess.Popen(["cmd", "/c", bat], creationflags=NO_WINDOW)
            self.after(0, self.destroy)
        except Exception as e:
            self.after(0, lambda: self._self_update_failed(str(e)))

    def _self_update_failed(self, reason):
        self.set_busy(False)
        self.status.set("Update failed.")
        messagebox.showerror("Update failed", f"Could not install the update:\n{reason}")


if __name__ == "__main__":
    App().mainloop()
