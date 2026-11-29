from reliability.risk_assessor import assess_risk


def test_no_fix_is_high_risk():
    risk = assess_risk(
        original_code="print('hi')\n",
        fixed_code="",
        issues=[{"type": "Code Quality", "severity": "Low", "msg": "print"}],
    )
    assert risk["level"] == "high"
    assert risk["should_autofix"] is False
    assert risk["score"] == 0


def test_low_risk_when_minimal_change_and_low_severity():
    original = "import logging\n\ndef add(a, b):\n    return a + b\n"
    fixed = "import logging\n\ndef add(a, b):\n    return a + b\n"
    risk = assess_risk(
        original_code=original,
        fixed_code=fixed,
        issues=[{"type": "Code Quality", "severity": "Low", "msg": "minor"}],
    )
    assert risk["level"] in ("low", "medium")  # depends on scoring rules
    assert 0 <= risk["score"] <= 100


def test_high_severity_issue_drives_score_down():
    original = "def f():\n    try:\n        return 1\n    except:\n        return 0\n"
    fixed = "def f():\n    try:\n        return 1\n    except Exception as e:\n        return 0\n"
    risk = assess_risk(
        original_code=original,
        fixed_code=fixed,
        issues=[{"type": "Reliability", "severity": "High", "msg": "bare except"}],
    )
    assert risk["score"] <= 60
    assert risk["level"] in ("medium", "high")


def test_missing_return_is_penalized():
    original = "def f(x):\n    return x + 1\n"
    fixed = "def f(x):\n    x + 1\n"
    risk = assess_risk(
        original_code=original,
        fixed_code=fixed,
        issues=[],
    )
    assert risk["score"] < 100
    assert any("Return" in r or "return" in r for r in risk["reasons"])


# ----------------------------
# Part 3: removing print() output is a behavior change -> no auto-fix
# ----------------------------
PRINT_SPAM = 'def greet(name):\n    print("Hello", name)\n    return True\n'
LOW_PRINT_ISSUE = [{"type": "Code Quality", "severity": "Low", "msg": "print"}]


def test_print_converted_to_logging_is_not_autofixed():
    # Heuristic fix from print_spam.py: scored 95 and auto-applied before Part 3,
    # but logging.info("Hello", name) raises a logging error and is hidden by default.
    fixed = 'import logging\n\ndef greet(name):\n    logging.info("Hello", name)\n    return True\n'
    risk = assess_risk(PRINT_SPAM, fixed, LOW_PRINT_ISSUE)
    assert risk["should_autofix"] is False
    assert any("print() call" in r for r in risk["reasons"])


def test_print_deleted_outright_is_not_autofixed():
    fixed = "def greet(name):\n    return True\n"
    risk = assess_risk(PRINT_SPAM, fixed, LOW_PRINT_ISSUE)
    assert risk["should_autofix"] is False


def test_unchanged_prints_and_commented_prints_do_not_trigger_signal():
    original = 'def f():\n    # print("debug")\n    print("keep")\n    return 1\n'
    fixed = 'def f():\n    print("keep")\n    return 1\n'  # only the comment was removed
    risk = assess_risk(original, fixed, [])
    assert not any("print() call" in r for r in risk["reasons"])
    assert risk["should_autofix"] is True


# ----------------------------
# Part 4 guardrail: error-handling changes are a hard stop on auto-fix
# ----------------------------
def test_narrowing_an_except_type_blocks_autofix_even_with_no_issues():
    # Gemini's Part 2 fix: except Exception -> except ZeroDivisionError.
    # compute_ratio("a", 1) used to return 0 and now raises TypeError.
    original = "def r(x, y):\n    try:\n        return x / y\n    except Exception:\n        return 0\n"
    fixed = original.replace("except Exception:", "except ZeroDivisionError:")
    risk = assess_risk(original, fixed, issues=[])
    assert risk["should_autofix"] is False
    assert any("error handling" in r for r in risk["reasons"])


def test_same_error_handling_does_not_trigger_guardrail():
    original = "def r(x, y):\n    try:\n        return x / y\n    except ZeroDivisionError:\n        return 0\n"
    fixed = "def r(x, y):\n    try:\n        return x / y\n    except ZeroDivisionError:\n        return 0  # div by zero\n"
    risk = assess_risk(original, fixed, issues=[])
    assert not any("error handling" in r for r in risk["reasons"])
    assert risk["should_autofix"] is True


def test_unparseable_code_skips_guardrail_without_crashing():
    risk = assess_risk("def broken(:\n    pass\n", "def broken(:\n    pass\n", issues=[])
    assert isinstance(risk["score"], int)
