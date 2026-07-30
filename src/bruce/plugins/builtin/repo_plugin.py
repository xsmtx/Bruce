"""Repository inspection: language/framework detection + read-only Git
queries.

`inspect_repository` never executes anything — pure file-tree walking and
content sniffing. The Git tools are `READ_ONLY` despite touching the shell
because, unlike `terminal_plugin`'s `run_shell_command`, each can only ever
run one fixed `git` subcommand — there's no way for the model to smuggle a
mutating command (`git checkout -- .`, `git reset --hard`, ...) through
them. Anything with real range of motion (git commit/push/checkout/reset,
docker build/run, ...) stays behind `run_shell_command`'s always-confirmed
gate — this plugin deliberately adds nothing new there.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from bruce.automation.safety import SafetyLevel
from bruce.plugins.base import Plugin, ToolSpec
from bruce.plugins.sandbox import SandboxTimeoutError, run_sandboxed_subprocess

_MAX_DEPTH = 3
_MAX_FILES_SCANNED = 2000
_GIT_TIMEOUT_SECONDS = 30

# Dot-directories (.git, .venv, .idea, .vscode, ...) are skipped by a blanket
# rule below except .github (needed for CI detection); these are the noisy
# non-dot directories that also need skipping.
_IGNORED_DIR_NAMES = {"node_modules", "venv", "__pycache__", "dist", "build", "target", "vendor"}

_FILENAME_MARKERS: dict[str, str] = {
    "pyproject.toml": "Python",
    "requirements.txt": "Python",
    "setup.py": "Python",
    "Pipfile": "Python",
    "package.json": "JavaScript/TypeScript",
    "go.mod": "Go",
    "Cargo.toml": "Rust",
    "Gemfile": "Ruby",
    "composer.json": "PHP",
    "Dockerfile": "Docker",
    "docker-compose.yml": "Docker",
    "docker-compose.yaml": "Docker",
    "nginx.conf": "Nginx",
    ".htaccess": "Apache",
    "httpd.conf": "Apache",
    ".gitlab-ci.yml": "GitLab CI",
}
_SUFFIX_MARKERS: dict[str, str] = {
    ".csproj": "C#/.NET",
    ".sln": "C#/.NET",
    ".tf": "Terraform",
}
_JS_FRAMEWORK_DEPS: dict[str, str] = {
    "next": "Next.js",
    "react": "React",
    "vue": "Vue",
    "@nestjs/core": "NestJS",
    "express": "Express",
}
_PYTHON_FRAMEWORK_MARKERS: dict[str, str] = {
    "fastapi": "FastAPI",
    "django": "Django",
    "flask": "Flask",
}


def _should_skip_dir(name: str) -> bool:
    if name == ".github":
        return False
    if name.startswith("."):
        return True
    return name in _IGNORED_DIR_NAMES


def _walk(root: Path) -> list[Path]:
    """Bounded walk: depth <= _MAX_DEPTH, skipping noisy directories, capped
    at _MAX_FILES_SCANNED total so a huge repo can't hang the tool."""
    files: list[Path] = []
    stack: list[tuple[Path, int]] = [(root, 0)]
    while stack and len(files) < _MAX_FILES_SCANNED:
        current, depth = stack.pop()
        try:
            entries = list(current.iterdir())
        except OSError:
            continue
        for entry in entries:
            if len(files) >= _MAX_FILES_SCANNED:
                break
            if entry.is_dir():
                if _should_skip_dir(entry.name):
                    continue
                if depth < _MAX_DEPTH:
                    stack.append((entry, depth + 1))
            else:
                files.append(entry)
    return files


def _looks_like_k8s_manifest(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    has_api_version = re.search(r"^apiVersion:\s*\S", text, re.MULTILINE)
    has_kind = re.search(r"^kind:\s*\S", text, re.MULTILINE)
    return bool(has_api_version and has_kind)


def _js_frameworks(package_json: Path) -> set[str]:
    try:
        data = json.loads(package_json.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return set()
    deps = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
    return {label for dep, label in _JS_FRAMEWORK_DEPS.items() if dep in deps}


def _php_frameworks(composer_json: Path) -> set[str]:
    try:
        data = json.loads(composer_json.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return set()
    deps = {**data.get("require", {}), **data.get("require-dev", {})}
    return {"Laravel"} if "laravel/framework" in deps else set()


def _python_frameworks(pyproject: Path | None, requirements: Path | None) -> set[str]:
    text = ""
    if pyproject is not None:
        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        except (tomllib.TOMLDecodeError, OSError):
            data = {}
        project_deps = data.get("project", {}).get("dependencies", [])
        poetry_deps = data.get("tool", {}).get("poetry", {}).get("dependencies", {})
        text += " ".join(project_deps) + " " + " ".join(poetry_deps)
    if requirements is not None:
        try:
            text += " " + requirements.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            pass
    text_lower = text.lower()
    return {label for marker, label in _PYTHON_FRAMEWORK_MARKERS.items() if marker in text_lower}


async def _inspect_repository(path: str) -> str:
    root = Path(path).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        return f"Error: not a directory: {root}"

    files = _walk(root)
    findings: dict[str, list[str]] = {}

    def add(label: str, marker: Path) -> None:
        rel = str(marker.relative_to(root))
        markers = findings.setdefault(label, [])
        if rel not in markers:
            markers.append(rel)

    pyproject_path: Path | None = None
    requirements_path: Path | None = None

    for f in files:
        if f.name in _FILENAME_MARKERS:
            add(_FILENAME_MARKERS[f.name], f)
        if f.suffix in _SUFFIX_MARKERS:
            add(_SUFFIX_MARKERS[f.suffix], f)
        if f.name == "pyproject.toml":
            pyproject_path = f
        if f.name == "requirements.txt":
            requirements_path = f
        if f.name == "package.json":
            for label in _js_frameworks(f):
                add(label, f)
        if f.name == "composer.json":
            for label in _php_frameworks(f):
                add(label, f)

        rel_parts = f.relative_to(root).parts
        is_workflow = (
            len(rel_parts) >= 2
            and rel_parts[0] == ".github"
            and rel_parts[1] == "workflows"
            and f.suffix in {".yml", ".yaml"}
        )
        if is_workflow:
            add("GitHub Actions", f)
        elif f.suffix in {".yml", ".yaml"} and _looks_like_k8s_manifest(f):
            add("Kubernetes", f)

    python_marker = pyproject_path or requirements_path
    if python_marker is not None:
        for label in _python_frameworks(pyproject_path, requirements_path):
            add(label, python_marker)

    if not findings:
        return f"No recognized language/framework markers found under {root}."

    lines = [f"Repository: {root}", "", "Detected:"]
    for label in sorted(findings):
        lines.append(f"- {label} ({', '.join(sorted(findings[label]))})")
    return "\n".join(lines)


async def _run_git(args: list[str], path: str) -> str:
    root = Path(path).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        return f"Error: not a directory: {root}"
    try:
        returncode, stdout, stderr = await run_sandboxed_subprocess(
            "git", *args, cwd=str(root), timeout=_GIT_TIMEOUT_SECONDS
        )
    except FileNotFoundError:
        return "Error: git is not installed or not on PATH"
    except SandboxTimeoutError:
        return f"Error: git command timed out after {_GIT_TIMEOUT_SECONDS}s"
    if returncode != 0:
        return f"Error: {stderr.strip() or 'git command failed'}"
    return stdout.strip() or "(no output)"


async def _git_status(path: str) -> str:
    return await _run_git(["status", "--short", "--branch"], path)


async def _git_log(path: str, limit: int = 10) -> str:
    bounded = max(1, min(limit, 50))
    return await _run_git(["log", f"-{bounded}", "--oneline"], path)


async def _git_diff(path: str) -> str:
    return await _run_git(["diff"], path)


async def _git_branch(path: str) -> str:
    return await _run_git(["branch", "--show-current"], path)


class RepoPlugin(Plugin):
    name = "repo"
    description = "Inspects repository language/framework/tooling and runs read-only Git queries."

    def tools(self) -> list[ToolSpec]:
        path_arg = {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        }
        return [
            ToolSpec(
                "inspect_repository",
                "Detect languages, frameworks, and tooling used in a repository.",
                path_arg,
                _inspect_repository,
                safety_level=SafetyLevel.READ_ONLY,
            ),
            ToolSpec(
                "git_status",
                "Show the working tree status and current branch (git status --short --branch).",
                path_arg,
                _git_status,
                safety_level=SafetyLevel.READ_ONLY,
            ),
            ToolSpec(
                "git_log",
                "Show recent commit history (git log --oneline).",
                {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "limit": {
                            "type": "integer",
                            "description": "Max commits to show, default 10.",
                        },
                    },
                    "required": ["path"],
                },
                _git_log,
                safety_level=SafetyLevel.READ_ONLY,
            ),
            ToolSpec(
                "git_diff",
                "Show unstaged changes (git diff).",
                path_arg,
                _git_diff,
                safety_level=SafetyLevel.READ_ONLY,
            ),
            ToolSpec(
                "git_branch",
                "Show the current branch name.",
                path_arg,
                _git_branch,
                safety_level=SafetyLevel.READ_ONLY,
            ),
        ]
