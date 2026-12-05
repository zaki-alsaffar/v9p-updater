import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
import webbrowser
import winreg
import tkinter as tk
from tkinter import messagebox

import customtkinter as ctk
import pystray
from PIL import Image, ImageDraw

VERSION = "1.2612.051"
GITHUB_USER = "zaki-alsaffar"
GITHUB_REPO = "v9p-updater"
EXE_NAME = "V9PUpdater.exe"
APP_NAME = "V9PUpdater"
NO_WINDOW = 0x08000000  # hides the console flash on Windows

INSTALL_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Programs", APP_NAME)
INSTALL_EXE = os.path.join(INSTALL_DIR, EXE_NAME)
SETTINGS_FILE = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP_NAME, "settings.json")
STARTUP_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
START_MENU_DIR = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs")

ACCENT = "#4f8cff"


# ---------- settings ----------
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


# ---------- versions ----------
def version_tuple(text):
    parts = []
    for piece in text.strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def latest_release():
    """Ask GitHub for the newest release. Returns (version, exe_url, page_url)."""
    url = f"https://api.github.com/repos/{GITHUB_USER}/{GITHUB_REPO}/releases/latest"
    req = urllib.request.Request(url, headers={"User-Agent": APP_NAME})
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    exe_url = None
    for asset in data.get("assets", []):
        if asset.get("name", "").lower() == EXE_NAME.lower():
            exe_url = asset.get("browser_download_url")
    return data.get("tag_name", "0"), exe_url, data.get("html_url", "")


# ---------- self-install ----------
def is_frozen():
    return getattr(sys, "frozen", False)


def running_from_install_dir():
    return os.path.normcase(os.path.abspath(sys.executable)) == os.path.normcase(INSTALL_EXE)


def make_start_menu_shortcut():
    """Create a Start menu shortcut using a tiny PowerShell command."""
    try:
        link = os.path.join(START_MENU_DIR, "V9P Updater.lnk")
        ps = (
            "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
            "$s.TargetPath='%s';$s.Save()" % (link, INSTALL_EXE)
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=NO_WINDOW, timeout=30)
    except Exception:
        pass


def set_startup(enabled):
    """Add or remove the app from the Windows startup list (current user only)."""
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_KEY, 0, winreg.KEY_SET_VALUE)
        if enabled:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, f'"{INSTALL_EXE}" --tray')
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                pass
        winreg.CloseKey(key)
    except Exception:
        pass


def install_and_relaunch():
    """First run from anywhere else: copy to the app files folder, then start that copy."""
    os.makedirs(INSTALL_DIR, exist_ok=True)
    shutil.copy2(sys.executable, INSTALL_EXE)
    make_start_menu_shortcut()
    settings = load_settings()
    if settings.get("startup", True):
        set_startup(True)
    subprocess.Popen([INSTALL_EXE], creationflags=NO_WINDOW)


# ---------- winget ----------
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
            apps.append({"name": name, "id": app_id, "current": current, "available": available, "source": source})
    return apps


def download_page(app):
    """Best guess at where to get the update by hand."""
    if app["source"].lower() == "msstore":
        return "https://apps.microsoft.com/search?query=" + app["name"].replace(" ", "%20")
    return "https://winget.run/search?query=" + app["name"].replace(" ", "%20")


# ---------- tray icon picture ----------
def make_icon_image():
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((4, 4, 60, 60), radius=14, fill=ACCENT)
    d.polygon([(32, 14), (48, 34), (38, 34), (38, 50), (26, 50), (26, 34), (16, 34)], fill="white")
    return img


class App(ctk.CTk):
    def __init__(self, start_hidden=False):
        super().__init__()
        self.settings = load_settings()
        self.apps = []
        self.rows = {}          # app index -> row widgets
        self.selected = set()   # chosen app indexes
        self.tray = None
        self.really_quit = False

        ctk.set_default_color_theme("blue")
        ctk.set_appearance_mode("dark" if self.settings.get("dark", True) else "light")

        self.title(f"V9P Updater {VERSION}")
        self.geometry("900x560")
        self.minsize(760, 440)
        self.protocol("WM_DELETE_WINDOW", self.hide_to_tray)

        self.build_ui()
        self.start_tray()

        if start_hidden:
            self.withdraw()
        # check for our own update every time the app starts
        threading.Thread(target=self._startup_check_worker, daemon=True).start()

    # ---------- layout ----------
    def build_ui(self):
        header = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        header.pack(fill="x", padx=18, pady=(16, 6))
        ctk.CTkLabel(header, text="V9P Updater", font=ctk.CTkFont(size=24, weight="bold")).pack(side="left")
        ctk.CTkLabel(header, text=f"  v{VERSION}", text_color="gray").pack(side="left", pady=(8, 0))

        self.settings_btn = ctk.CTkButton(header, text="Settings  \u25be", width=110, corner_radius=10, command=self.show_menu)
        self.settings_btn.pack(side="right")

        bar = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        bar.pack(fill="x", padx=18, pady=6)
        self.scan_btn = ctk.CTkButton(bar, text="Scan for updates", corner_radius=10, command=self.scan)
        self.scan_btn.pack(side="left")
        self.update_btn = ctk.CTkButton(bar, text="Update selected", corner_radius=10, command=self.update_selected)
        self.update_btn.pack(side="left", padx=8)
        self.all_btn = ctk.CTkButton(bar, text="Update all", corner_radius=10, command=self.update_all)
        self.all_btn.pack(side="left")
        self.page_btn = ctk.CTkButton(bar, text="Open download page", corner_radius=10, fg_color="transparent", border_width=1, command=self.open_page)
        self.page_btn.pack(side="left", padx=8)

        self.list_frame = ctk.CTkScrollableFrame(self, corner_radius=12)
        self.list_frame.pack(fill="both", expand=True, padx=18, pady=8)

        self.status = ctk.CTkLabel(self, text="Ready. Click Scan for updates.", anchor="w")
        self.status.pack(fill="x", padx=22, pady=(2, 14))

        # Settings drop-down menu
        self.menu = tk.Menu(self, tearoff=0)
        self.dark_var = tk.BooleanVar(value=self.settings.get("dark", True))
        self.startup_var = tk.BooleanVar(value=self.settings.get("startup", True))
        self.menu.add_checkbutton(label="Dark theme", variable=self.dark_var, command=self.toggle_theme)
        self.menu.add_checkbutton(label="Start with Windows", variable=self.startup_var, command=self.toggle_startup)
        self.menu.add_separator()
        self.menu.add_command(label="Check for V9P Updater update", command=self.manual_update_check)

    def show_menu(self):
        x = self.settings_btn.winfo_rootx()
        y = self.settings_btn.winfo_rooty() + self.settings_btn.winfo_height()
        self.menu.tk_popup(x, y)

    def toggle_theme(self):
        ctk.set_appearance_mode("dark" if self.dark_var.get() else "light")
        self.settings["dark"] = self.dark_var.get()
        save_settings(self.settings)

    def toggle_startup(self):
        self.settings["startup"] = self.startup_var.get()
        save_settings(self.settings)
        set_startup(self.startup_var.get())

    def set_status(self, text):
        self.status.configure(text=text)

    def set_busy(self, busy):
        state = "disabled" if busy else "normal"
        for b in (self.scan_btn, self.update_btn, self.all_btn, self.page_btn, self.settings_btn):
            b.configure(state=state)

    # ---------- app list ----------
    def fill_list(self):
        for child in self.list_frame.winfo_children():
            child.destroy()
        self.rows.clear()
        self.selected.clear()
        if not self.apps:
            ctk.CTkLabel(self.list_frame, text="Everything is up to date.", text_color="gray").pack(pady=30)
            return
        for i, a in enumerate(self.apps):
            row = ctk.CTkFrame(self.list_frame, corner_radius=10)
            row.pack(fill="x", pady=3, padx=2)
            var = tk.BooleanVar(value=False)
            box = ctk.CTkCheckBox(row, text="", width=24, variable=var, command=lambda i=i, v=var: self.toggle_row(i, v))
            box.pack(side="left", padx=(10, 0), pady=8)
            ctk.CTkLabel(row, text=a["name"], anchor="w", font=ctk.CTkFont(weight="bold")).pack(side="left", padx=8)
            ctk.CTkLabel(row, text=f"{a['current']}  \u2192  {a['available']}", text_color="gray").pack(side="right", padx=12)
            if a["source"]:
                ctk.CTkLabel(row, text=a["source"], text_color=ACCENT).pack(side="right", padx=8)
            self.rows[i] = row

    def toggle_row(self, i, var):
        if var.get():
            self.selected.add(i)
        else:
            self.selected.discard(i)

    def selected_apps(self):
        return [self.apps[i] for i in sorted(self.selected)]

    # ---------- scanning and updating apps ----------
    def scan(self):
        self.set_busy(True)
        self.set_status("Scanning with winget, this can take a minute...")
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
        self.fill_list()
        self.set_status(f"Found {len(self.apps)} app(s) with updates.")
        self.set_busy(False)

    def update_selected(self):
        chosen = self.selected_apps()
        if not chosen:
            messagebox.showinfo("Nothing selected", "Tick one or more apps first.")
            return
        self._run_updates(chosen)

    def update_all(self):
        if self.apps:
            self._run_updates(list(self.apps))

    def _run_updates(self, chosen):
        self.set_busy(True)
        threading.Thread(target=self._update_worker, args=(chosen,), daemon=True).start()

    def _update_worker(self, chosen):
        failed = []
        for n, app in enumerate(chosen, 1):
            self.after(0, lambda a=app, n=n: self.set_status(f"Updating {a['name']} ({n}/{len(chosen)})..."))
            out = run_winget(["upgrade", "--id", app["id"], "--silent", "--accept-package-agreements", "--accept-source-agreements"])
            if "Successfully installed" not in out:
                failed.append(app)
        self.after(0, lambda: self._update_done(failed))

    def _update_done(self, failed):
        self.set_busy(False)
        if failed:
            names = ", ".join(a["name"] for a in failed)
            self.set_status(f"Could not update: {names}. Tick one and click Open download page.")
        else:
            self.set_status("All selected updates finished. Click Scan to refresh.")

    def open_page(self):
        chosen = self.selected_apps()
        if not chosen:
            messagebox.showinfo("Nothing selected", "Tick an app first.")
            return
        webbrowser.open(download_page(chosen[0]))

    # ---------- tray ----------
    def start_tray(self):
        menu = pystray.Menu(
            pystray.MenuItem("Open V9P Updater", lambda: self.after(0, self.show_window), default=True),
            pystray.MenuItem("Check for updates", lambda: self.after(0, self.manual_update_check)),
            pystray.MenuItem("Quit", lambda: self.after(0, self.quit_app)),
        )
        self.tray = pystray.Icon(APP_NAME, make_icon_image(), "V9P Updater", menu)
        threading.Thread(target=self.tray.run, daemon=True).start()

    def show_window(self):
        self.deiconify()
        self.lift()
        self.focus_force()

    def hide_to_tray(self):
        self.withdraw()

    def quit_app(self):
        self.really_quit = True
        try:
            if self.tray:
                self.tray.stop()
        except Exception:
            pass
        self.destroy()

    # ---------- own update: check on every start ----------
    def _startup_check_worker(self):
        try:
            tag, exe_url, page = latest_release()
        except Exception:
            return  # no internet or no release yet: stay quiet
        if version_tuple(tag) > version_tuple(VERSION):
            self.after(0, lambda: self.show_update_popup(tag, exe_url, page))

    def manual_update_check(self):
        self.set_status("Checking GitHub for a newer V9P Updater...")
        threading.Thread(target=self._manual_check_worker, daemon=True).start()

    def _manual_check_worker(self):
        try:
            tag, exe_url, page = latest_release()
        except Exception as e:
            self.after(0, lambda: self.set_status(f"Could not reach GitHub: {e}"))
            return
        if version_tuple(tag) > version_tuple(VERSION):
            self.after(0, lambda: self.show_update_popup(tag, exe_url, page))
        else:
            self.after(0, lambda: self.set_status(f"V9P Updater {VERSION} is up to date."))

    def show_update_popup(self, tag, exe_url, page):
        """Small popup at the bottom right with two choices."""
        popup = ctk.CTkToplevel(self)
        popup.title("Update available")
        popup.attributes("-topmost", True)
        popup.resizable(False, False)
        w, h = 340, 170
        x = self.winfo_screenwidth() - w - 20
        y = self.winfo_screenheight() - h - 70
        popup.geometry(f"{w}x{h}+{x}+{y}")

        ctk.CTkLabel(popup, text="New version available", font=ctk.CTkFont(size=16, weight="bold")).pack(pady=(16, 2))
        ctk.CTkLabel(popup, text=f"{tag}  (you have {VERSION})", text_color="gray").pack()

        buttons = ctk.CTkFrame(popup, fg_color="transparent")
        buttons.pack(pady=18)

        def install():
            popup.destroy()
            self.show_window()
            self.start_self_update(exe_url, page)

        ctk.CTkButton(buttons, text="Download and install", corner_radius=10, command=install).pack(side="left", padx=6)
        ctk.CTkButton(buttons, text="Skip for now", corner_radius=10, fg_color="transparent", border_width=1, command=popup.destroy).pack(side="left", padx=6)

    def start_self_update(self, exe_url, page):
        if not is_frozen() or not exe_url:
            webbrowser.open(page or f"https://github.com/{GITHUB_USER}/{GITHUB_REPO}/releases")
            return
        self.set_busy(True)
        self.set_status("Downloading the new version...")
        threading.Thread(target=self._self_update_worker, args=(exe_url,), daemon=True).start()

    def _self_update_worker(self, exe_url):
        try:
            new_path = os.path.join(tempfile.gettempdir(), "V9PUpdater_new.exe")
            urllib.request.urlretrieve(exe_url, new_path)
            target = INSTALL_EXE if os.path.exists(INSTALL_EXE) else sys.executable
            bat = os.path.join(tempfile.gettempdir(), "v9p_swap.bat")
            with open(bat, "w") as f:
                f.write("@echo off\n")
                f.write("ping 127.0.0.1 -n 4 >nul\n")
                f.write(f'move /Y "{new_path}" "{target}"\n')
                f.write(f'start "" "{target}"\n')
                f.write('del "%~f0"\n')
            subprocess.Popen(["cmd", "/c", bat], creationflags=NO_WINDOW)
            self.after(0, self.quit_app)
        except Exception as e:
            self.after(0, lambda: (self.set_busy(False), self.set_status(f"Update failed: {e}")))


# ---------- start-up ----------
def main():
    # Installed copy, or running as plain .py while testing: just start.
    # Any other exe location: install first, then start the installed copy.
    if is_frozen() and not running_from_install_dir():
        try:
            install_and_relaunch()
            return
        except Exception as e:
            messagebox.showerror("Install failed", f"Could not install to the app files folder:\n{e}\n\nThe app will run from here instead.")

    start_hidden = "--tray" in sys.argv
    App(start_hidden=start_hidden).mainloop()


if __name__ == "__main__":
    main()
