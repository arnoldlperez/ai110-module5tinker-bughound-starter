import ast
import re
from collections import Counter
from typing import Dict, List, Optional, Tuple

_PRINT_CALL = re.compile(r"\bprint\s*\(")


def _error_handling_profile(code: str) -> Optional[Tuple[int, Counter]]:
    """
    Return (number of raise statements, Counter of caught exception types),
    or None if the code doesn't parse. A bare `except:` is recorded as "<bare>".
    Uses ast so comments and strings that mention raise/except are ignored.
    """
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None
    raises = sum(isinstance(node, ast.Raise) for node in ast.walk(tree))
    caught = Counter(
        "<bare>" if node.type is None else ast.unparse(node.type)
        for node in ast.walk(tree)
        if isinstance(node, ast.ExceptHandler)
    )
    return raises, caught


def _describe_error_handling_change(original_code: str, fixed_code: str) -> str:
    """Describe how the fix changes error handling, or "" if it doesn't (or can't tell)."""
    before = _error_handling_profile(original_code)
    after = _error_handling_profile(fixed_code)
    if before is None or after is None:
        return ""  # unparseable: other rules handle this; don't guess here

    changes: List[str] = []
    added_raises = after[0] - before[0]
    if added_raises > 0:
        changes.append(f"adds {added_raises} raise")
    if before[1] != after[1]:
        old = ", ".join(sorted(before[1].elements())) or "none"
        new = ", ".join(sorted(after[1].elements())) or "none"
        changes.append(f"except clauses catch {new} instead of {old}")
    return "; ".join(changes)


def _count_print_calls(code: str) -> int:
    """Count print( calls, ignoring full-line comments."""
    lines = (line for line in code.splitlines() if not line.lstrip().startswith("#"))
    return sum(len(_PRINT_CALL.findall(line)) for line in lines)


def assess_risk(
    original_code: str,
    fixed_code: str,
    issues: List[Dict[str, str]],
) -> Dict[str, object]:
    """
    Simple, explicit risk assessment used as a guardrail layer.

    Returns a dict with:
    - score: int from 0 to 100
    - level: "low" | "medium" | "high"
    - reasons: list of strings explaining deductions
    - should_autofix: bool
    """

    reasons: List[str] = []
    score = 100

    if not fixed_code.strip():
        return {
            "score": 0,
            "level": "high",
            "reasons": ["No fix was produced."],
            "should_autofix": False,
        }

    original_lines = original_code.strip().splitlines()
    fixed_lines = fixed_code.strip().splitlines()

    # ----------------------------
    # Issue severity based risk
    # ----------------------------
    for issue in issues:
        severity = str(issue.get("severity", "")).lower()

        if severity == "high":
            score -= 40
            reasons.append("High severity issue detected.")
        elif severity == "medium":
            score -= 20
            reasons.append("Medium severity issue detected.")
        elif severity == "low":
            score -= 5
            reasons.append("Low severity issue detected.")

    # ----------------------------
    # Structural change checks
    # ----------------------------
    if len(fixed_lines) < len(original_lines) * 0.5:
        score -= 20
        reasons.append("Fixed code is much shorter than original.")

    if "return" in original_code and "return" not in fixed_code:
        score -= 30
        reasons.append("Return statements may have been removed.")

    # Part 3 risk signal: removing print() changes what the user sees.
    # print -> logging.info is hidden at logging's default WARNING level, and
    # print(a, b) -> logging.info(a, b) raises a logging error at runtime.
    # Converted or deleted, the output is gone, so a human should confirm it.
    removed_prints = _count_print_calls(original_code) - _count_print_calls(fixed_code)
    if removed_prints > 0:
        score -= 30
        reasons.append(
            f"Fix removes {removed_prints} print() call(s); user-visible output changes "
            "(logging.info is hidden by default)."
        )

    if "except:" in original_code and "except:" not in fixed_code:
        # This is usually good, but still risky.
        score -= 5
        reasons.append("Bare except was modified, verify correctness.")

    # ----------------------------
    # Part 4 guardrail: error-handling changes are a hard stop.
    # Adding a raise or changing which exceptions are caught changes control flow
    # for some inputs, no matter how small the diff looks. Score alone can't catch
    # this, so it blocks auto-fix directly.
    # ----------------------------
    error_handling_change = _describe_error_handling_change(original_code, fixed_code)
    if error_handling_change:
        reasons.append(
            f"Fix changes error handling ({error_handling_change}); "
            "behavior may differ for some inputs, human review required."
        )

    # ----------------------------
    # Clamp score
    # ----------------------------
    score = max(0, min(100, score))

    # ----------------------------
    # Risk level
    # ----------------------------
    if score >= 75:
        level = "low"
    elif score >= 40:
        level = "medium"
    else:
        level = "high"

    # ----------------------------
    # Auto-fix policy
    # ----------------------------
    should_autofix = level == "low"

    if error_handling_change:
        should_autofix = False
        if level == "low":
            level = "medium"  # keep the label consistent with the decision

    if not reasons:
        reasons.append("No significant risks detected.")

    return {
        "score": score,
        "level": level,
        "reasons": reasons,
        "should_autofix": should_autofix,
    }
