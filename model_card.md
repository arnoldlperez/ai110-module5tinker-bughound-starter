# BugHound Mini Model Card (Reflection)

Supporting evidence for every claim below, including raw Gemini output and before and after scores, is in the `notes/` folder.

---

## 1) What is this system?

**Name:** BugHound

**Purpose:** BugHound analyzes a short Python snippet, proposes a fix, and runs reliability checks on that fix before deciding whether it is safe to apply automatically or should go to a human for review.

**Intended users:** Students learning how agentic workflows and AI reliability checks work. It is a teaching tool and should not be used to edit production code without review.

---

## 2) How does it work?

BugHound runs one pass through a five step loop, and every step writes a line to the agent trace.

1. **Plan.** The agent logs that it is starting a scan and fix workflow. This step is fixed and does not change based on the input.
2. **Analyze.** The agent finds issues. If it has a client with a `complete()` method it sends the code to the model with the analyzer prompt, which asks for a JSON array of issues with a type, a Low, Medium or High severity, and a message. If the reply is not JSON, or after my Part 2 change if any item in it is malformed, the agent falls back to the offline heuristics. The heuristics are simple text checks for `print(`, a bare `except:`, and `TODO`.
3. **Act.** If no issues were found the code is returned unchanged. Otherwise the agent asks the model for a rewritten version using the fixer prompt, or uses the heuristic fixer, which turns a bare `except:` into `except Exception as e:` and `print(` into `logging.info(`.
4. **Test.** `assess_risk` in `reliability/risk_assessor.py` compares the original and fixed code and gives a score from 0 to 100, a risk level, and a list of reasons.
5. **Reflect.** The agent auto-applies the fix only when the assessor says so, and otherwise logs that human review is recommended.

One thing I did not expect is that the app's "Heuristic only" mode does not actually skip the model path. It passes in `MockClient`, which has a `complete()` method, so the agent logs "Using LLM analyzer", gets back text that is not JSON, and falls back to heuristics. For the fix, the mock returns a single comment line that replaces the whole snippet. The risk checks caught this every time, but the trace never says "Using heuristic analyzer" the way the instructions describe. True heuristic mode only happens when the client is `None`.

---

## 3) Inputs and outputs

**Inputs:**

I ran all four files in `sample_code/` in both modes. `cleanish.py` is a small function that already uses logging, `print_spam.py` has prints inside a function with an optional argument, `flaky_try_except.py` reads a file inside a bare `except:`, and `mixed_issues.py` has a TODO comment, a print, and a bare `except:` around a division. I also tested some weird cases on purpose, which were an empty file, a file with only comments, a string that mentions `print()` and `TODO`, a docstring that mentions `except:`, an intentional bare `except:` that cleans up and re-raises, and code with a syntax error. In addition I fed eight malformed analyzer replies to the agent through a fake client, such as an unknown severity, wrong keys, a list of strings, and fenced JSON.

**Outputs:**

The heuristics only ever report three kinds of issues, which are print statements as Low, bare excepts as High, and TODO comments as Medium. Gemini found the same problems but labeled them differently from run to run, so the same print was "Maintainability" once and "Readability" the next time, and it rated the TODO as Low instead of Medium. The heuristic fixes are small regex rewrites. The Gemini fixes were cleaner but larger, since they deleted lines, narrowed exception types, and in one run added new input validation. The risk report showed a score, a level, an auto-fix yes or no, and the reasons behind each deduction. Before my changes, the reasons were almost always about the issue severity of the original code as opposed to what the fix actually changed.

---

## 4) Reliability and safety rules

**Rule 1: Issue severity deductions (High minus 40, Medium minus 20, Low minus 5).**
This rule lowers the score based on how serious the detected issues are, so code with a High issue can never auto-fix on severity alone. That matters because a serious bug usually needs a serious fix, and serious fixes are more likely to change behavior. A false positive is the heuristic `flaky_try_except.py` fix, which is a reasonable fix but still scores 55 and goes to review because the original problem was High, so the rule punishes the fix for the problem it solved. A false negative is the Medium TODO case, where a fix that added a new `raise` scored 80 and would have been auto-applied, because severity says nothing about what the fix did. Before Part 2 this rule also failed open, since an unknown severity like "Critical" deducted zero points and made a fix look safer.

**Rule 2: Return statements may have been removed (minus 30).**
This rule checks whether the word `return` appears in the original but not in the fix. It matters because a missing return quietly changes what a function gives back to its caller, which is one of the easiest ways to break working code. A false positive is a fix that rewrites a comment or string containing the word "return" with no change to the code. A false negative is any fix that removes one of several returns or changes what a return gives back, since the word is still there and the check passes.

**Rule I added in Part 3: Fix removes print() calls (minus 30).**
This rule counts `print(` calls outside of comment lines in the original and the fix, and deducts if the fix has fewer. It matters because converting print to `logging.info` hides the output at logging's default level, and the heuristic version `logging.info("Hello", name)` raises a logging error at runtime. Before this rule that broken fix scored 95 and was auto-applied. A false positive is removing a leftover debug print that nobody needed, which now always needs review. A false negative is output removed another way, such as `sys.stdout.write`.

**Guardrail I added in Part 4: Error handling changes block auto-fix.**
This uses Python's `ast` module to compare the number of `raise` statements and the exception types each `except` catches. Any added raise or changed exception type blocks auto-fix regardless of score. The full reasoning is in sections 5 and 7.

---

## 5) Observed failure modes

**1. BugHound trusted malformed model output and became more confident because of it.**
When I fed the analyzer a reply like `[{"type": "Reliability", "severity": "Critical", "msg": "bare except hides errors"}]` for `flaky_try_except.py`, the agent accepted it, the unknown severity deducted zero points, and the fix scored 95 and was auto-applied. The same happened with a missing severity, wrong keys, and a list of plain strings, which produced zero issues and a score of 100. Correctly formatted output for the same code scored 55 and went to review, so worse output led to more trust. I fixed this in Part 2 by validating every issue and falling back to heuristics if any item is malformed. My first version only dropped the bad items, but a test showed that dropping a malformed High issue and keeping a valid Low one still auto-fixed at 90, so I made the rule stricter.

**2. Gemini over-edited a fix and changed behavior for some inputs.**
For `mixed_issues.py`, Gemini deleted the TODO comment even though it said it was intentional, deleted the print line as opposed to converting it, and changed `except:` to `except ZeroDivisionError:`. In a second run on the same input it also added:

```python
if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
    raise TypeError("Inputs must be numbers")
```

In both versions `compute_ratio("a", 1)` used to return 0 and now raises a `TypeError`. The fix went to review, but only because the original code had a High issue. No rule noticed any of the actual changes.

**3. The heuristic fixer produced a broken fix that was auto-applied.**
For `print_spam.py` the heuristic changed `print("Hello", name)` into `logging.info("Hello", name)`. I ran that line and it prints `--- Logging error ---` because `name` is treated as a format argument with no placeholder, and on top of that `logging.info` is hidden by default. The risk report gave it 95 and auto-fix yes before my Part 3 rule.

**4. The heuristics react to text in comments and strings.**
For a file with only comments, the heuristic rewrote `# print('debug') is disabled on purpose` into `# logging.info('debug') ...`, added an unused `import logging`, and auto-applied it at 75. For a string that mentions `print()`, it rewrote the string itself, which changes what the program outputs. That one went to review, but only because my print counter is also a text match and happened to fire.

---

## 6) Heuristic vs Gemini comparison

Gemini caught the same three kinds of problems as the heuristics on the sample files, and its explanations were more specific, such as noting that a bare except also catches `SystemExit` and `KeyboardInterrupt`. It did not find anything the heuristics completely missed on these samples, but it did skip the false positive the heuristics made in a comment.

The heuristics were consistent, since the same input always gave the same issues, labels, and fix. Gemini was not. On identical input it changed category labels between runs and produced two different fixes for `mixed_issues.py`. That inconsistency is a real problem in this system, because the heuristic fixer only acts on the exact labels "Reliability" and "Code Quality", so a Gemini issue labeled "Readability" that falls back to the heuristic fixer is never fixed.

The fixes differed the most. Gemini's print fix was correct where the heuristic one was broken, since it used `logger.info("Hello %s", name)`. On the other hand, Gemini went well past the "smallest changes needed" instruction in the prompt by deleting lines and adding validation nobody asked for. The heuristic fixes were small and predictable but sometimes wrong.

The risk scorer matched my intuition on `cleanish.py` and on the cases with a bare except, but I disagreed with it on `print_spam.py`, where both fixes were auto-applied even though one was broken and both removed visible output. I also disagreed with it on `mixed_issues.py`, where it reached the right decision for the wrong reason.

---

## 7) Human-in-the-loop decision

**Scenario.** BugHound should refuse to auto-fix whenever a fix changes error handling, meaning it adds a `raise` or changes which exceptions an `except` catches. That is exactly what Gemini did to `mixed_issues.py`, and a fix like that can look small in a diff while changing what happens for real inputs. When I gave a fix shaped like Gemini's to code that only had a Medium TODO, it scored 80 and was auto-applied.

**Trigger.** In `reliability/risk_assessor.py` I parse the original and the fix with `ast`, count `raise` statements, and compare the set of caught exception types, where a bare `except:` counts as its own type. If the fix adds a raise or changes those types, `should_autofix` is forced to false and the risk level is raised to at least medium. If either version does not parse, the check is skipped instead of guessing, and the other rules still apply.

**Where it lives.** I put it in the risk assessor instead of the agent workflow or the UI, because that is where every fix gets judged, whether it came from Gemini or the heuristics. I made it a hard stop as opposed to a point deduction, because the severity points already move scores around so much that a deduction alone would not reliably block it.

**Message shown to the user.** For example, "Fix changes error handling (adds 1 raise; except clauses catch ZeroDivisionError instead of \<bare\>); behavior may differ for some inputs, human review required."

I wrote the tests before the guardrail and confirmed two of them failed against the old code, then passed after. The trade-off is that BugHound's most common fix, turning a bare `except:` into `except Exception`, can now never be applied automatically. I think that is right, since the two really do behave differently for things like Ctrl-C, but it does make the agent take action less often.

---

## 8) Improvement idea

I would add a cross-check between Gemini's analysis and the offline heuristics. Right now, if Gemini returns an empty list `[]`, the agent trusts it, returns the code unchanged, and reports a score of 100 with auto-fix yes. That means the model can miss a bare `except:` and BugHound will call the code safe. The change would run the heuristic analyzer alongside Gemini every time, which costs nothing since it is offline, and if the heuristics find a High issue that Gemini did not report, the agent adds it to the issue list and logs that the model missed it.

This is a few lines in `analyze()` and it is easy to measure. A test with a fake client that returns `[]` for code with a bare `except:` currently gets 100 and auto-fix yes, and after the change it would report the High issue and defer to a human. It also keeps Gemini as the main analyzer instead of replacing it, which fits the idea of treating the model as one tool the agent can check.

---

## Limitations I am aware of

All of my rules are still fairly shallow. The print rule and the return rule are text matches, the guardrail does not notice removed raises, changed return values, new early returns, or changed function signatures, and BugHound never checks whether a fix is valid Python before scoring it. The starter `GeminiClient` also hides every API error by returning an empty string, so a quota or network failure looks like a parsing problem in the trace, and the app's "API Request Failed" warning can never appear. Finally, the temperature slider is never passed to Gemini, so changing it does nothing.
