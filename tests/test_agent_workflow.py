from bughound_agent import BugHoundAgent
from llm_client import MockClient


def test_workflow_runs_in_offline_mode_and_returns_shape():
    agent = BugHoundAgent(client=None)  # heuristic-only
    code = "def f():\n    print('hi')\n    return True\n"
    result = agent.run(code)

    assert isinstance(result, dict)
    assert "issues" in result
    assert "fixed_code" in result
    assert "risk" in result
    assert "logs" in result

    assert isinstance(result["issues"], list)
    assert isinstance(result["fixed_code"], str)
    assert isinstance(result["risk"], dict)
    assert isinstance(result["logs"], list)
    assert len(result["logs"]) > 0


def test_offline_mode_detects_print_issue():
    agent = BugHoundAgent(client=None)
    code = "def f():\n    print('hi')\n    return True\n"
    result = agent.run(code)

    assert any(issue.get("type") == "Code Quality" for issue in result["issues"])


def test_offline_mode_proposes_logging_fix_for_print():
    agent = BugHoundAgent(client=None)
    code = "def f():\n    print('hi')\n    return True\n"
    result = agent.run(code)

    fixed = result["fixed_code"]
    assert "logging" in fixed
    assert "logging.info(" in fixed


def test_mock_client_forces_llm_fallback_to_heuristics_for_analysis():
    # MockClient returns non-JSON for analyzer prompts, so agent should fall back.
    agent = BugHoundAgent(client=MockClient())
    code = "def f():\n    print('hi')\n    return True\n"
    result = agent.run(code)

    assert any(issue.get("type") == "Code Quality" for issue in result["issues"])
    # Ensure we logged the fallback path
    assert any("Falling back to heuristics" in entry.get("message", "") for entry in result["logs"])


# ----------------------------
# Part 2: strict validation of LLM analyzer output
# ----------------------------
BARE_EXCEPT_CODE = (
    "def load(path):\n"
    "    try:\n"
    "        return open(path).read()\n"
    "    except:\n"
    "        return None\n"
)
SAFE_FIX = BARE_EXCEPT_CODE.replace("except:", "except OSError:")


class FakeClient:
    """Returns a canned analyzer response, then a canned fix. No network."""

    def __init__(self, analyzer_output, fix_output=SAFE_FIX):
        self.outputs = [analyzer_output, fix_output]

    def complete(self, system_prompt, user_prompt):
        return self.outputs.pop(0) if self.outputs else ""


def _run(analyzer_output):
    return BugHoundAgent(client=FakeClient(analyzer_output)).run(BARE_EXCEPT_CODE)


def test_valid_llm_issues_are_accepted_and_severity_normalized():
    result = _run('[{"type": "Reliability", "severity": "high", "msg": "Bare except."}]')
    assert result["issues"] == [{"type": "Reliability", "severity": "High", "msg": "Bare except."}]
    assert not any("Falling back" in e["message"] for e in result["logs"])


def test_unknown_severity_falls_back_instead_of_lowering_risk():
    # Before Part 2: severity "Critical" deducted 0 points -> score 95 -> auto-fix.
    result = _run('[{"type": "Reliability", "severity": "Critical", "msg": "Bare except."}]')
    assert any("malformed issues" in e["message"] for e in result["logs"])
    assert any(i["severity"] == "High" for i in result["issues"])  # heuristic found it
    assert result["risk"]["should_autofix"] is False


def test_wrong_keys_and_non_dict_items_fall_back_to_heuristics():
    for bad in ['[{"issue": "bare except", "level": "high"}]', '["bare except is bad"]']:
        result = _run(bad)
        assert any("malformed issues" in e["message"] for e in result["logs"]), bad
        assert result["risk"]["should_autofix"] is False, bad


def test_partially_malformed_output_distrusts_whole_analysis():
    # One valid Low item + one bare-except item with a blank severity.
    # Keeping only the Low item scored 90 and auto-applied the fix; the dropped
    # item was the most severe one. Any malformed item -> use heuristics instead.
    result = _run(
        '[{"type": "Style", "severity": "Low", "msg": "Name could be clearer."},'
        ' {"type": "Reliability", "severity": "", "msg": "Bare except."}]'
    )
    assert any("1 of 2 item(s) as malformed" in e["message"] for e in result["logs"])
    assert [i["type"] for i in result["issues"]] == ["Reliability"]  # heuristic result
    assert result["risk"]["should_autofix"] is False


# ----------------------------
# Part 4 guardrail: fixes that change error handling must not auto-apply
# ----------------------------
TODO_CODE = (
    "# TODO: validate inputs\n"
    "def compute_ratio(x, y):\n"
    "    return x / y\n"
)
# Shaped like Gemini's real Part 3 fix: it "implemented" the TODO by adding a raise.
FIX_ADDS_RAISE = (
    "def compute_ratio(x, y):\n"
    "    if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):\n"
    '        raise TypeError("Inputs must be numbers")\n'
    "    return x / y\n"
)
TODO_ISSUE = '[{"type": "Maintainability", "severity": "Medium", "msg": "TODO left in code."}]'


def test_llm_fix_that_adds_raise_is_deferred_to_human():
    agent = BugHoundAgent(client=FakeClient(TODO_ISSUE, fix_output=FIX_ADDS_RAISE))
    result = agent.run(TODO_CODE)

    assert result["risk"]["should_autofix"] is False
    assert result["risk"]["level"] != "low"
    assert any("error handling" in r for r in result["risk"]["reasons"])
    assert any("Human review" in e["message"] for e in result["logs"] if e["step"] == "REFLECT")
