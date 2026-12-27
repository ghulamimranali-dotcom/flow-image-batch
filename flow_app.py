from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from flow_bot import load_prompts, run_batch

APP_BG = "#101827"
PANEL = "#1b293b"
ACCENT = "#55d6be"
TEXT = "#edf4ff"
MUTED = "#9db0c8"
FIELD = "#142235"
LINE = "#30445d"
BOT_PROFILE_ROOT = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "FlowImageBatch" / "ChromeProfiles"
FLOW_URL = "https://flow.google.com/"


def _active_debug_endpoint(profile_dir: Path):
    """Read Chrome's direct WebSocket endpoint after remote debugging is enabled."""
    active_port = profile_dir / "DevToolsActivePort"
    if not active_port.exists():
        return None
    try:
        # Chrome 144+ can expose the browser WebSocket without /json/version.
        # Use the path Chrome publishes instead of Playwright's HTTP discovery.
        lines = [line.strip() for line in active_port.read_text(encoding="utf-8").splitlines() if line.strip()]
        port = int(lines[0])
        path = lines[1] if len(lines) > 1 else ""
        if not (1 <= port <= 65535) or not path.startswith("/"):
            return None
        return f"ws://127.0.0.1:{port}{path}"
    except (ValueError, OSError, IndexError):
        return None


def _open_chrome_session(profile_dir: Path, chrome_path: Path) -> None:
    """Open normal Chrome; user enables debugging only after signing in."""
    profile_dir.mkdir(parents=True, exist_ok=True)
    command = [
        str(chrome_path),
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        FLOW_URL,
        "chrome://inspect/#remote-debugging",
    ]
    subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def chrome_paths():
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    roots = [local / "Google/Chrome/User Data", Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "Google/Chrome/Application/chrome.exe",
             Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)")) / "Google/Chrome/Application/chrome.exe"]
    user_data = roots[0]
    chrome = next((p for p in roots[1:] if p.exists()), Path("chrome.exe"))
    profiles = []
    local_state = user_data / "Local State"
    if local_state.exists():
        try:
            cache = json.loads(local_state.read_text(encoding="utf-8"))
            info = cache.get("profile", {}).get("info_cache", {})
            profiles = [(folder, item.get("name", folder)) for folder, item in info.items()]
        except Exception:
            pass
    if not profiles:
        profiles = [("Default", "Default")]
    return user_data, chrome, profiles


class App:
    def __init__(self, root):
        self.root = root
        root.title("Flow Image Batch")
        root.geometry("780x660")
        root.minsize(700, 610)
        root.configure(bg=APP_BG)
        self.events = queue.Queue()
        self.pending_run = None
        self.src = tk.StringVar()
        self.out = tk.StringVar()
        self.user_data, self.chrome, self.profiles = chrome_paths()
        self.profile_name = tk.StringVar(value=self.profiles[0][1])
        self._build()
        root.after(150, self._poll)

    def _build(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground="#26364a", background="#26364a", foreground=TEXT)
        frame = tk.Frame(self.root, bg=APP_BG, padx=34, pady=28)
        frame.pack(fill="both", expand=True)
        hero = tk.Frame(frame, bg=APP_BG)
        hero.pack(fill="x", pady=(0, 22))
        logo = tk.Canvas(hero, width=48, height=48, bg=APP_BG, highlightthickness=0)
        logo.pack(side="left", padx=(0, 13))
        logo.create_oval(3, 3, 45, 45, fill="#193b46", outline="#2b827b", width=1)
        logo.create_text(24, 24, text="✦", fill=ACCENT, font=("Segoe UI Symbol", 24, "bold"))
        heading = tk.Frame(hero, bg=APP_BG)
        heading.pack(side="left", fill="x", expand=True)
        tk.Label(heading, text="FLOW STUDIO  /  BATCH GENERATOR", bg=APP_BG, fg=ACCENT, font=("Segoe UI", 9, "bold")).pack(anchor="w")
        tk.Label(heading, text="Turn prompts into a gallery.", bg=APP_BG, fg=TEXT, font=("Segoe UI", 24, "bold")).pack(anchor="w", pady=(3, 1))
        tk.Label(heading, text="A simple, numbered image run powered by Google Flow.", bg=APP_BG, fg=MUTED, font=("Segoe UI", 10)).pack(anchor="w")
        card = tk.Frame(frame, bg=PANEL, padx=22, pady=20, highlightthickness=1, highlightbackground=LINE)
        card.pack(fill="x")
        tk.Label(card, text="01   YOUR INPUTS", bg=PANEL, fg=ACCENT, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 12))
        self._path_row(card, "PROMPT FILE", self.src, self._pick_source, "Browse")
        self._path_row(card, "OUTPUT FOLDER", self.out, self._pick_output, "Browse")
        tk.Label(card, text="BOT CHROME SESSION", bg=PANEL, fg=MUTED, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(12, 5))
        names = [name for _, name in self.profiles]
        self.combo = ttk.Combobox(card, textvariable=self.profile_name, values=names, state="readonly")
        self.combo.pack(fill="x", ipady=5)
        tk.Label(card, text="Separate Chrome session. Sign in and open Flow first. On first run, enable Remote Debugging in the Chrome tab the app opens, then click Continue and approve Chrome's prompt.", bg=PANEL, fg=MUTED, font=("Segoe UI", 9), wraplength=650, justify="left").pack(anchor="w", pady=(7, 0))
        tk.Label(frame, text="02   READY WHEN YOU ARE", bg=APP_BG, fg=ACCENT, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(22, 8))
        status_card = tk.Frame(frame, bg="#152538", padx=15, pady=13, highlightthickness=1, highlightbackground=LINE)
        status_card.pack(fill="x")
        self.dot = tk.Label(status_card, text="●", bg=status_card["bg"], fg=ACCENT, font=("Segoe UI", 12))
        self.dot.pack(side="left", padx=(0, 9))
        self.status = tk.StringVar(value="Ready. Chrome opens normally so you can sign in to Google yourself.")
        tk.Label(status_card, textvariable=self.status, bg=status_card["bg"], fg=TEXT, font=("Segoe UI", 10), wraplength=600, justify="left").pack(side="left", fill="x", expand=True)
        self.start = tk.Button(frame, text="  Start generating   →", command=self._start, bg=ACCENT, fg="#09231f", activebackground="#7ce8d1", relief="flat", font=("Segoe UI", 11, "bold"), padx=18, pady=12, cursor="hand2", borderwidth=0)
        self.start.pack(anchor="w", pady=15)
        self.editor_button = tk.Button(frame, text="Open timeline editor", command=self._open_editor, bg="#26384e", fg=TEXT, activebackground="#405975", relief="flat", font=("Segoe UI", 10, "bold"), padx=14, pady=10, cursor="hand2", borderwidth=0)
        self.editor_button.pack(anchor="w", pady=(0, 4))
        tk.Label(frame, text="Chrome stays visible   ·   Images save with sequential numbers", bg=APP_BG, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", side="bottom", pady=(8, 0))

    def _open_editor(self):
        from timeline_editor import TimelineEditor
        folder = self.out.get()
        if not folder and self.src.get(): folder = str(Path(self.src.get()).parent / "flow_images")
        TimelineEditor(self.root, folder)

    def _path_row(self, parent, label, variable, command, button):
        tk.Label(parent, text=label, bg=PANEL, fg=MUTED, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 5))
        row = tk.Frame(parent, bg=PANEL)
        row.pack(fill="x", pady=(0, 7))
        entry = tk.Entry(row, textvariable=variable, bg=FIELD, fg=TEXT, insertbackground=ACCENT, relief="flat", font=("Segoe UI", 10), highlightthickness=1, highlightbackground=LINE, highlightcolor=ACCENT)
        entry.pack(side="left", fill="x", expand=True, ipady=9, padx=(0, 9))
        tk.Button(row, text=button, command=command, bg="#30435a", fg=TEXT, activebackground="#405975", relief="flat", padx=15, pady=8, cursor="hand2", borderwidth=0).pack(side="right")

    def _pick_source(self):
        path = filedialog.askopenfilename(filetypes=[("Prompt files", "*.txt *.md *.csv *.docx"), ("All files", "*.*")])
        if path:
            self.src.set(path)
            if not self.out.get(): self.out.set(str(Path(path).parent / "flow_images"))

    def _pick_output(self):
        path = filedialog.askdirectory()
        if path: self.out.set(path)

    def _start(self):
        source = Path(self.src.get())
        if not source.exists():
            messagebox.showerror("Choose prompts", "Select an existing prompt file first."); return
        try:
            count = len(load_prompts(source))
            if not count: raise ValueError("No prompts found in that file.")
        except Exception as exc:
            messagebox.showerror("Prompt file problem", str(exc)); return
        folder, profile_label = next((f, n) for f, n in self.profiles if n == self.profile_name.get())
        self.start.config(state="disabled")
        self.status.set(f"Opening normal Chrome for {profile_label}…")
        bot_profile = BOT_PROFILE_ROOT / f"{folder}_normal"
        try:
            _open_chrome_session(bot_profile, self.chrome)
        except Exception as exc:
            self.status.set("Could not open the Chrome session.")
            self.start.config(state="normal", text="Start generating", command=self._start)
            messagebox.showerror("Chrome could not start", str(exc))
            return
        self.pending_run = (source, Path(self.out.get() or (source.parent / "flow_images")), bot_profile)
        self.status.set("Sign in and open Flow in Chrome. On first run, enable Remote Debugging in its inspect tab, then click Continue.")
        self.start.config(state="normal", text="Continue in Flow   →", command=self._continue)

    def _continue(self):
        if not self.pending_run:
            return
        source, output, profile_dir = self.pending_run
        debug_endpoint = _active_debug_endpoint(profile_dir)
        if debug_endpoint is None:
            self.status.set("Remote Debugging is not enabled yet. Open chrome://inspect/#remote-debugging in the bot Chrome window, enable it, then click Continue again.")
            messagebox.showinfo("Enable Chrome remote debugging", "In the Chrome window opened by the app, open the Remote Debugging tab and enable it. Then click Continue again. Chrome may ask you to approve the app's connection.")
            return
        self.pending_run = None
        self.start.config(state="disabled", text="Generating…")
        self.status.set("Connecting to Flow. Approve Chrome's remote debugging prompt if it appears…")
        thread = threading.Thread(target=self._worker, args=(source, output, debug_endpoint), daemon=True)
        thread.start()

    def _worker(self, source, output, debug_endpoint):
        try:
            from flow_bot import run_batch
            run_batch(source, output, debug_endpoint,
                      status=lambda s: self.events.put(("status", s)))
        except Exception as exc:
            self.events.put(("error", str(exc)))
        finally:
            self.events.put(("done", ""))

    def _poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "status": self.status.set(value)
                elif kind == "error": self.status.set("Stopped: " + value)
                elif kind == "done":
                    self.pending_run = None
                    self.start.config(state="normal", text="Start generating", command=self._start)
        except queue.Empty:
            pass
        self.root.after(150, self._poll)


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()

