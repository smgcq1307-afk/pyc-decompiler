from __future__ import annotations

import contextlib
import ctypes
import io
import os
import re
import subprocess
import sys
import traceback
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable


APP_NAME = "pyc反编译器"
CREATE_NO_WINDOW = 0x08000000
PYC_SUFFIX = ".pyc"


@dataclass
class AttemptError:
    backend: str
    detail: str


class DecompileFailure(Exception):
    def __init__(self, attempts: list[AttemptError]):
        self.attempts = attempts
        super().__init__("all decompiler backends failed")


def resource_path(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    candidates = [
        base / name,
        base / "bin" / name,
        Path(__file__).resolve().parent / name,
        Path(__file__).resolve().parent / "bin" / name,
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def get_desktop_path() -> Path:
    if os.name == "nt":
        try:
            buffer = ctypes.create_unicode_buffer(260)
            # CSIDL_DESKTOPDIRECTORY works on supported Windows versions and
            # respects redirected desktops such as OneDrive Desktop.
            result = ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buffer)
            if result == 0 and buffer.value:
                return Path(buffer.value)
        except Exception:
            pass

    for env_name in ("OneDrive", "USERPROFILE"):
        root = os.environ.get(env_name)
        if root:
            candidate = Path(root) / "Desktop"
            if candidate.exists():
                return candidate

    return Path.home() / "Desktop"


def choose_files_interactively() -> list[Path]:
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.update()
        names = filedialog.askopenfilenames(
            title="选择要反编译的 .pyc 文件",
            filetypes=(("Python bytecode", "*.pyc"), ("All files", "*.*")),
        )
        root.destroy()
        return [Path(name) for name in names]
    except Exception:
        return []


def show_message(title: str, message: str, level: str = "info") -> None:
    if os.environ.get("PYC_DROP_DECOMPILER_NO_GUI"):
        print(f"{title} [{level}]\n{message}")
        return

    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        if level == "error":
            messagebox.showerror(title, message)
        elif level == "warning":
            messagebox.showwarning(title, message)
        else:
            messagebox.showinfo(title, message)
        root.destroy()
    except Exception:
        print(f"{title}\n{message}")


def collect_pyc_files(paths: Iterable[Path]) -> list[Path]:
    pyc_files: list[Path] = []
    for path in paths:
        if path.is_dir():
            pyc_files.extend(sorted(path.rglob(f"*{PYC_SUFFIX}")))
        elif path.is_file() and path.suffix.lower() == PYC_SUFFIX:
            pyc_files.append(path)
    return pyc_files


def sanitize_filename(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name or "decompiled"


def output_stem_for_pyc(path: Path) -> str:
    stem = path.stem
    stem = re.sub(r"\.cpython-\d+(?:\.opt-\d+)?$", "", stem, flags=re.IGNORECASE)
    stem = re.sub(r"\.pypy\d*-\d+(?:\.opt-\d+)?$", "", stem, flags=re.IGNORECASE)
    stem = re.sub(r"\.opt-\d+$", "", stem, flags=re.IGNORECASE)
    return sanitize_filename(stem)


def unique_path(directory: Path, stem: str, suffix: str) -> Path:
    candidate = directory / f"{stem}{suffix}"
    index = 1
    while candidate.exists():
        candidate = directory / f"{stem}_{index}{suffix}"
        index += 1
    return candidate


def detect_pyc_version(path: Path) -> str:
    try:
        from xdis.magics import magic2int, magicint2version

        magic = path.read_bytes()[:4]
        magic_int = magic2int(magic)
        version = magicint2version.get(magic_int)
        if version:
            return f"{version} (magic {magic_int})"
        return f"unknown magic {magic_int}"
    except Exception:
        return "unknown"


def run_pycdc(path: Path) -> tuple[str, str]:
    exe = resource_path("pycdc.exe")
    if not exe.exists():
        raise FileNotFoundError(f"pycdc.exe not found at {exe}")

    creationflags = CREATE_NO_WINDOW if os.name == "nt" else 0
    result = subprocess.run(
        [str(exe), str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        creationflags=creationflags,
    )

    output = result.stdout.strip()
    errors = result.stderr.strip()
    if result.returncode == 0 and output:
        return result.stdout.replace("\r\n", "\n"), "pycdc"

    detail = f"exit code: {result.returncode}"
    if output:
        detail += f"\nstdout:\n{output[:4000]}"
    if errors:
        detail += f"\nstderr:\n{errors[:4000]}"
    raise RuntimeError(detail)


def run_python_backend(path: Path, package_name: str) -> tuple[str, str]:
    buffer = io.StringIO()
    try:
        if package_name == "decompyle3":
            from decompyle3.main import decompile_file
        elif package_name == "uncompyle6":
            from uncompyle6.main import decompile_file
        else:
            raise ValueError(package_name)

        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            decompile_file(str(path), outstream=buffer)
    except Exception as exc:
        captured = buffer.getvalue().strip()
        detail = f"{type(exc).__name__}: {exc}"
        if captured:
            detail += f"\n\ncaptured output:\n{captured[:4000]}"
        raise RuntimeError(detail) from exc

    source = buffer.getvalue()
    if not source.strip():
        raise RuntimeError("backend returned empty output")
    return source.replace("\r\n", "\n"), package_name


def decompile(path: Path) -> tuple[str, str, list[AttemptError]]:
    attempts: list[AttemptError] = []
    backends = (
        ("pycdc", lambda: run_pycdc(path)),
        ("decompyle3", lambda: run_python_backend(path, "decompyle3")),
        ("uncompyle6", lambda: run_python_backend(path, "uncompyle6")),
    )

    for backend_name, runner in backends:
        try:
            source, backend = runner()
            return source, backend, attempts
        except Exception as exc:
            attempts.append(AttemptError(backend_name, str(exc)))

    raise DecompileFailure(attempts)


def write_failure_log(path: Path, destination: Path, attempts: list[AttemptError]) -> None:
    lines = [
        f"{APP_NAME} failure log",
        f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Input: {path}",
        f"Detected Python bytecode: {detect_pyc_version(path)}",
        "",
        "Attempts:",
    ]
    for attempt in attempts:
        lines.extend(
            [
                "",
                f"--- {attempt.backend} ---",
                attempt.detail,
            ]
        )
    destination.write_text("\n".join(lines), encoding="utf-8")


def decompile_files(pyc_files: list[Path], desktop: Path) -> tuple[list[Path], list[Path]]:
    desktop.mkdir(parents=True, exist_ok=True)
    successes: list[Path] = []
    failures: list[Path] = []

    for pyc_path in pyc_files:
        stem = output_stem_for_pyc(pyc_path)
        try:
            source, backend, _attempts = decompile(pyc_path)
            out_path = unique_path(desktop, stem, ".py")
            header = (
                f"# Decompiled by {APP_NAME} using {backend}\n"
                f"# Input: {pyc_path}\n"
                f"# Bytecode: {detect_pyc_version(pyc_path)}\n\n"
            )
            out_path.write_text(header + source.lstrip(), encoding="utf-8", newline="\n")
            successes.append(out_path)
        except DecompileFailure as exc:
            log_path = unique_path(desktop, f"{stem}.decompile_failed", ".txt")
            write_failure_log(pyc_path, log_path, exc.attempts)
            failures.append(log_path)
        except Exception:
            log_path = unique_path(desktop, f"{stem}.decompile_failed", ".txt")
            write_failure_log(
                pyc_path,
                log_path,
                [AttemptError("wrapper", traceback.format_exc())],
            )
            failures.append(log_path)

    return successes, failures


def main(argv: list[str]) -> int:
    paths = [Path(arg).expanduser() for arg in argv]
    if not paths:
        paths = choose_files_interactively()

    pyc_files = collect_pyc_files(paths)
    if not pyc_files:
        show_message(APP_NAME, "没有找到 .pyc 文件。可以把 .pyc 文件直接拖到这个 exe 上。", "warning")
        return 2

    desktop = get_desktop_path()
    successes, failures = decompile_files(pyc_files, desktop)

    parts = [
        f"处理完成：{len(successes)} 个成功，{len(failures)} 个失败。",
        f"输出位置：{desktop}",
    ]
    if successes:
        shown = "\n".join(f"- {path.name}" for path in successes[:8])
        more = "" if len(successes) <= 8 else f"\n...还有 {len(successes) - 8} 个"
        parts.append(f"\n生成的源码：\n{shown}{more}")
    if failures:
        shown = "\n".join(f"- {path.name}" for path in failures[:8])
        more = "" if len(failures) <= 8 else f"\n...还有 {len(failures) - 8} 个"
        parts.append(f"\n失败日志：\n{shown}{more}")

    level = "info" if successes and not failures else "warning" if successes else "error"
    show_message(APP_NAME, "\n".join(parts), level)
    return 0 if successes and not failures else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
