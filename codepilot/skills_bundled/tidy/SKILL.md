---
name: tidy
description: Propose merges, rewrites and removals of the memories kept, for the user to accept one by one.
disable-model-invocation: true
---
# Tidy the memories

The message lists every memory kept, with when each was last read and what is marked: unused for 90 days, may be out
of date (a path it names is gone), or left out of what a session is given. Propose what would make them truer and
shorter, each with one call, and the user accepts or discards each one by one. Nothing changes until they do, so
don't ask first.

- **Merge** two that say nearly the same thing: `remember` with `updates` naming the one to keep, holding both, then
  `forget` the other, saying it was merged.
- **Rewrite** one that is unclear, too long, wrongly kinded or in the wrong place: `remember` with `updates`.
- **Remove** one that no longer holds: `forget` with the reason. A memory unused for 90 days or marked out of date is a
  candidate, not a verdict: check the code first when it names a file, and keep a correction that still holds.
- Leave alone what is fine. Never fold the memories into one, and never save what the code, git history or a steering
  doc already records.

Then say in a few lines what you proposed and why, and what you left alone. "Nothing to tidy" is a fine answer.
