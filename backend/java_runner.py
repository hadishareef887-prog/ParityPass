"""Java 21 compiler, execution runner, and JaCoCo 0.8.12 coverage analyzer."""

from __future__ import annotations

import re
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from backend.config import Settings, get_settings
from backend.schemas import CoverageReport


@dataclass
class JavaCompileResult:
    success: bool
    class_name: str
    class_dir: Path | None
    stdout: str
    stderr: str
    compile_ms: float


@dataclass
class JavaExecResult:
    input_data: str
    stdout: str
    stderr: str
    exit_code: int
    timed_out: bool
    duration_ms: float


def is_java_available(settings: Settings | None = None) -> bool:
    cfg = settings or get_settings()
    if not cfg.javac_cmd or not cfg.java_cmd:
        return False
    try:
        p1 = subprocess.run([cfg.javac_cmd, "-version"], capture_output=True, text=True, timeout=5)
        p2 = subprocess.run([cfg.java_cmd, "-version"], capture_output=True, text=True, timeout=5)
        return p1.returncode == 0 and p2.returncode == 0
    except Exception:
        return False


def _extract_public_class_name(java_code: str) -> str:
    match = re.search(r"public\s+class\s+([A-Za-z_][A-Za-z0-9_]*)", java_code)
    if match:
        return match.group(1)
    match_any = re.search(r"\bclass\s+([A-Za-z_][A-Za-z0-9_]*)", java_code)
    return match_any.group(1) if match_any else "ParityTarget"


def compile_java(
    java_code: str,
    work_dir: Path,
    settings: Settings | None = None,
) -> JavaCompileResult:
    cfg = settings or get_settings()
    class_name = _extract_public_class_name(java_code)
    if not cfg.javac_cmd:
        return JavaCompileResult(
            success=False,
            class_name=class_name,
            class_dir=None,
            stdout="",
            stderr="javac (JDK 21) not found.",
            compile_ms=0.0,
        )

    work_dir.mkdir(parents=True, exist_ok=True)
    src_path = work_dir / f"{class_name}.java"
    src_path.write_text(java_code, encoding="utf-8")

    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            [cfg.javac_cmd, "-g", "-d", str(work_dir), str(src_path)],
            cwd=str(work_dir),
            capture_output=True,
            text=True,
            timeout=20,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        ok = proc.returncode == 0 and (work_dir / f"{class_name}.class").exists()
        return JavaCompileResult(
            success=ok,
            class_name=class_name,
            class_dir=work_dir if ok else None,
            stdout=proc.stdout.strip(),
            stderr=proc.stderr.strip(),
            compile_ms=round(elapsed_ms, 2),
        )
    except subprocess.TimeoutExpired as exc:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return JavaCompileResult(
            success=False,
            class_name=class_name,
            class_dir=None,
            stdout="",
            stderr=f"javac compilation timed out after {exc.timeout}s",
            compile_ms=round(elapsed_ms, 2),
        )


def run_java_case(
    class_dir: Path,
    class_name: str,
    stdin_line: str,
    timeout_s: float = 5.0,
    jacoco_exec_path: Path | None = None,
    settings: Settings | None = None,
) -> JavaExecResult:
    cfg = settings or get_settings()
    cmd = [cfg.java_cmd, "-Xms16m", "-Xmx96m"]
    if jacoco_exec_path is not None and cfg.jacoco_ready:
        # Use forward slashes for javaagent argument on Windows
        dest = str(jacoco_exec_path).replace("\\", "/")
        agent = str(cfg.jacoco_agent_jar).replace("\\", "/")
        cmd.append(f"-javaagent:{agent}=destfile={dest},append=true")
    cmd.extend(["-cp", str(class_dir), class_name])

    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            input=f"{stdin_line}\n",
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        clean_out = "\n".join(line.rstrip() for line in proc.stdout.replace("\r\n", "\n").splitlines()).strip()
        clean_err = proc.stderr.strip()
        return JavaExecResult(
            input_data=stdin_line,
            stdout=clean_out,
            stderr=clean_err,
            exit_code=proc.returncode,
            timed_out=False,
            duration_ms=round(elapsed_ms, 2),
        )
    except subprocess.TimeoutExpired:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return JavaExecResult(
            input_data=stdin_line,
            stdout="",
            stderr=f"Execution timed out after {timeout_s}s",
            exit_code=-1,
            timed_out=True,
            duration_ms=round(elapsed_ms, 2),
        )


def _parse_jacoco_xml(xml_path: Path) -> CoverageReport:
    tree = ET.parse(xml_path)
    root = tree.getroot()

    lines_covered = 0
    lines_total = 0
    branches_covered = 0
    branches_total = 0

    for counter in root.findall("./counter"):
        ctype = counter.attrib.get("type")
        covered = int(counter.attrib.get("covered", "0"))
        missed = int(counter.attrib.get("missed", "0"))
        if ctype == "LINE":
            lines_covered = covered
            lines_total = covered + missed
        elif ctype == "BRANCH":
            branches_covered = covered
            branches_total = covered + missed

    uncovered_lines: list[int] = []
    uncovered_branches: list[str] = []
    for sf in root.findall(".//sourcefile"):
        sf_name = sf.attrib.get("name", "ParityTarget.java")
        for line_el in sf.findall("./line"):
            nr = int(line_el.attrib.get("nr", "0"))
            mi = int(line_el.attrib.get("mi", "0"))
            ci = int(line_el.attrib.get("ci", "0"))
            mb = int(line_el.attrib.get("mb", "0"))
            cb = int(line_el.attrib.get("cb", "0"))
            if ci == 0 and mi > 0:
                uncovered_lines.append(nr)
            if mb > 0:
                total_b = mb + cb
                uncovered_branches.append(f"{sf_name}:L{nr} ({mb}/{total_b} branches missed)")

    line_pct = round((lines_covered / lines_total) * 100.0, 2) if lines_total > 0 else 0.0
    branch_pct = round((branches_covered / branches_total) * 100.0, 2) if branches_total > 0 else (100.0 if lines_covered > 0 else 0.0)

    return CoverageReport(
        coverage_method="jacoco_bytecode",
        line_coverage_pct=line_pct,
        branch_coverage_pct=branch_pct,
        lines_covered=lines_covered,
        lines_total=lines_total,
        branches_covered=branches_covered,
        branches_total=branches_total,
        uncovered_lines=sorted(set(uncovered_lines)),
        uncovered_branches=uncovered_branches,
    )


def _fallback_ast_coverage(java_code: str, ran_cases: list[JavaExecResult]) -> CoverageReport:
    """Explicit static/heuristic fallback ONLY when JaCoCo CLI/agent cannot run."""
    branch_lines: list[int] = []
    for idx, line in enumerate(java_code.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith(("if ", "if(", "} else if", "else if", "case ")) or "?" in stripped and ":" in stripped:
            branch_lines.append(idx)
    executed_ok = any(r.exit_code == 0 for r in ran_cases)
    executed_err = any(r.exit_code != 0 for r in ran_cases)
    est_covered = len(branch_lines) if (executed_ok and executed_err) else max(1, len(branch_lines) // 2)
    total_b = max(1, len(branch_lines) * 2)
    cov_b = min(total_b, est_covered * 2)
    return CoverageReport(
        coverage_method="ast_branch_probes",
        line_coverage_pct=round((cov_b / total_b) * 100.0, 2),
        branch_coverage_pct=round((cov_b / total_b) * 100.0, 2),
        lines_covered=cov_b,
        lines_total=total_b,
        branches_covered=cov_b,
        branches_total=total_b,
        uncovered_lines=[],
        uncovered_branches=["Fallback heuristic used because JaCoCo XML was unavailable."],
    )


def run_java_suite(
    java_code: str,
    inputs: Iterable[str],
    work_dir: Path | None = None,
    timeout_s: float = 5.0,
    collect_coverage: bool = True,
    settings: Settings | None = None,
    on_case_done: Callable[[int, int, int, JavaExecResult], None] | None = None,
) -> tuple[JavaCompileResult, list[JavaExecResult], CoverageReport]:
    cfg = settings or get_settings()
    input_list = list(inputs)

    def _execute(target_dir: Path) -> tuple[JavaCompileResult, list[JavaExecResult], CoverageReport]:
        comp = compile_java(java_code, target_dir, settings=cfg)
        if not comp.success or comp.class_dir is None:
            return comp, [], CoverageReport(coverage_method="unavailable")

        for old_exec in target_dir.glob("jacoco*.exec"):
            old_exec.unlink()

        use_jacoco = collect_coverage and cfg.jacoco_ready
        workers = min(6, max(1, len(input_list)))

        def _run_indexed(idx: int, inp: str) -> JavaExecResult:
            exec_file = (target_dir / f"jacoco_{idx % workers}.exec") if use_jacoco else None
            return run_java_case(
                comp.class_dir,
                comp.class_name,
                inp,
                timeout_s=timeout_s,
                jacoco_exec_path=exec_file,
                settings=cfg,
            )

        if len(input_list) <= 1:
            results = []
            for idx, inp in enumerate(input_list):
                res = _run_indexed(idx, inp)
                results.append(res)
                if on_case_done is not None:
                    on_case_done(idx + 1, len(input_list), idx, res)
        else:
            results_opt: list[JavaExecResult | None] = [None] * len(input_list)
            completed = 0
            with ThreadPoolExecutor(max_workers=workers) as pool:
                future_map = {
                    pool.submit(_run_indexed, idx, inp): idx
                    for idx, inp in enumerate(input_list)
                }
                for fut in as_completed(future_map):
                    idx = future_map[fut]
                    res = fut.result()
                    results_opt[idx] = res
                    completed += 1
                    if on_case_done is not None:
                        on_case_done(completed, len(input_list), idx, res)
            results = [r for r in results_opt if r is not None]

        coverage = CoverageReport(coverage_method="unavailable")
        if collect_coverage:
            exec_files = sorted(target_dir.glob("jacoco*.exec"))
            if use_jacoco and exec_files:
                xml_path = target_dir / "jacoco.xml"
                rep_cmd = [
                    cfg.java_cmd,
                    "-jar",
                    str(cfg.jacoco_cli_jar),
                    "report",
                    *[str(ef) for ef in exec_files],
                    "--classfiles",
                    str(target_dir),
                    "--sourcefiles",
                    str(target_dir),
                    "--xml",
                    str(xml_path),
                ]
                proc = subprocess.run(rep_cmd, capture_output=True, text=True, timeout=15)
                if proc.returncode == 0 and xml_path.exists():
                    coverage = _parse_jacoco_xml(xml_path)
                else:
                    coverage = _fallback_ast_coverage(java_code, results)
            else:
                coverage = _fallback_ast_coverage(java_code, results)

        return comp, results, coverage

    if work_dir is not None:
        return _execute(work_dir)

    with tempfile.TemporaryDirectory(prefix="paritypass_java_") as tmp:
        return _execute(Path(tmp))
