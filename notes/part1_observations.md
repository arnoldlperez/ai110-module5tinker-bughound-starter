# Part 1 Observations: Exploring the Agentic Workflow

Date: 2026-11-29. Offline only (no Gemini calls). All 4 files in `sample_code/` were run twice: once with `MockClient`, which is what the app's "Heuristic only" mode uses, and once with `client=None` (pure heuristics).

## Where each decision happens

| Question | Where | How |
|---|---|---|
| What problems exist? | `bughound_agent.py` `analyze()` → `_heuristic_analyze()` | Substring/regex checks: `print(` is Low, bare `except:` is High, `TODO` is Medium |
| How to change the code? | `bughound_agent.py` `propose_fix()` → `_heuristic_fix()` | Regex rewrites: bare `except:` → `except Exception as e:`, `print(` → `logging.info(` |
| Is the change safe? | `reliability/risk_assessor.py` `assess_risk()` | Starts at 100 and subtracts points for issue severity and structural changes. Auto-fix only if score ≥ 75 ("low") |
| What if the result is questionable? | `bughound_agent.py` `run()`, REFLECT step | Unparseable model output falls back to heuristics. Any fix that isn't low risk is logged as "Human review recommended" |

## Results

| Sample | MockClient (app "Heuristic" mode) | client=None (pure heuristics) |
|---|---|---|
| cleanish.py | 0 issues, score 100, auto-fix YES (unchanged code) | same |
| flaky_try_except.py | score 5, high, NO (code replaced by mock comment) | score 55, medium, NO |
| mixed_issues.py | score 0, high, NO (code replaced by mock comment) | score 30, high, NO |
| print_spam.py | score 45, medium, NO (code replaced by mock comment) | **score 95, low, auto-fix YES** |

## Findings

1. **"Heuristic only" mode is not the heuristic path.** The app passes `MockClient`. It has a `complete()` method, so `_can_call_llm()` returns True. The trace says "Using LLM analyzer", the JSON parse fails, and the agent falls back to heuristics. For the fix it says "Using LLM fixer" and returns `# MockClient: no rewrite available in offline mode.`, which replaces the whole snippet. The risk assessor caught this (shorter code, missing `return`), so the guardrails worked here. But the trace never says "Using heuristic analyzer (offline mode)" as the instructions describe.
2. **A behavior-breaking fix was auto-approved.** In `print_spam.py`, `print("Hello", name)` → `logging.info("Hello", name)`. I verified that this raises `--- Logging error ---` (not all arguments converted), and `logging.info` is hidden at the default WARNING level, so the output disappears. Score 95, auto-fix YES. The risk checks never look at whether a fix changes behavior.
3. **A correct fix is penalized for the issue it fixes.** The bare-except fix in `flaky_try_except.py` loses 40 points for the High issue plus 5 for "bare except modified" (score 55), so it goes to a human. Severity measures how bad the original code was, not how risky the fix is.
4. Smaller ones: the `TODO` in `mixed_issues.py` says it's intentional but is still flagged Medium. The `e` in `except Exception as e` is unused. The rules use substring matching (`"return" in code`), so they can be fooled by comments or strings.

## Starter-code issues noted (not fixed yet)

- `GeminiClient.complete()` swallows all exceptions and returns `""`. The agent then logs only "not parseable JSON", so API failures look like parse failures, and the app's "API Error" warning never shows.
- The `temperature` value is stored but never passed to `generate_content`.
