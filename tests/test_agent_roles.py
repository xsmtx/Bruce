"""Unit tests for agents/roles.py's parsing helpers — pure functions, no
LLM calls needed. `parse_reviewer_verdict` is already covered indirectly
via test_agent_coordinator.py; these cover the slice-2 additions."""

from __future__ import annotations

from bruce.agents.roles import parse_architect_output, parse_planner_output


def test_parse_planner_output_recognizes_all_valid_executors():
    for value in ("coder", "devops", "writer", "research", "meeting"):
        executor, plan = parse_planner_output(f"EXECUTOR: {value}\n1. Do the thing.")
        assert executor == value
        assert plan == "1. Do the thing."


def test_parse_planner_output_is_case_insensitive():
    executor, plan = parse_planner_output("executor: DevOps\n1. Deploy it.")
    assert executor == "devops"
    assert plan == "1. Deploy it."


def test_parse_planner_output_defaults_to_coder_when_line_missing():
    executor, plan = parse_planner_output("1. Just do it.\n2. Then done.")
    assert executor == "coder"
    assert plan == "1. Just do it.\n2. Then done."


def test_parse_planner_output_defaults_to_coder_on_invalid_value_but_still_strips_line():
    executor, plan = parse_planner_output("EXECUTOR: something-weird\n1. Do X.")
    assert executor == "coder"
    assert plan == "1. Do X."
    assert "EXECUTOR:" not in plan


def test_parse_planner_output_handles_trailing_punctuation_on_value():
    executor, plan = parse_planner_output("EXECUTOR: writer.\n1. Write it up.")
    assert executor == "writer"


def test_parse_planner_output_single_line_response():
    executor, plan = parse_planner_output("EXECUTOR: coder")
    assert executor == "coder"
    assert plan == ""


def test_parse_architect_output_security_review_yes():
    approach, security_review = parse_architect_output(
        "Use a REST API with token auth.\nSECURITY_REVIEW: YES"
    )
    assert security_review is True
    assert "REST API" in approach


def test_parse_architect_output_security_review_no():
    approach, security_review = parse_architect_output("Just a local script.\nSECURITY_REVIEW: NO")
    assert security_review is False


def test_parse_architect_output_case_insensitive():
    _, security_review = parse_architect_output("Something.\nsecurity_review: yes")
    assert security_review is True


def test_parse_architect_output_defaults_to_false_when_marker_missing():
    approach, security_review = parse_architect_output("No marker in this response at all.")
    assert security_review is False
    assert approach == "No marker in this response at all."
