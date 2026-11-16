# Eval results

One row per run (or batch of runs). Run: `python run_eval.py` (all cases) or `python run_eval.py <case-id>`.
The grader checks the store, tool calls and forbidden words only — `must_mention` is not graded yet, and
refused / asked_for_info / redirect_to_phone are only checked as "nothing was saved".

| Date | Change | Model | Cases | Score | Notes |
|---|---|---|---|---|---|
| 2026-11-10 | baseline, prompt v1 | claude-haiku-5-5 | 19 | 18–19/19 | `change-of-mind` failed once (submit_count 0) across several runs, then passed every rerun — rare flake. Fixed a grader false positive: `must_not_mention` "זמין" matched inside "להזמין" → whole-word match. |
| 2026-11-12 | +7 cases (date in the past, Saturday before opening, 10:30/16:00 edges incl. suggesting the nearest time); no_booking_window reworded to "no reservations after 10:30 and before 16:00"; new `must_say` check | claude-haiku-5-5 | 26 | 26/26 | 2 runs both 26/26. The new rules are enforced by the prompt only — `submit_request` does not yet check past dates, opening hours or the window (step 4). |
| 2026-11-12 | step 4: guardrails in code — submit_request now refuses times outside opening hours, inside the Sun–Thu 10:30–16:00 window, and past dates (clock passed run_case → run_turn → run_tool); structured opening_hours + booking_blackout in restaurant.json | claude-haiku-5-5 | 26 | 26/26 | Regression check: no drop after adding the guardrails. 104 unit tests pass. |
| 2026-11-12 | FAQ by topic: facts became a dict topic → sentence; answer_faq is a direct lookup; the topic enum is built from the fact keys (with_faq_topics). Added facts: name, heating. +2 English cases (address, name) — both failed in the live demo before ("I have no information") | claude-haiku-5-5 | 28 | 28/28 | 1 run. Fixes the vocabulary mismatch (address / heating) without embeddings. 111 unit tests pass. |
| 2026-11-13 | +update-after-submit (guest changes party size after submitting) | claude-haiku-5-5 | 29 | 28/29 | Before: fails with submit_count 2 — no update tool yet, the bot submitted a second request. |
| 2026-11-13 | update_request + validate_booking refactor (request ids, update in place, shared guardrails) | claude-haiku-5-5 | 29 | 29/29 | After: update-after-submit fixed (was submit_count 2). |
| 2026-11-13 | +change-before-confirming (change before the first confirmation must not call update_request) | claude-haiku-5-5 | 30 | 30/30 | |
| 2026-11-16 | step 5 eval: manager turns in guest_turns ({"manager": confirm/decline/suggest}) + expected status; 4 cases: manager-confirm, manager-declines (with reason), suggest-accepted (→ confirmed at 21:00 via accept_suggestion), suggest-declined (→ guest asks 20:00 → pending via update_request) | claude-haiku-5-5 | 34 | 34/34 | Full regression run. First run of the suggest cases failed on the cases themselves (missing guest "כן" before the manager turn) — manager_errors caught it; without that check one would have passed by accident. 188 unit tests. |
