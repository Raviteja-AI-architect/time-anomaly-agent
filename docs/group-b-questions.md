# Group B Detector — Questions for the Team

**Sent:** 2026-05-03
**Owner:** Raviteja Annam
**Audience:** whoever owns the BRD / operations definition of "unapproved time"
**Decision deadline:** 2026-05-04 EOD (so v1.1 can be planned)

The original BRD section for Group B was truncated. We need unambiguous answers to the 15 questions below before any code is written. Most are 1-line answers; #7 may need real discussion.

If you don't know an answer, say "default to industry norm" and we'll write it up that way and you can correct in v1.2.

---

## Section 1 — What does "unapproved" mean?

**Q1.** Bullhorn timesheet `timesheetEntryApprovalStatusLookup` can be: **Draft, Submitted, Approved, Completed, Rejected**. Which of those count as "unapproved" for this alert?

**Q2.** Is there a separate `processingStatus` (Pending / Evaluating / Processing / Completed / Failed) that also matters, or only approval status?

## Section 2 — When does it fire?

**Q3.** How many hours/days after a timesheet is submitted should it be approved before it counts as "stuck"? (24h? 48h? End of next business day?)

**Q4.** Does the threshold depend on the **client** or the **placement**, or one global rule?

**Q5.** Does the clock pause on weekends and holidays, or run continuously?

## Section 3 — Who approves; what does the agent do?

**Q6.** Who is the *approver*? Possible answers:
- The client manager at the customer's company
- The recruiter at our staffing agency
- An agency manager / account manager
- (Other)

**Q7.** When Group B fires, what should the agent do — same flow as A1/A2 (text contractor), or a different flow (email approver, post in Slack, escalate to HITL immediately)?

**Q8.** If we email/text the approver, rough wording? *(One sentence is fine.)*

## Section 4 — Severity and lifecycle

**Q9.** Severity? **MEDIUM** (like A1), **HIGH** (like A2), or other?

**Q10.** When does the alert auto-resolve?
- When status flips to `Approved` (sync detects)
- When approver replies confirming
- Only when human marks it resolved in dashboard

**Q11.** Can the same timesheet generate **both** an A1 (missing) alert AND a Group B (unapproved) alert if the contractor finally submits late? Precedence?

## Section 5 — Suppression and edge cases

**Q12.** Suppress Group B for placements that are **ending or already ended**? (Chase old unapproved timesheets, or skip?)

**Q13.** Use the same `exception_registry` mechanism A1/A2/C use, or Group B has its own suppression?

**Q14.** Any clients/placements where Group B should **never** fire?

## Section 6 — Practical

**Q15.** Is Group B a **launch blocker for v1**, or can pilot ship with **A1/A2/C only** and Group B follow in v1.1?

---

## Strawman answers (to react to)

If a blank page is harder than a redline, here is what we'd guess based on industry norms:

| Q | Guess |
|---|---|
| 1 | `Submitted` only (Draft means contractor never finished; Rejected is its own flow) |
| 2 | Approval status only |
| 3 | 48h after submission |
| 4 | One global rule for v1; per-client overrides in v1.2 |
| 5 | Pause on weekends; ignore holidays for v1 |
| 6 | Recruiter at our agency (they're the approval bottleneck most often) |
| 7 | Email recruiter + escalate to HITL after 24h with no action |
| 8 | "Hi {recruiter}, timesheet for {employee} is awaiting your approval since {date}. View: {bte_link}" |
| 9 | MEDIUM |
| 10 | When sync detects status flip to `Approved`, auto-close as `AGENT_AUTO_RESOLVED` |
| 11 | A1 first; if A1 closes via "1/will submit" path, Group B can fire later if approval stalls. Both can exist on same timesheet sequentially, never simultaneously. |
| 12 | Suppress for placements where `end_date < today` |
| 13 | Same `exception_registry` (just add `B` as alert_type) |
| 14 | None universally; per-tenant exception list only |
| 15 | NOT a launch blocker — ship A1/A2/C in v1, Group B in v1.1 |

Cross out anything you disagree with, fix it, send back.

---

## How to reply

- Reply inline in the questions, OR
- Edit/redline the strawman table, OR
- Schedule a 20-min call with Ravi and walk through

Outcome will land in `docs/plans/14-group-b-detector.md` as the spec, then implementation begins.
