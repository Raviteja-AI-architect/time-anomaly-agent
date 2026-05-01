---
name: review-diff
description: Run code-reviewer sub-agent against staged + unstaged diffs before commit.
---

# /review-diff

Invokes the `code-reviewer` sub-agent on the current diff. Returns a blocker list or APPROVED. Run this before every `git commit`.

## Usage

```
/review-diff               # reviews both staged and unstaged
/review-diff --staged-only # reviews only what's staged
```

## Steps

1. Capture the diff:
   - default: `git diff` (unstaged) + `git diff --cached` (staged), concatenated
   - `--staged-only`: just `git diff --cached`
2. If the diff is empty, print "No changes to review." and stop.
3. Invoke the `code-reviewer` sub-agent with the diff as context.
4. The sub-agent applies the 13 blockers from `.claude/agents/code-reviewer.md`.
5. Pass through the result verbatim:
   - ✅ "APPROVED — safe to commit."
   - ❌ Numbered blocker list with file:line references

## Acceptance

- The reviewer sub-agent has read the diff and applied all 13 rules
- Output is one of two shapes: APPROVED, or a numbered blocker list
- The user has clear next-steps if blocked

## Workflow

Typical use:
```
git add <files>
/review-diff
# fix any blockers
/review-diff
# APPROVED → git commit
```
