"""Pure file-tree walking + real git subprocess calls against throwaway
tmp_path fixtures — no OS/hardware dependency, unlike slice 2's plugins."""

from __future__ import annotations

import json
import subprocess

import pytest

from bruce.automation.safety import SafetyLevel
from bruce.plugins.builtin.repo_plugin import RepoPlugin


def _tool(name: str):
    tools = {t.name: t for t in RepoPlugin().tools()}
    return tools[name]


def _run(cmd: list[str], cwd) -> None:
    subprocess.run(cmd, cwd=cwd, check=True, capture_output=True)


def test_all_tools_are_read_only():
    tools = {t.name: t for t in RepoPlugin().tools()}
    assert set(tools) == {"inspect_repository", "git_status", "git_log", "git_diff", "git_branch"}
    for tool in tools.values():
        assert tool.safety_level == SafetyLevel.READ_ONLY


# --- inspect_repository ---


async def test_reports_nothing_for_an_empty_directory(tmp_path):
    result = await _tool("inspect_repository").handler(path=str(tmp_path))
    assert "No recognized" in result


async def test_missing_path_returns_error(tmp_path):
    result = await _tool("inspect_repository").handler(path=str(tmp_path / "nope"))
    assert result.startswith("Error:")


async def test_detects_python_and_fastapi(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\ndependencies = ["fastapi>=0.115", "uvicorn"]\n'
    )

    result = await _tool("inspect_repository").handler(path=str(tmp_path))

    assert "Python (pyproject.toml)" in result
    assert "FastAPI (pyproject.toml)" in result
    assert "Django" not in result
    assert "Flask" not in result


async def test_detects_js_and_react(tmp_path):
    (tmp_path / "package.json").write_text(
        json.dumps({"name": "x", "dependencies": {"react": "^18.0.0"}})
    )

    result = await _tool("inspect_repository").handler(path=str(tmp_path))

    assert "JavaScript/TypeScript (package.json)" in result
    assert "React (package.json)" in result
    assert "Next.js" not in result


async def test_detects_docker_and_github_actions(tmp_path):
    (tmp_path / "Dockerfile").write_text("FROM python:3.11\n")
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text("name: CI\non: [push]\njobs: {}\n")

    result = await _tool("inspect_repository").handler(path=str(tmp_path))

    assert "Docker (Dockerfile)" in result
    assert "GitHub Actions" in result


async def test_ignores_node_modules_contents(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"name": "x"}))
    junk_dir = tmp_path / "node_modules" / "some-package"
    junk_dir.mkdir(parents=True)
    (junk_dir / "Cargo.toml").write_text("[package]\n")  # would falsely suggest Rust if scanned

    result = await _tool("inspect_repository").handler(path=str(tmp_path))

    assert "Rust" not in result


async def test_kubernetes_manifest_content_sniff(tmp_path):
    (tmp_path / "deployment.yaml").write_text(
        "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: x\n"
    )
    (tmp_path / "unrelated.yml").write_text("some_setting: true\nother_setting: false\n")

    result = await _tool("inspect_repository").handler(path=str(tmp_path))

    assert "Kubernetes (deployment.yaml)" in result
    assert "unrelated.yml" not in result


async def test_detects_laravel(tmp_path):
    (tmp_path / "composer.json").write_text(
        json.dumps({"require": {"laravel/framework": "^10.0"}})
    )

    result = await _tool("inspect_repository").handler(path=str(tmp_path))

    assert "PHP (composer.json)" in result
    assert "Laravel (composer.json)" in result


# --- git tools ---


@pytest.fixture
def git_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _run(["git", "init"], repo)
    _run(["git", "config", "user.email", "test@example.com"], repo)
    _run(["git", "config", "user.name", "Bruce Test"], repo)
    (repo / "file.txt").write_text("hello\n")
    _run(["git", "add", "."], repo)
    _run(["git", "commit", "-m", "initial commit"], repo)
    return repo


async def test_git_branch_reports_real_branch(git_repo):
    result = await _tool("git_branch").handler(path=str(git_repo))
    assert result  # non-empty; exact default branch name varies by git config


async def test_git_log_shows_real_commit(git_repo):
    result = await _tool("git_log").handler(path=str(git_repo), limit=5)
    assert "initial commit" in result


async def test_git_status_shows_clean_tree_then_a_real_change(git_repo):
    clean = await _tool("git_status").handler(path=str(git_repo))
    assert "file.txt" not in clean  # nothing pending right after commit

    (git_repo / "file.txt").write_text("changed\n")
    dirty = await _tool("git_status").handler(path=str(git_repo))
    assert "file.txt" in dirty


async def test_git_diff_shows_real_uncommitted_change(git_repo):
    (git_repo / "file.txt").write_text("changed content\n")
    result = await _tool("git_diff").handler(path=str(git_repo))
    assert "changed content" in result


async def test_git_status_on_non_git_directory_returns_error(tmp_path):
    result = await _tool("git_status").handler(path=str(tmp_path))
    assert result.startswith("Error:")


async def test_git_tool_on_missing_path_returns_error(tmp_path):
    result = await _tool("git_status").handler(path=str(tmp_path / "nope"))
    assert result.startswith("Error:")


async def test_git_log_limit_is_bounded(git_repo):
    # a limit far beyond available commits should not error
    result = await _tool("git_log").handler(path=str(git_repo), limit=999)
    assert "initial commit" in result
