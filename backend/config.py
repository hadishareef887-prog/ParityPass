"""Server-side configuration loader for ParityPass.

Never exposes secrets (such as GEMINI_API_KEY) in API responses or logs.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"

# Load .env once if present without clobbering explicit environment variables
if ENV_PATH.exists():
    load_dotenv(dotenv_path=ENV_PATH, override=False)


def _detect_cobol_cmd() -> str:
    explicit = os.getenv("COBOL_CMD", "").strip()
    if explicit:
        return explicit

    on_path = shutil.which("cobc")
    if on_path:
        return on_path

    common_windows_paths = [
        Path.home() / "GnuCOBOL" / "bin" / "cobc.exe",
        Path("C:/GnuCOBOL/bin/cobc.exe"),
        Path("C:/msys64/ucrt64/bin/cobc.exe"),
        Path("C:/msys64/mingw64/bin/cobc.exe"),
    ]
    for candidate in common_windows_paths:
        if candidate.exists():
            return str(candidate)

    # Optional WSL fallback if a distro with gnucobol exists
    wsl = shutil.which("wsl")
    if wsl:
        try:
            proc = subprocess.run(
                [wsl, "which", "cobc"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return "wsl cobc"
        except Exception:
            pass

    return ""


def _detect_java_tool(tool_name: str) -> str:
    on_path = shutil.which(tool_name)
    if on_path:
        return on_path
    fallback = Path("C:/Program Files/Microsoft/jdk-21.0.13.21-hotspot/bin") / f"{tool_name}.exe"
    if fallback.exists():
        return str(fallback)
    return ""


@dataclass(frozen=True)
class Settings:
    project_root: Path
    fixtures_dir: Path
    passports_dir: Path
    eval_reports_dir: Path
    jacoco_agent_jar: Path
    jacoco_cli_jar: Path
    gemini_api_key: str
    gemini_model: str
    cobol_cmd: str
    java_cmd: str
    javac_cmd: str
    gemini_timeout_ms: int = 45000

    @property
    def jacoco_ready(self) -> bool:
        return self.jacoco_agent_jar.exists() and self.jacoco_cli_jar.exists()

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key.strip())

    def cobol_env(self) -> dict[str, str]:
        env = os.environ.copy()
        if not self.cobol_cmd or self.cobol_cmd.startswith("wsl "):
            return env
        cobc_path = Path(self.cobol_cmd)
        if os.name == "nt" and cobc_path.parent.name.lower() == "bin":
            root = cobc_path.parent.parent
            root_str = str(root)
            env.setdefault("COB_MAIN_DIR", root_str + os.sep)
            if (root / "config").exists():
                env["COB_CONFIG_DIR"] = str(root / "config")
            if (root / "copy").exists():
                env["COB_COPY_DIR"] = str(root / "copy")
            if (root / "include").exists():
                env["COB_CFLAGS"] = f'-I"{root / "include"}"'
            if (root / "lib").exists():
                env["COB_LDFLAGS"] = f'-L"{root / "lib"}"'
            if (root / "extras").exists():
                env["COB_LIBRARY_PATH"] = str(root / "extras")
            env["PATH"] = f"{cobc_path.parent}{os.pathsep}{env.get('PATH', '')}"
        return env


def get_settings() -> Settings:
    # Reload .env if it was added/updated after process start (never override explicit OS env)
    if ENV_PATH.exists():
        load_dotenv(dotenv_path=ENV_PATH, override=False)

    raw_timeout = os.getenv("GEMINI_TIMEOUT_MS", "").strip()
    try:
        gemini_timeout_ms = int(raw_timeout) if raw_timeout else 45000
    except ValueError:
        gemini_timeout_ms = 45000

    return Settings(
        project_root=PROJECT_ROOT,
        fixtures_dir=PROJECT_ROOT / "fixtures",
        passports_dir=PROJECT_ROOT / "passports",
        eval_reports_dir=PROJECT_ROOT / "eval" / "reports",
        jacoco_agent_jar=PROJECT_ROOT / "backend" / "tools" / "jacoco" / "org.jacoco.agent-0.8.12-runtime.jar",
        jacoco_cli_jar=PROJECT_ROOT / "backend" / "tools" / "jacoco" / "org.jacoco.cli-0.8.12-nodeps.jar",
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "").strip(),
        cobol_cmd=_detect_cobol_cmd(),
        java_cmd=_detect_java_tool("java"),
        javac_cmd=_detect_java_tool("javac"),
        gemini_timeout_ms=gemini_timeout_ms,
    )
