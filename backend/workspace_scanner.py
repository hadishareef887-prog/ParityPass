"""Whole-workspace COBOL repository scanner, dependency extractor, and companion test loader."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from backend.gemini_client import scan_unsupported_constructs
from backend.schemas import (
    WorkspaceDependencyEdge,
    WorkspaceFileItem,
    WorkspaceScanReport,
)

SKIP_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    "__pycache__",
    "dist",
    "build",
    ".pytest_cache",
    "passports",
}

PROGRAM_EXTS = {".cbl", ".cob", ".pco", ".sqb"}
COPYBOOK_EXTS = {".cpy", ".copy"}
MAX_SCAN_FILES = 200
MAX_FILE_BYTES = 512_000


def _strip_comments(source: str) -> list[str]:
    return [
        ln
        for ln in source.splitlines()
        if not ln.lstrip().startswith("*>") and not (len(ln) >= 7 and ln[6:7] in ("*", "/"))
    ]


def _extract_program_id(source: str, fallback_stem: str) -> str:
    m = re.search(r"PROGRAM-ID\.\s*([A-Za-z0-9_-]+)", source, flags=re.IGNORECASE)
    return m.group(1).upper() if m else fallback_stem.upper()


def _extract_paragraphs(source: str) -> list[str]:
    in_proc = False
    paras: list[str] = []
    skip_keywords = {
        "PROCEDURE",
        "END-IF",
        "END-EVALUATE",
        "END-PERFORM",
        "END-UNSTRING",
        "END-STRING",
        "END-EXEC",
        "EXIT",
    }
    for ln in _strip_comments(source):
        up = ln.strip().upper()
        if up.startswith("PROCEDURE DIVISION"):
            in_proc = True
            continue
        if not in_proc:
            continue
        m = re.match(r"^\s{0,10}([A-Z0-9][A-Z0-9_-]{2,})\.\s*(?:\*>.*)?$", ln, flags=re.IGNORECASE)
        if m:
            name = m.group(1).upper()
            if name not in skip_keywords and not name.isdigit():
                paras.append(name)
    return paras


def _extract_copy_refs(source: str) -> list[str]:
    text = "\n".join(_strip_comments(source))
    refs = re.findall(r"\bCOPY\s+([A-Za-z0-9_.'\"-]+)", text, flags=re.IGNORECASE)
    return list(dict.fromkeys(r.strip(".'\"") for r in refs))


def _extract_call_refs(source: str) -> list[str]:
    text = "\n".join(_strip_comments(source))
    refs = re.findall(r"\bCALL\s+['\"]([A-Za-z0-9_-]+)['\"]", text, flags=re.IGNORECASE)
    return list(dict.fromkeys(r.upper() for r in refs))


def _extract_io_hint(source: str) -> str:
    for ln in source.splitlines()[:15]:
        if "Contract:" in ln or "STDIN" in ln:
            return ln.lstrip("*> ").strip()
    if "ACCEPT" in source.upper() and "DISPLAY" in source.upper():
        return "Detected STDIN ACCEPT -> STDOUT DISPLAY"
    return ""


def _build_report_from_entries(root_label: str, entries: list[tuple[str, str]]) -> WorkspaceScanReport:
    json_inputs: dict[tuple[str, str], list[str]] = {}
    parsed_files: list[WorkspaceFileItem] = []

    # First index companion JSON input datasets
    for rel, text in entries:
        p = Path(rel)
        name_l = p.name.lower()
        if p.suffix.lower() == ".json":
            try:
                loaded = json.loads(text)
                if isinstance(loaded, list):
                    cleaned = [str(x).strip() for x in loaded if str(x).strip()]
                    parent_key = p.parent.as_posix()
                    if "baseline" in name_l:
                        json_inputs[(parent_key, "baseline")] = cleaned
                    elif "invalid" in name_l:
                        json_inputs[(parent_key, "invalid")] = cleaned
            except Exception:
                pass

    edges: list[WorkspaceDependencyEdge] = []
    copybook_names: set[str] = set()

    for rel, text in sorted(entries, key=lambda kv: kv[0].lower()):
        p = Path(rel)
        ext = p.suffix.lower()
        if ext in COPYBOOK_EXTS:
            copybook_names.add(p.stem.upper())

    for rel, text in sorted(entries, key=lambda kv: kv[0].lower()):
        p = Path(rel)
        ext = p.suffix.lower()
        loc = len(text.splitlines())

        if ext in PROGRAM_EXTS:
            prog_id = _extract_program_id(text, p.stem)
            paras = _extract_paragraphs(text)
            copy_refs = _extract_copy_refs(text)
            call_refs = _extract_call_refs(text)
            unsupported = scan_unsupported_constructs(text)
            parent_key = p.parent.as_posix()
            base_in = json_inputs.get((parent_key, "baseline"), [])
            inv_in = json_inputs.get((parent_key, "invalid"), [])
            runnable = len(unsupported) == 0

            for cp in copy_refs:
                edges.append(WorkspaceDependencyEdge(source=prog_id, target=cp.upper(), kind="COPY"))
            for cl in call_refs:
                edges.append(WorkspaceDependencyEdge(source=prog_id, target=cl.upper(), kind="CALL"))

            parsed_files.append(
                WorkspaceFileItem(
                    relative_path=rel.replace("\\", "/"),
                    kind="program",
                    module_name=prog_id,
                    loc=loc,
                    paragraphs=paras,
                    copy_refs=copy_refs,
                    call_refs=call_refs,
                    unsupported_constructs=unsupported,
                    runnable_locally=runnable,
                    io_contract_hint=_extract_io_hint(text),
                    baseline_inputs=base_in,
                    invalid_inputs=inv_in,
                    content=text,
                )
            )
        elif ext in COPYBOOK_EXTS:
            parsed_files.append(
                WorkspaceFileItem(
                    relative_path=rel.replace("\\", "/"),
                    kind="copybook",
                    module_name=p.stem.upper(),
                    loc=loc,
                    content=text,
                )
            )
        elif ext == ".json":
            parsed_files.append(
                WorkspaceFileItem(
                    relative_path=rel.replace("\\", "/"),
                    kind="inputs",
                    module_name=p.stem,
                    loc=loc,
                    content=text[:8000],
                )
            )
        elif ext in {".md", ".txt"}:
            parsed_files.append(
                WorkspaceFileItem(
                    relative_path=rel.replace("\\", "/"),
                    kind="doc",
                    module_name=p.name,
                    loc=loc,
                    content=text[:8000],
                )
            )

    programs = [f for f in parsed_files if f.kind == "program"]
    copybooks = [f for f in parsed_files if f.kind == "copybook"]
    runnable_count = sum(1 for f in programs if f.runnable_locally)
    guarded_count = sum(1 for f in programs if not f.runnable_locally)

    return WorkspaceScanReport(
        workspace_root=root_label,
        scanned_at=datetime.now(timezone.utc).isoformat(),
        total_files=len(parsed_files),
        program_count=len(programs),
        copybook_count=len(copybooks),
        runnable_count=runnable_count,
        guarded_count=guarded_count,
        total_loc=sum(f.loc for f in programs) + sum(f.loc for f in copybooks),
        files=parsed_files,
        edges=edges,
    )


def scan_workspace_directory(root_dir: Path) -> WorkspaceScanReport:
    root = root_dir.expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Workspace directory not found: {root_dir}")

    entries: list[tuple[str, str]] = []
    allowed_exts = PROGRAM_EXTS | COPYBOOK_EXTS | {".json", ".md", ".txt"}

    for path in sorted(root.rglob("*")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if not path.is_file():
            continue
        if path.suffix.lower() not in allowed_exts:
            continue
        if path.stat().st_size > MAX_FILE_BYTES:
            continue
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        entries.append((str(path.relative_to(root)), content))
        if len(entries) >= MAX_SCAN_FILES:
            break

    return _build_report_from_entries(str(root), entries)


def scan_workspace_files(workspace_name: str, files: list[tuple[str, str]]) -> WorkspaceScanReport:
    allowed_exts = PROGRAM_EXTS | COPYBOOK_EXTS | {".json", ".md", ".txt"}
    entries: list[tuple[str, str]] = []
    for rel, content in files[:MAX_SCAN_FILES]:
        p = Path(rel)
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        if p.suffix.lower() not in allowed_exts:
            continue
        entries.append((rel, content[:MAX_FILE_BYTES]))
    return _build_report_from_entries(workspace_name or "Uploaded Workspace", entries)
