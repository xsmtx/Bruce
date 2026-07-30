from __future__ import annotations

from bruce.automation.safety import SafetyLevel
from bruce.plugins.builtin.file_ops_plugin import FileOpsPlugin


def _tool(name: str):
    tools = {t.name: t for t in FileOpsPlugin().tools()}
    return tools[name]


def test_safety_levels_match_the_confirmation_framework_design():
    assert _tool("list_directory").safety_level == SafetyLevel.READ_ONLY
    assert _tool("read_file").safety_level == SafetyLevel.READ_ONLY
    assert _tool("search_files").safety_level == SafetyLevel.READ_ONLY
    assert _tool("create_directory").safety_level == SafetyLevel.LOW
    assert _tool("create_file").safety_level == SafetyLevel.LOW
    assert _tool("move_file").safety_level == SafetyLevel.MEDIUM
    assert _tool("rename_file").safety_level == SafetyLevel.MEDIUM
    assert _tool("delete_file").safety_level == SafetyLevel.HIGH
    assert _tool("delete_directory").safety_level == SafetyLevel.HIGH


async def test_list_directory(tmp_path):
    (tmp_path / "a.txt").write_text("hi")
    (tmp_path / "sub").mkdir()

    result = await _tool("list_directory").handler(path=str(tmp_path))

    assert "a.txt" in result
    assert "sub" in result


async def test_list_directory_missing_path_returns_error_not_exception(tmp_path):
    result = await _tool("list_directory").handler(path=str(tmp_path / "nope"))
    assert result.startswith("Error:")


async def test_read_file_roundtrip(tmp_path):
    f = tmp_path / "note.txt"
    f.write_text("hello world", encoding="utf-8")

    result = await _tool("read_file").handler(path=str(f))

    assert result == "hello world"


async def test_search_files_glob(tmp_path):
    (tmp_path / "a.py").write_text("")
    (tmp_path / "b.txt").write_text("")
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "c.py").write_text("")

    result = await _tool("search_files").handler(directory=str(tmp_path), pattern="*.py")

    assert "a.py" in result
    assert str(tmp_path / "nested" / "c.py") in result
    assert "b.txt" not in result


async def test_create_file_then_refuses_to_overwrite(tmp_path):
    target = tmp_path / "new.txt"

    first = await _tool("create_file").handler(path=str(target), content="hello")
    assert "Created file" in first
    assert target.read_text() == "hello"

    second = await _tool("create_file").handler(path=str(target), content="overwrite?")
    assert second.startswith("Error:")
    assert target.read_text() == "hello"  # unchanged


async def test_create_directory_is_idempotent(tmp_path):
    target = tmp_path / "new_dir"
    result = await _tool("create_directory").handler(path=str(target))
    assert target.is_dir()
    assert "Created directory" in result


async def test_move_file_refuses_existing_destination(tmp_path):
    src = tmp_path / "src.txt"
    src.write_text("content")
    dest = tmp_path / "dest.txt"
    dest.write_text("already here")

    result = await _tool("move_file").handler(source=str(src), destination=str(dest))

    assert result.startswith("Error:")
    assert src.exists()
    assert dest.read_text() == "already here"


async def test_move_file_success(tmp_path):
    src = tmp_path / "src.txt"
    src.write_text("content")
    dest = tmp_path / "dest.txt"

    result = await _tool("move_file").handler(source=str(src), destination=str(dest))

    assert "Moved" in result
    assert not src.exists()
    assert dest.read_text() == "content"


async def test_rename_file_success(tmp_path):
    src = tmp_path / "old.txt"
    src.write_text("content")

    result = await _tool("rename_file").handler(path=str(src), new_name="new.txt")

    assert "Renamed" in result
    assert not src.exists()
    assert (tmp_path / "new.txt").read_text() == "content"


async def test_delete_file_success(tmp_path):
    f = tmp_path / "gone.txt"
    f.write_text("bye")

    result = await _tool("delete_file").handler(path=str(f))

    assert "Deleted file" in result
    assert not f.exists()


async def test_delete_file_refuses_a_directory(tmp_path):
    d = tmp_path / "a_dir"
    d.mkdir()

    result = await _tool("delete_file").handler(path=str(d))

    assert result.startswith("Error:")
    assert d.exists()


async def test_delete_directory_recursively(tmp_path):
    d = tmp_path / "tree"
    d.mkdir()
    (d / "child.txt").write_text("x")

    result = await _tool("delete_directory").handler(path=str(d))

    assert "Deleted directory" in result
    assert not d.exists()
