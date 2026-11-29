# Part 2 Observations: Integrating an AI Analyzer

Date: 2026-11-29. Model: `gemini-3.5-flash-lite`. Live requests used: 6 (2 samples × 2 calls before the change, plus `print_spam.py` × 2 calls after). Raw responses are saved in `part2_gemini_baseline.json` and `part2_gemini_after_change.json`. I called Gemini through a recording client that saves raw text and real exceptions, because the starter `GeminiClient` hides both.

## What the analyzer prompt expects back

- **Constraints:** ONLY valid JSON, with no markdown, backticks or commentary. Return `[]` if there are no issues. Each issue is `{"type", "severity": "Low"|"Medium"|"High", "msg"}`.
- **Assumptions the agent makes:** the model follows the format. The parser is lenient about the *wrapper*: it finds the first `[...]` even inside prose or code fences. Before my change it trusted the *contents* completely. Any dict was accepted, a missing severity became `"Unknown"`, and non-dict items were silently skipped.
- **Where heuristic vs AI analysis is chosen:** `analyze()` calls `_can_call_llm()`. Any client with a `complete()` method counts as an LLM, which is why `MockClient` takes the LLM path (Part 1, finding 1).
- **Where output is parsed and validated:** `_parse_json_array_of_issues()` handles parsing. Validation is the new `_validate_issues()`.

## Heuristic vs Gemini

| | Heuristic | Gemini |
|---|---|---|
| print_spam issues | print → "Code Quality" Low | print → "Maintainability" Low (then "Readability" on the re-run) |
| print_spam fix | `logging.info("Hello", name)`, which raises a logging error at runtime | `logger.info("Hello %s", name)`, which is correct |
| print_spam decision | auto-fix (95) | auto-fix (95) |
| mixed_issues issues | TODO Medium, print Low, bare except High | TODO Low, print Low ("Readability"), bare except High |
| mixed_issues fix | Keeps all lines, print → logging | Deletes the TODO comment and the print line, narrows to `except ZeroDivisionError` |
| mixed_issues decision | human review (30) | human review (45) |

- Gemini's fixes were better quality but not minimal. In mixed_issues it removed a line instead of converting it. Narrowing to `ZeroDivisionError` changes behavior: `compute_ratio("a", 1)` returned 0 before and now raises `TypeError`. The risk scorer didn't flag either change. The fix went to a human only because of the issue severities.
- **Labels are not stable.** The same input got "Maintainability" and then "Readability". The heuristic fixer only acts on `type == "Code Quality"` or `"Reliability"`, so Gemini-labelled issues sent to the fallback fixer are silently never fixed.
- Both live analyzer responses were clean JSON. Malformed output was tested offline with a fake client (below).

## What happens when the output doesn't follow the structure

8 fake analyzer outputs were run on `flaky_try_except.py` (real High issue). The fake fix narrowed the bare except.

| Model output | Before change | After change |
|---|---|---|
| fenced JSON / prose + JSON | recovered, 55, review | same |
| `""` (what `GeminiClient` returns on any API error) | heuristics, 55, review (logged as a JSON parse failure) | same |
| severity `"Critical"` | **95, auto-fix** | 55, review |
| missing severity | **95, auto-fix** | 55, review |
| wrong keys (`issue`/`level`) | **95, auto-fix** | 55, review |
| list of strings | **0 issues, 100, "safe"** | 55, review |
| `[]` | 0 issues, 100, "safe" | same (still trusted, a known limitation) |

**Failure mode: the analyzer failed open.** Unrecognized severities deduct 0 points in `assess_risk`, so the worse the model's output, the *safer* the fix looked.

## The change

`bughound_agent.py`:
- `_validate_issues()` keeps only dicts with a severity of Low/Medium/High (case-insensitive, normalized) and a non-empty `msg`.
- If **any** item is malformed, the agent distrusts the whole analysis and falls back to heuristics, with a log entry like "LLM returned 1 of 2 item(s) as malformed issues ... Falling back to heuristics."

**Why "any" and not "only drop the bad ones":** my first version dropped bad items and kept the rest. A test case of one valid Low issue plus a bare-except item with a blank severity scored 90 and **auto-applied** the fix. The dropped item was the most severe one. So I tightened the rule.

**Tests:** 4 new offline tests in `tests/test_agent_workflow.py` (valid output accepted and normalized, unknown severity, wrong keys or non-dict items, partially malformed). 12 of 12 pass.

**Re-run on the same input (Gemini, print_spam):** valid output is still accepted, with the same issues and decision (95, auto-fix). The change only triggers on malformed output.

## Limitations still open

- `[]` is trusted. The model can "find nothing" and the original code passes as safe.
- API errors are still hidden. `GeminiClient` returns `""`, so the app's "API Error" warning never appears.
- `temperature` is never sent to Gemini.
- The print_spam auto-fix is only safe because Gemini happened to write `%s`. The heuristic fix gets the same 95 and breaks.
