"""File system operations. Read-only/low-risk ops execute immediately;
anything that moves, renames, or deletes is gated by its `safety_level`
through `ConversationManager`'s confirmation framework (see
automation/pending_actions.py) — this plugin never decides that itself, it
just declares the right level per tool.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from bruce.automation.safety import SafetyLevel
from bruce.plugins.base import Plugin, ToolSpec

_READ_FILE_MAX_CHARS = 20_000
_SEARCH_MAX_RESULTS = 200


async def _list_directory(path: str) -> str:
    p = Path(path).expanduser().resolve()
    if not p.exists():
        return f"Error: path does not exist: {p}"
    if not p.is_dir():
        return f"Error: not a directory: {p}"
    entries = sorted(p.iterdir(), key=lambda e: (e.is_file(), e.name.lower()))
    lines = []
    for entry in entries:
        kind = "dir" if entry.is_dir() else "file"
        size = entry.stat().st_size if entry.is_file() else ""
        lines.append(f"{kind}\t{entry.name}\t{size}")
    return "\n".join(lines) if lines else "(empty directory)"


async def _read_file(path: str) -> str:
    p = Path(path).expanduser().resolve()
    if not p.exists():
        return f"Error: file does not exist: {p}"
    if not p.is_file():
        return f"Error: not a file: {p}"
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        return f"Error: could not read {p}: {exc}"
    if len(text) > _READ_FILE_MAX_CHARS:
        return text[:_READ_FILE_MAX_CHARS] + f"\n... (truncated, {len(text)} chars total)"
    return text


async def _search_files(directory: str, pattern: str) -> str:
    p = Path(directory).expanduser().resolve()
    if not p.exists() or not p.is_dir():
        return f"Error: not a directory: {p}"
    matches = [str(m) for m in p.rglob(pattern)][:_SEARCH_MAX_RESULTS]
    return "\n".join(matches) if matches else "(no matches)"


async def _create_directory(path: str) -> str:
    p = Path(path).expanduser().resolve()
    p.mkdir(parents=True, exist_ok=True)
    return f"Created directory: {p}"


async def _create_file(path: str, content: str = "") -> str:
    p = Path(path).expanduser().resolve()
    if p.exists():
        return f"Error: file already exists (use a different tool to overwrite): {p}"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return f"Created file: {p}"


async def _move_file(source: str, destination: str) -> str:
    src = Path(source).expanduser().resolve()
    dest = Path(destination).expanduser().resolve()
    if not src.exists():
        return f"Error: source does not exist: {src}"
    if dest.exists():
        return f"Error: destination already exists: {dest}"
    shutil.move(str(src), str(dest))
    return f"Moved {src} -> {dest}"


async def _rename_file(path: str, new_name: str) -> str:
    p = Path(path).expanduser().resolve()
    if not p.exists():
        return f"Error: path does not exist: {p}"
    target = p.with_name(new_name)
    if target.exists():
        return f"Error: a file already exists at: {target}"
    p.rename(target)
    return f"Renamed {p} -> {target}"


async def _delete_file(path: str) -> str:
    p = Path(path).expanduser().resolve()
    if not p.exists():
        return f"Error: file does not exist: {p}"
    if not p.is_file():
        return f"Error: not a file (use delete_directory for directories): {p}"
    p.unlink()
    return f"Deleted file: {p}"


async def _delete_directory(path: str) -> str:
    p = Path(path).expanduser().resolve()
    if not p.exists():
        return f"Error: directory does not exist: {p}"
    if not p.is_dir():
        return f"Error: not a directory: {p}"
    shutil.rmtree(p)
    return f"Deleted directory (recursively): {p}"


class FileOpsPlugin(Plugin):
    name = "file_ops"
    description = "Read, search, create, move, rename, and delete files and directories."

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec(
                name="list_directory",
                description="List the files and subdirectories in a directory.",
                parameters={
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                },
                handler=_list_directory,
                safety_level=SafetyLevel.READ_ONLY,
            ),
            ToolSpec(
                name="read_file",
                description="Read the text content of a file.",
                parameters={
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                },
                handler=_read_file,
                safety_level=SafetyLevel.READ_ONLY,
            ),
            ToolSpec(
                name="search_files",
                description=(
                    "Search a directory tree for files matching a glob pattern (e.g. '*.py')."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "directory": {"type": "string"},
                        "pattern": {"type": "string"},
                    },
                    "required": ["directory", "pattern"],
                },
                handler=_search_files,
                safety_level=SafetyLevel.READ_ONLY,
            ),
            ToolSpec(
                name="create_directory",
                description="Create a directory (and any missing parent directories).",
                parameters={
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                },
                handler=_create_directory,
                safety_level=SafetyLevel.LOW,
            ),
            ToolSpec(
                name="create_file",
                description=(
                    "Create a new file with the given text content. Fails if it already exists."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                    },
                    "required": ["path"],
                },
                handler=_create_file,
                safety_level=SafetyLevel.LOW,
            ),
            ToolSpec(
                name="move_file",
                description=(
                    "Move a file or directory to a new location. Fails if the destination exists."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "source": {"type": "string"},
                        "destination": {"type": "string"},
                    },
                    "required": ["source", "destination"],
                },
                handler=_move_file,
                safety_level=SafetyLevel.MEDIUM,
            ),
            ToolSpec(
                name="rename_file",
                description="Rename a file or directory in place.",
                parameters={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "new_name": {"type": "string"},
                    },
                    "required": ["path", "new_name"],
                },
                handler=_rename_file,
                safety_level=SafetyLevel.MEDIUM,
            ),
            ToolSpec(
                name="delete_file",
                description="Permanently delete a single file.",
                parameters={
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                },
                handler=_delete_file,
                safety_level=SafetyLevel.HIGH,
            ),
            ToolSpec(
                name="delete_directory",
                description="Permanently delete a directory and everything in it.",
                parameters={
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                },
                handler=_delete_directory,
                safety_level=SafetyLevel.HIGH,
            ),
        ]
