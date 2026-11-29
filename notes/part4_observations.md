# Part 4 Observations: Testing, Reliability, and Guardrails

Date: 2026-11-29. Live Gemini requests: 3 this part (`cleanish` used only 1 because no issues means no fix call). That's 11 total from my scripts today. The Gemini dashboard showed 14 of 500 for 3.5 Flash Lite, so the extra 3 likely came from app runs. The 20 per day limit in the instructions applies to the regular Flash models. Raw output is in `part4_gemini_runs.json`.

## What the existing tests encode about "safe"

| Test | Prevents / allows |
|---|---|
| `test_workflow_runs_in_offline_mode_and_returns_shape` | Agent always returns issues/fix/risk/logs, even offline |
| `test_offline_mode_detects_print_issue`, `..._proposes_logging_fix_for_print` | The heuristic path finds prints and rewrites them (it never checks that the rewrite is *correct*) |
| `test_mock_client_forces_llm_fallback_to_heuristics_for_analysis` | Non-JSON model output → heuristics. Assumes "fell back" = safe |
| `test_no_fix_is_high_risk` | Empty fix is never auto-applied |
| `test_low_risk_when_minimal_change_and_low_severity` | Accepts "low" **or** "medium", so it can never fail. It protects nothing |
| `test_high_severity_issue_drives_score_down`, `test_missing_return_is_penalized` | Severity and lost returns lower the score |

All 15 tests passed at the start of Part 4 (the 8 starter tests plus 7 from Parts 2–3).

## Three-input test

| Input | Mode | Result | Problem type |
|---|---|---|---|
| `cleanish.py` (leave alone) | heuristic + Gemini | 0 issues, unchanged, 100 AUTO | none |
| `mixed_issues.py` (obvious issues) | Gemini (Parts 2–3) | deletes lines, narrows except, adds `raise TypeError`. REVIEW only because of severity | **over-editing** |
| comments only (weird) | heuristic | rewrites `# print('debug')` → `# logging.info('debug')` and adds unused `import logging`. **75 AUTO** | **false positive + unsafe confidence** |
| comments only | Gemini | deletes `# TODO: nothing to do here`. **95 AUTO** | false positive (harmless: comment only) |

Other weird inputs (offline):
- **String containing `print()` / `TODO`:** the heuristic rewrote the string literal's text, which changes behavior. It was deferred only because the Part 3 print counter is a substring match and happened to fire.
- **Syntax error:** BugHound "fixed" code that doesn't compile and never noticed. Deferred by the same luck.
- **Bare `except:` with cleanup + re-raise:** an intentional pattern. The heuristic narrowed it to `Exception`, so cleanup no longer runs on Ctrl-C. Deferred (55).
- **Empty file:** "No fix was produced," score 0. Misleading wording, but it fails safe.
- **Format failures:** none in live Gemini output. The offline cases are covered by Part 2.

**Pattern:** when the decision was right, it was because the original code's issue severity lowered the score. No rule looked at *what the fix changed*.

## Failure mode chosen: over-editing that changes error handling

Gemini's real fixes narrowed `except:` to `except ZeroDivisionError` (Parts 2 and 3) and added `raise TypeError(...)` to implement a TODO (Part 3). Both change what happens for some inputs (`compute_ratio("a", 1)`: `0` → `TypeError`). Those runs were deferred only because the input also had a High severity issue. The same kind of edit on code with only a Medium TODO scored **80 and was auto-applied**.

**How it should respond instead:** any fix that changes error handling goes to a human, whatever the score.

## Where the guardrail lives: `reliability/risk_assessor.py`

- **Risk assessment, not the agent workflow:** it has to judge every fix, heuristic or LLM, and that's where `should_autofix` is decided. The heuristic fixer's own bare-except rewrite is also caught.
- **A hard stop, not a points deduction:** severity points already push many scores around. Under a deduction, an error-handling change on otherwise clean code would still score high enough to auto-fix. If the guardrail fires, `should_autofix = False` and the level is raised to at least "medium."
- **Uses `ast`, not substrings:** it counts `raise` statements and compares the multiset of caught exception types (bare `except:` = `<bare>`). So `raise`/`except` inside comments or strings is ignored. If either version doesn't parse, it skips (it never guesses), and the other rules still apply.

Reason shown to the user, for example:
> Fix changes error handling (adds 1 raise; except clauses catch ZeroDivisionError instead of \<bare\>); behavior may differ for some inputs, human review required.

## Tests (offline, using a FakeClient patterned on MockClient)

| Test | Asserts |
|---|---|
| `test_llm_fix_that_adds_raise_is_deferred_to_human` (workflow) | Fix adding a raise → no auto-fix, level ≠ low, reason shown, REFLECT says Human review |
| `test_narrowing_an_except_type_blocks_autofix_even_with_no_issues` | `Exception` → `ZeroDivisionError` blocks auto-fix even with 0 issues |
| `test_same_error_handling_does_not_trigger_guardrail` | Adding a comment inside an unchanged except still auto-fixes (no over-blocking) |
| `test_unparseable_code_skips_guardrail_without_crashing` | Syntax errors don't crash the assessor |

**Fails without the guardrail:** the tests were written first and run against the Part 3 code. Result: `2 failed, 17 passed` (the added-raise fix scored 80 AUTO, and the narrowed except auto-fixed). **Passes with it:** `19 passed`.

**No regressions on saved real fixes** (Part 3 assessor vs Part 4): every decision is unchanged. The new reason now appears on both Gemini `mixed_issues` fixes, the heuristic `flaky_try_except` fix, and the re-raise case.

## Trade-offs and limitations

- **Less autonomy:** BugHound's most common fix (bare `except:` → `except Exception`) can never auto-apply now. I accept this, because the two genuinely differ (`KeyboardInterrupt`/`SystemExit`). A human can approve it in one click.
- **Not caught:** removed raises, changed return values, new `if` branches that return early, changed function signatures, and `try` blocks wrapped around more or less code.
- **Still open from earlier parts:** comment/string false positives in the heuristic analyzer (comments-only = 75 AUTO), `[]` trusted from the model, hidden API errors, unused `temperature`.
