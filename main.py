#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Rclone GUI for Yandex Disk (Linux-friendly, works on BlackArch/Arch)

Features in this first cut:
- Detect or create the rclone remote (defaults to "yandex_disk").
- Browse remote folders (Yandex Disk) and choose specific subfolders to sync.
- Pick local target folders for each selected remote folder.
- Maintain a list of sync "pairs" (remote->local).
- Preview (dry-run) what will change before applying (per pair or for all).
- Right-click context menu on pairs: Preview, Init (resync), Sync now, Remove.
- Extra rclone options: include/exclude, include-from/exclude-from, bwlimit, transfers/checkers.
- Shows raw rclone output (verbose) so you can audit exactly what will run.

Notes:
- The app shells out to `rclone` via subprocess. Ensure rclone is installed,and
  you have a configured remote (the app can help you create one).
- Parsing rclone output reliably across versions is tricky, so we display the
  raw log from `-vv` for full transparency.
- For large folders, remote browsing uses `rclone lsf` lazily per path.

Planned (can be added next):
- Scheduling via systemd user timers.
- Encrypted remotes (crypt) quick-wizard.
- One-click mount/unmount using rclone mount (separate process).
"""

import os
import queue
import shlex
import subprocess
import threading
import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk, filedialog, messagebox
from typing import List, Tuple, Optional, Dict, Any

# New modules for persistence and rclone wrappers
import config_manager
import rclone_service

# ---------------------------- Utilities ----------------------------

RCLONE_BIN = os.environ.get("RCLONE_BIN", "rclone")
DEFAULT_REMOTE_NAME = os.environ.get("RCLONE_REMOTE", "yandex_disk")


def run_cmd(args: List[str], capture: bool = True, cwd: Optional[str] = None, env: Optional[dict] = None) -> Tuple[
    int, str, str]:
    """Run a command and return (code, stdout, stderr)."""
    try:
        proc = subprocess.Popen(args, stdout=subprocess.PIPE if capture else None,
                                stderr=subprocess.PIPE if capture else None,
                                cwd=cwd, env=env, text=True
                                )
        out, err = proc.communicate()
        return proc.returncode, out or "", err or ""
    except FileNotFoundError:
        return 127, "", f"Command not found: {args[0]}"


def have_rclone() -> bool:
    code, _, _ = run_cmd([RCLONE_BIN, "version"])  # not capturing version text
    return code == 0


def rclone_config_file() -> Optional[str]:
    code, out, _ = run_cmd([RCLONE_BIN, "config", "file"])  # prints path lines
    if code != 0:
        return None
    for line in out.splitlines():
        line = line.strip()
        if line and os.path.exists(line):
            return line
    # rclone prints: "Configuration file is stored at: /path/to/rclone.conf"
    for line in out.splitlines():
        if ":" in line:
            cand = line.split(":", 1)[1].strip()
            if os.path.exists(cand):
                return cand
    return None


# Bridge to rclone_service for listings

def list_remotes() -> List[str]:
    return rclone_service.list_remotes()


def lsf_dirs(remote: str, path: str) -> Tuple[int, List[str], str]:
    code, dirs, err = rclone_service.lsf(remote, path, dirs_only=True)
    return code, dirs, err


def lsf_all(remote: str, path: str) -> Tuple[int, List[str], str]:
    return rclone_service.lsf(remote, path, dirs_only=False)


# Bisync helper

def rclone_bisync(path1: str, path2: str, dry_run: bool = False, resync: bool = False,
                  extra_args: Optional[List[str]] = None,
                  log_queue: Optional[queue.Queue] = None) -> None:
    """Run rclone bisync in background and stream logs to queue if provided."""
    def consumer(line: str) -> None:
        if log_queue is not None:
            log_queue.put(line)
    rclone_service.bisync(path1, path2, dry_run=dry_run, resync=resync, extra_args=extra_args, log_consumer=consumer)


@dataclass
class SyncPair:
    remote: str
    remote_path: str  # e.g. "Photos/2024"
    local_path: str

    def src(self) -> str:
        # For rclone bisync, Path1 can be the remote side
        if self.remote_path:
            return f"{self.remote}:{self.remote_path}"
        return f"{self.remote}:"

    def dst(self) -> str:
        return self.local_path

    def label(self) -> str:
        rp = self.remote_path or "/"
        return f"{self.remote}:{rp}  ↔  {self.local_path}"


# ---------------------------- GUI ----------------------------

def _open_rclone_config():
    # Launch the interactive config in a terminal; fall back to direct spawn.
    term = os.environ.get("TERMINAL")
    if term:
        try:
            subprocess.Popen([term, "-e", f"{RCLONE_BIN} config"])  # may vary by terminal
            return
        except Exception:
            pass
    # Fallback: run in a separate xterm if available, else modal info.
    try:
        import shutil  # ensure available in this scope
        if shutil.which("xterm"):
            subprocess.Popen(["xterm", "-e", f"{RCLONE_BIN} config"])  # type: ignore
            return
    except Exception:
        pass
    messagebox.showinfo("rclone config", "Run `rclone config` in your terminal to configure remotes.")


def _show_config_path():
    path = rclone_config_file()
    if path:
        messagebox.showinfo("rclone.conf", f"Using config:\n{path}")
    else:
        messagebox.showwarning("rclone.conf", "Could not locate rclone.conf")


class RcloneGUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Rclone Yandex Disk – selective bisync GUI")
        self.geometry("1100x780")

        if not have_rclone():
            messagebox.showerror("rclone not found", "rclone is not installed or not in PATH.")

        self.remote_var = tk.StringVar(value=DEFAULT_REMOTE_NAME)
        self.path_var = tk.StringVar(value="")
        self.local_target_var = tk.StringVar(value=os.path.expanduser("~/Downloads/yandex_disk"))

        self.include_var = tk.StringVar(value="")
        self.exclude_var = tk.StringVar(value="")
        self.include_from_var = tk.StringVar(value="")
        self.exclude_from_var = tk.StringVar(value="")
        self.bwlimit_var = tk.StringVar(value="")
        self.transfers_var = tk.StringVar(value="4")
        self.checkers_var = tk.StringVar(value="8")

        self.pairs: List[SyncPair] = []

        self._build_menu()
        self._build_layout()
        self._refresh_remotes()
        self._refresh_remote_list()
        self._load_pairs_from_config()

    # ---- Menu ----
    def _build_menu(self):
        menubar = tk.Menu(self)

        m_file = tk.Menu(menubar, tearoff=0)
        m_file.add_command(label="Open rclone config…", command=_open_rclone_config)
        m_file.add_command(label="Detect rclone.conf", command=_show_config_path)
        m_file.add_separator()
        m_file.add_command(label="Save log…", command=self._save_log)
        m_file.add_separator()
        m_file.add_command(label="Quit", command=self.destroy)

        m_tools = tk.Menu(menubar, tearoff=0)
        m_tools.add_command(label="Create remote 'yandex_disk' (wizard)", command=self._create_yandex_remote)

        menubar.add_cascade(label="File", menu=m_file)
        menubar.add_cascade(label="Tools", menu=m_tools)
        self.config(menu=menubar)

    # ---- Layout ----
    def _build_layout(self):
        root = ttk.Frame(self)
        root.pack(fill=tk.BOTH, expand=True)

        # Top: remote selector and path browser
        top = ttk.LabelFrame(root, text="Remote browser (Yandex Disk)")
        top.pack(fill=tk.BOTH, expand=False, padx=8, pady=6)

        ttk.Label(top, text="Remote:").grid(row=0, column=0, sticky="w", padx=6, pady=6)
        self.remote_combo = ttk.Combobox(top, textvariable=self.remote_var, state="readonly")
        self.remote_combo.grid(row=0, column=1, sticky="w", padx=6)
        ttk.Button(top, text="Refresh", command=self._refresh_remotes).grid(row=0, column=2, padx=4)

        ttk.Label(top, text="Path:").grid(row=0, column=3, sticky="e")
        self.path_entry = ttk.Entry(top, textvariable=self.path_var, width=40)
        self.path_entry.grid(row=0, column=4, sticky="w", padx=6)
        ttk.Button(top, text="List", command=self._refresh_remote_list).grid(row=0, column=5, padx=4)
        ttk.Button(top, text="Up", command=self._remote_up).grid(row=0, column=6, padx=4)

        self.remote_tree = ttk.Treeview(top, columns=("name", "type"), show="headings", height=10)
        self.remote_tree.heading("name", text="Name")
        self.remote_tree.heading("type", text="Type")
        self.remote_tree.grid(row=1, column=0, columnspan=7, sticky="nsew", padx=6, pady=6)
        top.grid_columnconfigure(4, weight=1)
        top.grid_rowconfigure(1, weight=1)

        self.remote_tree.bind("<Double-1>", self._remote_tree_open)

        # Middle: pair builder
        mid = ttk.LabelFrame(root, text="Build sync pairs (remote ↔ local)")
        mid.pack(fill=tk.X, expand=False, padx=8, pady=6)

        ttk.Label(mid, text="Local target:").grid(row=0, column=0, sticky="w", padx=6, pady=6)
        self.local_entry = ttk.Entry(mid, textvariable=self.local_target_var, width=50)
        self.local_entry.grid(row=0, column=1, sticky="w")
        ttk.Button(mid, text="Choose…", command=self._choose_local).grid(row=0, column=2, padx=4)
        ttk.Button(mid, text="Add pair from current path", command=self._add_pair_from_path).grid(row=0, column=3,
                                                                                                  padx=6
                                                                                                  )

        # Pairs list with context menu
        pairs_frame = ttk.LabelFrame(root, text="Selected sync pairs")
        pairs_frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=6)

        self.pairs_list = tk.Listbox(pairs_frame, height=8)
        self.pairs_list.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)
        self.pairs_list.bind("<Button-3>", self._pairs_context_menu)

        # Bottom: options + actions
        opts = ttk.LabelFrame(root, text="Extra rclone options")
        opts.pack(fill=tk.X, expand=False, padx=8, pady=6)

        ttk.Label(opts, text="--include:").grid(row=0, column=0, sticky="e", padx=6, pady=4)
        ttk.Entry(opts, textvariable=self.include_var, width=36).grid(row=0, column=1, sticky="w")
        ttk.Label(opts, text="--exclude:").grid(row=0, column=2, sticky="e")
        ttk.Entry(opts, textvariable=self.exclude_var, width=36).grid(row=0, column=3, sticky="w")

        ttk.Label(opts, text="--include-from:").grid(row=1, column=0, sticky="e", padx=6)
        ttk.Entry(opts, textvariable=self.include_from_var, width=36).grid(row=1, column=1, sticky="w")
        ttk.Label(opts, text="--exclude-from:").grid(row=1, column=2, sticky="e")
        ttk.Entry(opts, textvariable=self.exclude_from_var, width=36).grid(row=1, column=3, sticky="w")

        ttk.Label(opts, text="--bwlimit:").grid(row=2, column=0, sticky="e", padx=6)
        ttk.Entry(opts, textvariable=self.bwlimit_var, width=20).grid(row=2, column=1, sticky="w")
        ttk.Label(opts, text="--transfers:").grid(row=2, column=2, sticky="e")
        ttk.Entry(opts, textvariable=self.transfers_var, width=8).grid(row=2, column=3, sticky="w")
        ttk.Label(opts, text="--checkers:").grid(row=2, column=4, sticky="e")
        ttk.Entry(opts, textvariable=self.checkers_var, width=8).grid(row=2, column=5, sticky="w")

        actions = ttk.Frame(root)
        actions.pack(fill=tk.X, padx=8, pady=6)

        ttk.Button(actions, text="Preview ALL (dry-run)", command=self._preview_all).pack(side=tk.LEFT, padx=4)
        ttk.Button(actions, text="Init ALL (resync)", command=self._init_all).pack(side=tk.LEFT, padx=4)
        ttk.Button(actions, text="Sync ALL now", command=self._sync_all).pack(side=tk.LEFT, padx=4)
        ttk.Button(actions, text="Stop", command=self._stop_active).pack(side=tk.LEFT, padx=12)

        # Log/output pane
        out_frame = ttk.LabelFrame(root, text="Output / Logs (rclone -vv)")
        out_frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=6)

        self.output = tk.Text(out_frame, height=12)
        self.output.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)

    # ---- Remote helpers ----
    def _refresh_remotes(self):
        rems = list_remotes()
        if not rems:
            rems = [DEFAULT_REMOTE_NAME]
        self.remote_combo["values"] = rems
        if self.remote_var.get() not in rems:
            self.remote_var.set(rems[0])

    def _remote_up(self):
        path = self.path_var.get().strip()
        if not path:
            return
        parts = [p for p in path.split("/") if p]
        if parts:
            parts = parts[:-1]
        self.path_var.set("/".join(parts))
        self._refresh_remote_list()

    def _refresh_remote_list(self):
        for row in self.remote_tree.get_children():
            self.remote_tree.delete(row)
        remote = self.remote_var.get().strip()
        path = self.path_var.get().strip()
        code, items, err = lsf_all(remote, path)
        if code != 0:
            messagebox.showerror("rclone lsf failed", err or "Unknown error")
            return
        for ent in items:
            name = ent.rstrip("/")
            typ = "dir" if ent.endswith("/") else "file"
            self.remote_tree.insert("", tk.END, values=(name, typ))

    def _remote_tree_open(self, event):
        sel = self.remote_tree.selection()
        if not sel:
            return
        name, typ = self.remote_tree.item(sel[0], "values")
        if typ == "dir":
            cur = self.path_var.get().strip()
            newp = f"{cur}/{name}" if cur else name
            self.path_var.set(newp)
            self._refresh_remote_list()

    # ---- Pair management ----
    def _choose_local(self):
        d = filedialog.askdirectory(initialdir=os.path.expanduser("~"), title="Choose local target folder")
        if d:
            self.local_target_var.set(d)

    def _add_pair_from_path(self):
        remote = self.remote_var.get().strip()
        rpath = self.path_var.get().strip()
        lpath = self.local_target_var.get().strip()
        if not lpath:
            messagebox.showwarning("Local path required", "Choose a local target folder first.")
            return
        pair = SyncPair(remote=remote, remote_path=rpath, local_path=lpath)
        self.pairs.append(pair)
        self.pairs_list.insert(tk.END, pair.label())
        self._save_pairs_to_config()

    def _pairs_context_menu(self, event):
        idx = self.pairs_list.nearest(event.y)
        if idx < 0 or idx >= len(self.pairs):
            return
        self.pairs_list.selection_clear(0, tk.END)
        self.pairs_list.selection_set(idx)

        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="Preview (dry-run)", command=lambda i=idx: self._preview_pair(i))
        menu.add_command(label="Init (resync)", command=lambda i=idx: self._init_pair(i))
        menu.add_command(label="Sync now", command=lambda i=idx: self._sync_pair(i))
        menu.add_separator()
        menu.add_command(label="Remove", command=lambda i=idx: self._remove_pair(i))
        menu.tk_popup(event.x_root, event.y_root)

    def _remove_pair(self, idx: int):
        del self.pairs[idx]
        self.pairs_list.delete(idx)
        self._save_pairs_to_config()

    # ---- Options serialization ----
    def _collect_extra_args(self) -> List[str]:
        args: List[str] = []
        inc = self.include_var.get().strip()
        exc = self.exclude_var.get().strip()
        incf = self.include_from_var.get().strip()
        excf = self.exclude_from_var.get().strip()
        bw = self.bwlimit_var.get().strip()
        transfers = self.transfers_var.get().strip()
        checkers = self.checkers_var.get().strip()

        if inc:
            args += ["--include", inc]
        if exc:
            args += ["--exclude", exc]
        if incf:
            args += ["--include-from", incf]
        if excf:
            args += ["--exclude-from", excf]
        if bw:
            args += ["--bwlimit", bw]
        if transfers:
            args += ["--transfers", transfers]
        if checkers:
            args += ["--checkers", checkers]
        return args

    # ---- Preview/Sync actions ----
    def _preview_pair(self, idx: int):
        pair = self.pairs[idx]
        self._append_output(f"\n=== DRY-RUN (bisync): {pair.label()} ===\n")
        qlog: queue.Queue = queue.Queue()
        extra = self._collect_extra_args()
        threading.Thread(target=rclone_bisync, args=(pair.src(), pair.dst(), True, False, extra, qlog), daemon=True).start()
        self._drain_log_queue(qlog)

    def _init_pair(self, idx: int):
        if not messagebox.askyesno("Confirm init (resync)", "This will perform bisync --resync to initialize state. Continue?"):
            return
        pair = self.pairs[idx]
        self._append_output(f"\n=== INIT (bisync --resync): {pair.label()} ===\n")
        qlog: queue.Queue = queue.Queue()
        extra = self._collect_extra_args()
        threading.Thread(target=rclone_bisync, args=(pair.src(), pair.dst(), False, True, extra, qlog), daemon=True).start()
        self._drain_log_queue(qlog)

    def _sync_pair(self, idx: int):
        if not messagebox.askyesno("Confirm sync", "This will perform real bisync (may delete or upload files). Continue?"):
            return
        pair = self.pairs[idx]
        self._append_output(f"\n=== SYNC NOW (bisync): {pair.label()} ===\n")
        qlog: queue.Queue = queue.Queue()
        extra = self._collect_extra_args()
        threading.Thread(target=rclone_bisync, args=(pair.src(), pair.dst(), False, False, extra, qlog), daemon=True).start()
        self._drain_log_queue(qlog)

    def _preview_all(self):
        for i in range(len(self.pairs)):
            self._preview_pair(i)

    def _init_all(self):
        for i in range(len(self.pairs)):
            self._init_pair(i)

    def _sync_all(self):
        if not messagebox.askyesno("Confirm ALL sync", "Run real bisync for ALL pairs? This may delete files."):
            return
        for i in range(len(self.pairs)):
            self._sync_pair(i)

    def _stop_active(self):
        rclone_service.terminate_active()
        self._append_output("\n[requested to stop active rclone process]\n")

    # ---- Log handling ----
    def _drain_log_queue(self, q: queue.Queue):
        def poll():
            try:
                while True:
                    item = q.get_nowait()
                    if item is None:
                        return  # finished
                    self._append_output(item)
            except queue.Empty:
                self.after(120, poll)

        self.after(0, poll)

    def _append_output(self, text: str):
        self.output.insert(tk.END, text)
        self.output.see(tk.END)

    def _save_log(self):
        path = filedialog.asksaveasfilename(defaultextension=".log", filetypes=[("Log files", "*.log"), ("All files", "*.*")])
        if not path:
            return
        try:
            content = self.output.get("1.0", tk.END)
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            messagebox.showinfo("Saved", f"Log saved to: {path}")
        except Exception as e:
            messagebox.showerror("Error", f"Failed to save log: {e}")

    # ---- Config helpers ----

    def _create_yandex_remote(self):
        # Minimal wizard: attempt to create remote if it doesn't exist.
        rems = list_remotes()
        if DEFAULT_REMOTE_NAME in rems:
            messagebox.showinfo("Remote exists", f"Remote '{DEFAULT_REMOTE_NAME}' already exists.")
            return
        ans = messagebox.askyesno("Create remote",
                                  f"Create rclone remote '{DEFAULT_REMOTE_NAME}' for Yandex Disk? You may be prompted for auth.")
        if not ans:
            return
        # Try to create non-interactively first
        cmd = f"{RCLONE_BIN} config create {DEFAULT_REMOTE_NAME} yandex"
        code, out, err = run_cmd(shlex.split(cmd))
        if code == 0:
            messagebox.showinfo("Created",
                                f"Created remote '{DEFAULT_REMOTE_NAME}'. You may need to authorize via `rclone config` if token is required.")
        else:
            messagebox.showwarning("Creation failed",
                                   f"Tried `{cmd}`\n\n{err or out}\n\nOpen `rclone config` to complete setup.")
        self._refresh_remotes()

    def _save_pairs_to_config(self) -> None:
        data: List[Dict[str, Any]] = []
        for p in self.pairs:
            data.append({
                "remote": p.remote,
                "remote_path": p.remote_path,
                "local_path": p.local_path,
            })
        try:
            config_manager.save_pairs(data)
        except Exception:
            pass

    def _load_pairs_from_config(self) -> None:
        try:
            data = config_manager.load_pairs()
        except Exception:
            data = []
        if not data:
            return
        for pd in data:
            try:
                p = SyncPair(remote=str(pd.get("remote", DEFAULT_REMOTE_NAME)),
                             remote_path=str(pd.get("remote_path", "")),
                             local_path=str(pd.get("local_path", os.path.expanduser("~/Downloads/yandex_disk"))))
                self.pairs.append(p)
                self.pairs_list.insert(tk.END, p.label())
            except Exception:
                continue


if __name__ == "__main__":
    app = RcloneGUI()
    app.mainloop()
