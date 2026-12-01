import subprocess
import threading
import webbrowser
import tkinter as tk
from tkinter import ttk, messagebox

VERSION = "0.1.0"
NO_WINDOW = 0x08000000  # hides the console flash on Windows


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


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"V9P Updater {VERSION}")
        self.geometry("860x480")
        self.apps = []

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

        cols = ("name", "current", "available", "source")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", selectmode="extended")
        for c, w in zip(cols, (360, 130, 130, 120)):
            self.tree.heading(c, text=c.capitalize())
            self.tree.column(c, width=w)
        self.tree.pack(fill="both", expand=True, padx=10)

        self.status = tk.StringVar(value="Ready. Click Scan for updates.")
        ttk.Label(self, textvariable=self.status).pack(fill="x", padx=10, pady=6)

    def set_busy(self, busy):
        state = "disabled" if busy else "normal"
        for b in (self.scan_btn, self.update_btn, self.all_btn, self.page_btn):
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


if __name__ == "__main__":
    App().mainloop()
