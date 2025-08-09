#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Rclone GUI for Yandex Disk (Linux-friendly, works on BlackArch/Arch)

Features in this first cut:
- Detect or create the rclone remote (defaults to "yadisk").
- Browse remote folders (Yandex Disk) and choose specific subfolders to sync.
- Pick local target folders for each selected remote folder.
- Maintain a list of sync "pairs" (remote->local).
- Preview (dry-run) what will change before applying (per pair or for all).
- Right-click context menu on pairs: Sync now, Dry-run preview, Remove.
- Extra rclone options: include/exclude patterns, bwlimit, transfers/checkers.
- Shows raw rclone output (verbose) so you can audit exactly what will run.

Notes:
- The app shells out to `rclone` via subprocess. Ensure rclone is installed,and
  you have a configured remote (the app can help you create one).
- Parsing rclone output reliably across versions is tricky, so we display the
  raw log from `--dry-run -vv` for full transparency.
- For large folders, remote browsing uses `rclone lsf` lazily per path.

Planned (can be added next):
- Include/exclude via file pickers (e.g., --exclude-from).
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
from typing import List, Tuple, Optional

# ---------------------------- Utilities ----------------------------

RCLONE_BIN = os.environ.get("RCLONE_BIN", "rclone")
DEFAULT_REMOTE_NAME = os.environ.get("RCLONE_REMOTE", "yadisk")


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


def list_remotes() -> List[str]:
    code, out, _ = run_cmd([RCLONE_BIN, "listremotes"])
    if code != 0:
        return []
    remotes = [x.strip().rstrip(":") for x in out.splitlines() if x.strip()]
    return remotes


def lsf_dirs(remote: str, path: str) -> Tuple[int, List[str], str]:
    """List directories under remote:path (dirs only). Returns (code, dirs, err)."""
    target = f"{remote}:{path}" if path else f"{remote}:"
    args = [RCLONE_BIN, "lsf", target, "--dirs-only", "--format", "p"]  # p: path (with / suffix)
    code, out, err = run_cmd(args)
    dirs = [x.strip().rstrip("/") for x in out.splitlines() if x.strip()]
    return code, dirs, err


def lsf_all(remote: str, path: str) -> Tuple[int, List[str], str]:
    """List all entries under remote:path (files & dirs)."""
    target = f"{remote}:{path}" if path else f"{remote}:"
    args = [RCLONE_BIN, "lsf", target, "--format", "ps"]  # p: path, s: size
    code, out, err = run_cmd(args)
    items = [x for x in out.splitlines()]
    return code, items, err


def rclone_sync(src: str, dst: str, dry_run: bool = False, extra_args: Optional[List[str]] = None,
                log_queue: Optional[queue.Queue] = None
                ) -> int:
    """Run rclone sync (optionally dry-run). Returns exit code."""
    args = [RCLONE_BIN, "sync", src, dst, "-vv", "--stats-one-line"]
    if dry_run:
        args.append("--dry-run")
    if extra_args:
        args += extra_args

    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    if log_queue is None:
        # Drain synchronously
        for line in proc.stdout:
            print(line, end="")
        return proc.wait()

    # Async drain to the queue so UI can update
    def _drain():
        for line in proc.stdout:
            log_queue.put(line)
        proc.wait()
        log_queue.put(f"\n[exit code {proc.returncode}]\n")
        log_queue.put(None)  # sentinel

    threading.Thread(target=_drain, daemon=True).start()
    return 0


@dataclass
class SyncPair:
    remote: str
    remote_path: str  # e.g. "Photos/2024"
    local_path: str

    def src(self) -> str:
        # Sync FROM remote to local (download). Reverse for upload if desired.
        if self.remote_path:
            return f"{self.remote}:{self.remote_path}"
        return f"{self.remote}:"

    def dst(self) -> str:
        return self.local_path

    def label(self) -> str:
        rp = self.remote_path or "/"
        return f"{self.remote}:{rp}  →  {self.local_path}"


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
    if shutil.which("xterm"):
        subprocess.Popen(["xterm", "-e", f"{RCLONE_BIN} config"])  # type: ignore
    else:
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
        self.title("Rclone Yandex Disk – selective sync GUI")
        self.geometry("1100x720")

        if not have_rclone():
            messagebox.showerror("rclone not found", "rclone is not installed or not in PATH.")

        self.remote_var = tk.StringVar(value=DEFAULT_REMOTE_NAME)
        self.path_var = tk.StringVar(value="")
        self.local_target_var = tk.StringVar(value=os.path.expanduser("~/Downloads/yadisk"))

        self.include_var = tk.StringVar(value="")
        self.exclude_var = tk.StringVar(value="")
        self.bwlimit_var = tk.StringVar(value="")
        self.transfers_var = tk.StringVar(value="4")
        self.checkers_var = tk.StringVar(value="8")

        self.pairs: List[SyncPair] = []

        self._build_menu()
        self._build_layout()
        self._refresh_remotes()
        self._refresh_remote_list()

    # ---- Menu ----
    def _build_menu(self):
        menubar = tk.Menu(self)

        m_file = tk.Menu(menubar, tearoff=0)
        m_file.add_command(label="Open rclone config…", command=_open_rclone_config)
        m_file.add_separator()
        m_file.add_command(label="Quit", command=self.destroy)

        m_tools = tk.Menu(menubar, tearoff=0)
        m_tools.add_command(label="Detect rclone.conf", command=_show_config_path)
        m_tools.add_command(label="Create remote 'yadisk' (wizard)", command=self._create_yadisk_remote)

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
        mid = ttk.LabelFrame(root, text="Build sync pairs (remote → local)")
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
        ttk.Entry(opts, textvariable=self.include_var, width=40).grid(row=0, column=1, sticky="w")
        ttk.Label(opts, text="--exclude:").grid(row=0, column=2, sticky="e")
        ttk.Entry(opts, textvariable=self.exclude_var, width=40).grid(row=0, column=3, sticky="w")

        ttk.Label(opts, text="--bwlimit:").grid(row=1, column=0, sticky="e", padx=6)
        ttk.Entry(opts, textvariable=self.bwlimit_var, width=20).grid(row=1, column=1, sticky="w")
        ttk.Label(opts, text="--transfers:").grid(row=1, column=2, sticky="e")
        ttk.Entry(opts, textvariable=self.transfers_var, width=8).grid(row=1, column=3, sticky="w")
        ttk.Label(opts, text="--checkers:").grid(row=1, column=4, sticky="e")
        ttk.Entry(opts, textvariable=self.checkers_var, width=8).grid(row=1, column=5, sticky="w")

        actions = ttk.Frame(root)
        actions.pack(fill=tk.X, padx=8, pady=6)

        ttk.Button(actions, text="Preview ALL (dry-run)", command=self._preview_all).pack(side=tk.LEFT, padx=4)
        ttk.Button(actions, text="Sync ALL now", command=self._sync_all).pack(side=tk.LEFT, padx=4)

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

    def _pairs_context_menu(self, event):
        idx = self.pairs_list.nearest(event.y)
        if idx < 0 or idx >= len(self.pairs):
            return
        self.pairs_list.selection_clear(0, tk.END)
        self.pairs_list.selection_set(idx)

        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="Preview (dry-run)", command=lambda i=idx: self._preview_pair(i))
        menu.add_command(label="Sync now", command=lambda i=idx: self._sync_pair(i))
        menu.add_separator()
        menu.add_command(label="Remove", command=lambda i=idx: self._remove_pair(i))
        menu.tk_popup(event.x_root, event.y_root)

    def _remove_pair(self, idx: int):
        del self.pairs[idx]
        self.pairs_list.delete(idx)

    # ---- Options serialization ----
    def _collect_extra_args(self) -> List[str]:
        args: List[str] = []
        inc = self.include_var.get().strip()
        exc = self.exclude_var.get().strip()
        bw = self.bwlimit_var.get().strip()
        transfers = self.transfers_var.get().strip()
        checkers = self.checkers_var.get().strip()

        if inc:
            args += ["--include", inc]
        if exc:
            args += ["--exclude", exc]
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
        self._append_output(f"\n=== DRY-RUN: {pair.label()} ===\n")
        qlog: queue.Queue = queue.Queue()
        extra = self._collect_extra_args()
        threading.Thread(target=rclone_sync, args=(pair.src(), pair.dst(), True, extra, qlog), daemon=True).start()
        self._drain_log_queue(qlog)

    def _sync_pair(self, idx: int):
        if not messagebox.askyesno("Confirm sync", "This will perform real sync (may delete files). Continue?"):
            return
        pair = self.pairs[idx]
        self._append_output(f"\n=== SYNC NOW: {pair.label()} ===\n")
        qlog: queue.Queue = queue.Queue()
        extra = self._collect_extra_args()
        threading.Thread(target=rclone_sync, args=(pair.src(), pair.dst(), False, extra, qlog), daemon=True).start()
        self._drain_log_queue(qlog)

    def _preview_all(self):
        for i in range(len(self.pairs)):
            self._preview_pair(i)

    def _sync_all(self):
        if not messagebox.askyesno("Confirm ALL sync", "Run real sync for ALL pairs? This may delete files."):
            return
        for i in range(len(self.pairs)):
            self._sync_pair(i)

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

    # ---- Config helpers ----

    def _create_yadisk_remote(self):
        # Minimal wizard: attempt to create remote if it doesn't exist.
        rems = list_remotes()
        if DEFAULT_REMOTE_NAME in rems:
            messagebox.showinfo("Remote exists", f"Remote '{DEFAULT_REMOTE_NAME}' already exists.")
            return
        ans = messagebox.askyesno("Create remote",
                                  f"Create rclone remote '{DEFAULT_REMOTE_NAME}' for Yandex Disk? You will be prompted in terminal for auth."
                                  )
        if not ans:
            return
        # Spawn interactive config focused on new remote creation
        cmd = f"{RCLONE_BIN} config create {DEFAULT_REMOTE_NAME} yandex"
        code, out, err = run_cmd(shlex.split(cmd))
        if code == 0:
            messagebox.showinfo("Created",
                                f"Created remote '{DEFAULT_REMOTE_NAME}'. You may need to authorize via `rclone config` if token is required."
                                )
        else:
            messagebox.showwarning("Creation failed",
                                   f"Tried `{cmd}`\n\n{err or out}\n\nOpen `rclone config` to complete setup."
                                   )
        self._refresh_remotes()


if __name__ == "__main__":
    try:
        import shutil  # used in _open_rclone_config
    except Exception:
        pass
    app = RcloneGUI()
    app.mainloop()
