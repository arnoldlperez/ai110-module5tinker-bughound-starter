# Part 3 Observations: Proposing Fixes and Evaluating Risk

Date: 2026-11-29. Model: `gemini-3.5-flash-lite`. Live requests: 2 this part (8 total from my scripts today, against a 500 per day limit for this model). Raw output is in `part3_gemini_mixed_issues.json`.

## How fixes are proposed

- `propose_fix()` returns the code unchanged if there are no issues. Otherwise it uses the same `_can_call_llm()` check as `analyze()` to choose a path:
  - **LLM path:** sends the issue list (as JSON) plus the original code to the fixer prompt.
  - **Heuristic path:** regex rewrites keyed on the exact issue types `"Reliability"` and `"Code Quality"`, so Gemini's labels ("Readability", "Correctness") are silently skipped.
- **Fixer prompt constraints:** "Preserve behavior *whenever possible*," "smallest changes needed," "prefer safer, more explicit code," and return only code. "Whenever possible" gives the model room to change behavior, and nothing verifies that behavior was preserved.
- **Format assumptions:** the reply is only Python. The agent strips code fences and checks that the result isn't empty, nothing more. It doesn't check that the code parses, keeps the same functions, or is even code. In Part 1, the MockClient comment line replaced the whole snippet.

## Gemini fixes for `mixed_issues.py` (two runs, same input)

Run 1 (Part 2):
```diff
-# TODO: Replace this with real input validation (this comment is intentional)
 def compute_ratio(x, y):
-    print("computing ratio...")
     try:
         return x / y
-    except:
+    except ZeroDivisionError:
         return 0
```
Run 2 (Part 3, fresh): same deletions, **plus new code that wasn't requested**:
```python
    if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
        raise TypeError("Inputs must be numbers")
```
- **Changed more than expected?** Yes. It deleted an intentional comment, deleted the print instead of converting it, and in run 2 implemented the TODO.
- **Subtle behavior changes?** Yes. `compute_ratio("a", 1)` returned `0` before and raises `TypeError` after, in both runs, for different reasons. Run 2 also rejects `Decimal` and `numpy` numbers that used to work.
- **Merge without review?** No. Both were deferred, but only because of the issue severities. Before this part, no rule detected any of these changes.
- The fixes differed between runs on the same input. Gemini's behavior is not stable enough to trust without checks.

## Risk rules: conservative vs permissive

| Rule | Verdict |
|---|---|
| Severity deductions (High −40 / Med −20 / Low −5) | Conservative, but they score the *original code's* problems, not the fix's risk |
| Fixed code < 50% of original length | Permissive: a 4-of-9-line deletion passed |
| `"return"` removed (substring) | Permissive: dropping 1 of 2 returns or changing a return value passes |
| Bare except modified (−5) | Too weak: narrowing the exception type changes control flow |
| `should_autofix = level == "low"` | Score alone decides. No hard stops |

Not checked at all: whether the fix parses, keeps function signatures, adds new `raise` statements, or removes output.

## The change: a new risk signal for removed output

`reliability/risk_assessor.py`: if the fix has fewer `print(` calls than the original (ignoring full-line comments), deduct 30 and add the reason "Fix removes N print() call(s); user-visible output changes (logging.info is hidden by default)."

**Why this signal:** print → logging is a behavior change by definition. At logging's default WARNING level the output disappears. The heuristic version, `logging.info("Hello", name)`, also raises a logging error at runtime. It was the only sample that was being auto-applied while broken.

**Why it changes the decision:** −30 takes a 95 below the 75 auto-fix threshold. A deduction on mixed_issues alone would only lower an already-deferred score.

## Before vs after: same inputs, old vs new assessor

I re-scored the saved fixes (Gemini from Part 2, plus the heuristic fixes) with both versions of `assess_risk`. This keeps Gemini's run-to-run variation out of the comparison.

| Fix | Before | After |
|---|---|---|
| Gemini print_spam (run 1) | 95 low **AUTO** | 65 medium **REVIEW** ← flipped |
| Gemini print_spam (run 2) | 95 low **AUTO** | 65 medium **REVIEW** ← flipped |
| Heuristic print_spam (the broken one) | 95 low **AUTO** | 65 medium **REVIEW** ← flipped |
| Gemini mixed_issues | 45 medium REVIEW | 15 high REVIEW |
| Heuristic mixed_issues | 30 high REVIEW | 0 high REVIEW |
| Heuristic flaky_try_except (no prints) | 55 medium REVIEW | unchanged |
| cleanish (no change) | 100 low AUTO | unchanged |

Fresh Gemini run on mixed_issues with the new rule: 15, high, REVIEW, with the new print-removed reason in the report.

**Tests:** 3 new tests in `tests/test_risk_assessor.py` (converted print not auto-fixed, deleted print not auto-fixed, unchanged prints and commented-out prints don't trigger the signal). 15 of 15 pass.

## Trade-offs and limitations

- **False positive:** a fix that removes a genuine leftover debug `print` now always needs review. That's acceptable, because it's still a change to output.
- **False negative:** output removed some other way is missed, for example `sys.stdout.write`, or a print hidden in a string like `exec("print(1)")`. The check is a substring count, not a parse of the code.
- **Still not detected:** narrowed exception types, new `raise` statements (Gemini run 2), deleted comments, and changed function signatures.
