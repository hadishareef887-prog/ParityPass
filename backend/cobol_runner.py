"""Real GnuCOBOL (cobc) compiler and execution oracle for ParityPass."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from backend.config import Settings, get_settings


@dataclass
class CobolCompileResult:
    success: bool
    binary_path: Path | None
    stdout: str
    stderr: str
    compile_ms: float
    command: list[str]


@dataclass
class CobolExecResult:
    input_data: str
    stdout: str
    stderr: str
    exit_code: int
    timed_out: bool
    duration_ms: float


def _is_free_format(cobol_source: str) -> bool:
    head = "\n".join(cobol_source.splitlines()[:10]).upper()
    if "SOURCE FORMAT" in head and "FREE" in head:
        return True
    if "SOURCE FORMAT" in head and "FIXED" in head:
        return False
    # Heuristic: if non-empty lines begin with 6-digit sequence numbers, treat as fixed
    non_empty = [ln for ln in cobol_source.splitlines() if ln.strip()]
    if non_empty and all(re.match(r"^\d{6}[ *\-/]", ln) for ln in non_empty[:5]):
        return False
    return True


def _to_wsl_path(win_path: Path) -> str:
    proc = subprocess.run(
        ["wsl", "wslpath", "-a", str(win_path)],
        capture_output=True,
        text=True,
        timeout=5,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Failed to convert path with wslpath: {proc.stderr}")
    return proc.stdout.strip()


def is_cobol_available(settings: Settings | None = None) -> bool:
    cfg = settings or get_settings()
    if not cfg.cobol_cmd:
        return False
    try:
        if cfg.cobol_cmd.startswith("wsl "):
            cmd = ["wsl", "cobc", "--version"]
        else:
            cmd = [cfg.cobol_cmd, "--version"]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=5,
            env=cfg.cobol_env(),
        )
        return proc.returncode == 0
    except Exception:
        return False


def compile_cobol(
    cobol_source: str,
    work_dir: Path,
    program_name: str = "target_cobol",
    settings: Settings | None = None,
) -> CobolCompileResult:
    cfg = settings or get_settings()
    if not cfg.cobol_cmd:
        return CobolCompileResult(
            success=False,
            binary_path=None,
            stdout="",
            stderr="GnuCOBOL (cobc) is not installed or configured in COBOL_CMD.",
            compile_ms=0.0,
            command=[],
        )

    work_dir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^A-Za-z0-9_-]", "_", program_name) or "target_cobol"
    src_path = work_dir / f"{safe_name}.cbl"
    src_path.write_text(cobol_source, encoding="utf-8")

    is_wsl = cfg.cobol_cmd.startswith("wsl ")
    ext = "" if is_wsl else (".exe" if os.name == "nt" else "")
    bin_path = work_dir / f"{safe_name}{ext}"

    format_flag = "-free" if _is_free_format(cobol_source) else "-fixed"
    if is_wsl:
        wsl_src = _to_wsl_path(src_path)
        wsl_bin = _to_wsl_path(bin_path)
        cmd = ["wsl", "cobc", "-x", format_flag, "-o", wsl_bin, wsl_src]
    else:
        cmd = [cfg.cobol_cmd, "-x", format_flag, "-o", str(bin_path), str(src_path)]

    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(work_dir),
            capture_output=True,
            text=True,
            timeout=20,
            env=cfg.cobol_env(),
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        ok = proc.returncode == 0 and bin_path.exists()
        return CobolCompileResult(
            success=ok,
            binary_path=bin_path if ok else None,
            stdout=proc.stdout.strip(),
            stderr=proc.stderr.strip(),
            compile_ms=round(elapsed_ms, 2),
            command=cmd,
        )
    except subprocess.TimeoutExpired as exc:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return CobolCompileResult(
            success=False,
            binary_path=None,
            stdout="",
            stderr=f"cobc compilation timed out after {exc.timeout}s",
            compile_ms=round(elapsed_ms, 2),
            command=cmd,
        )


def run_cobol_binary(
    binary_path: Path,
    stdin_line: str,
    timeout_s: float = 5.0,
    settings: Settings | None = None,
) -> CobolExecResult:
    cfg = settings or get_settings()
    is_wsl = cfg.cobol_cmd.startswith("wsl ")
    cmd = ["wsl", _to_wsl_path(binary_path)] if is_wsl else [str(binary_path)]

    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            input=f"{stdin_line}\n",
            capture_output=True,
            text=True,
            timeout=timeout_s,
            env=cfg.cobol_env(),
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        # Normalize CRLF and trailing whitespace per line
        clean_out = "\n".join(line.rstrip() for line in proc.stdout.replace("\r\n", "\n").splitlines()).strip()
        clean_err = proc.stderr.strip()
        return CobolExecResult(
            input_data=stdin_line,
            stdout=clean_out,
            stderr=clean_err,
            exit_code=proc.returncode,
            timed_out=False,
            duration_ms=round(elapsed_ms, 2),
        )
    except subprocess.TimeoutExpired:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return CobolExecResult(
            input_data=stdin_line,
            stdout="",
            stderr=f"Execution timed out after {timeout_s}s",
            exit_code=-1,
            timed_out=True,
            duration_ms=round(elapsed_ms, 2),
        )


def run_cobol_suite(
    cobol_source: str,
    inputs: Iterable[str],
    program_name: str = "target_cobol",
    work_dir: Path | None = None,
    timeout_s: float = 5.0,
    settings: Settings | None = None,
) -> tuple[CobolCompileResult, list[CobolExecResult]]:
    cfg = settings or get_settings()
    input_list = list(inputs)

    def _run_all(bin_path: Path) -> list[CobolExecResult]:
        if len(input_list) <= 1:
            return [run_cobol_binary(bin_path, item, timeout_s=timeout_s, settings=cfg) for item in input_list]
        with ThreadPoolExecutor(max_workers=min(6, len(input_list))) as pool:
            return list(pool.map(lambda item: run_cobol_binary(bin_path, item, timeout_s=timeout_s, settings=cfg), input_list))

    if work_dir is not None:
        comp = compile_cobol(cobol_source, work_dir, program_name=program_name, settings=cfg)
        if not comp.success or comp.binary_path is None:
            return comp, []
        return comp, _run_all(comp.binary_path)

    with tempfile.TemporaryDirectory(prefix="paritypass_cobol_") as tmp:
        tmp_path = Path(tmp)
        comp = compile_cobol(cobol_source, tmp_path, program_name=program_name, settings=cfg)
        if not comp.success or comp.binary_path is None:
            return comp, []
        return comp, _run_all(comp.binary_path)
