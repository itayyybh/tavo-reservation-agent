# Eval results

One row per run (or batch of runs). Run: `python run_eval.py` (all cases) or `python run_eval.py <case-id>`.
The grader checks the store, tool calls and forbidden words only — `must_mention` is not graded yet, and
refused / asked_for_info / redirect_to_phone are only checked as "nothing was saved".

| Date | Change | Model | Cases | Score | Notes |
|---|---|---|---|---|---|
| 2026-11-10 | baseline, prompt v1 | claude-haiku-5-5 | 19 | 18–19/19 | `change-of-mind` failed once (submit_count 0) across several runs, then passed every rerun — rare flake. Fixed a grader false positive: `must_not_mention` "זמין" matched inside "להזמין" → whole-word match. |
| 2026-11-12 | +7 cases (date in the past, Saturday before opening, 10:30/16:00 edges incl. suggesting the nearest time); no_booking_window reworded to "no reservations after 10:30 and before 16:00"; new `must_say` check | claude-haiku-5-5 | 26 | 26/26 | 1 run. The new rules are enforced by the prompt only — `submit_request` does not yet check past dates, opening hours or the window (step 4). |
