import os
import shlex
import subprocess
from typing import List, Optional, Tuple, Callable

RCLONE_BIN = os.environ.get("RCLONE_BIN", "rclone")


class RcloneProcess:
    def __init__(self, popen: subprocess.Popen):
        self._p = popen

    def terminate(self) -> None:
        if self._p and self._p.poll() is None:
            try:
                self._p.terminate()
            except Exception:
                pass

    def kill(self) -> None:
        if self._p and self._p.poll() is None:
            try:
                self._p.kill()
            except Exception:
                pass


def run_cmd(args: List[str]) -> Tuple[int, str, str]:
    try:
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        out, err = proc.communicate()
        return proc.returncode, out or "", err or ""
    except FileNotFoundError:
        return 127, "", f"Command not found: {args[0]}"


def version() -> Tuple[int, str, str]:
    return run_cmd([RCLONE_BIN, "version"])


def list_remotes() -> List[str]:
    code, out, _ = run_cmd([RCLONE_BIN, "listremotes"])
    if code != 0:
        return []
    return [x.strip().rstrip(":") for x in out.splitlines() if x.strip()]


def lsf(remote: str, path: str, dirs_only: bool = False) -> Tuple[int, List[str], str]:
    target = f"{remote}:{path}" if path else f"{remote}:"
    args = [RCLONE_BIN, "lsf", target]
    if dirs_only:
        args.append("--dirs-only")
    # Always return only path names (with '/' for directories)
    args += ["--format", "p"]
    code, out, err = run_cmd(args)
    items = [x.strip() for x in out.splitlines() if x.strip()]
    return code, items, err


_active_process: Optional[RcloneProcess] = None


def bisync(
        path1: str,
        path2: str,
        *,
        dry_run: bool = False,
        resync: bool = False,
        extra_args: Optional[List[str]] = None,
        log_consumer=None,
        completion_callback: Optional[Callable[[int], None]] = None,
        progress_mode: bool = False,
        ) -> RcloneProcess:
    global _active_process
    args: List[str] = [RCLONE_BIN, "bisync", path1, path2, "-vv", "--stats-one-line"]
    if dry_run:
        args.append("--dry-run")
    if resync:
        args.append("--resync")
    if progress_mode:
        args.append("--progress")
    if extra_args:
        args += extra_args
    pop = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    proc = RcloneProcess(pop)
    _active_process = proc

    def _finish(rc: int):
        if completion_callback is not None:
            try:
                completion_callback(rc)
            except Exception:
                pass

    if log_consumer is not None and pop.stdout is not None:
        # Неформально: вызываем колбек по мере поступления строк
        def _drain():
            for line in pop.stdout:
                try:
                    log_consumer(line)
                except Exception:
                    pass
            # дождаться завершения процесса, сообщить код выхода и sentinel
            try:
                rc = pop.wait()
                try:
                    log_consumer(f"\n[exit code {rc}]\n")
                except Exception:
                    pass
                _finish(rc)
                try:
                    log_consumer(None)  # sentinel для завершения
                except Exception:
                    pass
            except Exception:
                try:
                    log_consumer(None)
                except Exception:
                    pass

        import threading
        threading.Thread(target=_drain, daemon=True).start()
    else:
        # без логов просто дождёмся в фоне
        def _wait():
            rc = pop.wait()
            _finish(rc)

        import threading
        threading.Thread(target=_wait, daemon=True).start()

    return proc


def terminate_active() -> None:
    global _active_process
    if _active_process is not None:
        _active_process.terminate()
        _active_process = None


def supports_bisync() -> bool:
    code, _, _ = run_cmd([RCLONE_BIN, "bisync", "-h"])
    return code == 0
