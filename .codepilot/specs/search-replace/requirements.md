# Requirements: search options and replace

## Introduction

Roadmap 4, item 8. From the UI review of 2026-11-26, the Search view has one box and a file filter:

- What you type is tried as a regular expression without saying so (`grep`, server.py:622): `a.b` matches `axb`, and
  `foo(` is silently searched as plain text because it doesn't compile. The search is case-sensitive, while the
  highlight in the results ignores case (`new RegExp(q, "gi")`, app.js:999), so the two can disagree.
- There is no match-case or whole-word choice, and no replace. Renaming something across files means asking codepilot
  or leaving for another editor.

Replace follows the app's own rule, that every change is a diff you approved: it makes changes for review, and writes
nothing until you apply them.

Out of scope: replace inside one open file (that is the editor's ⌘F, spec `code-editor`); an exclude filter; search
history; multi-line patterns.

## 1. Search that does what it says

**User story:** As the developer, I want to choose how my text is matched, so that results are what I meant.

1.1 The Search view SHALL have three switches beside the box: match case, whole word, and regular expression. With all
off, the text SHALL be matched literally, ignoring case.
1.2 IF regular expression is on and the text isn't a valid one THEN the view SHALL say so under the box, with the
error, and SHALL NOT search.
1.3 The highlighted part of each result SHALL be exactly what matched.
1.4 The switches SHALL be remembered, and SHALL say their state to assistive technology.

## 2. Replace, reviewed

**User story:** As the developer, I want to replace across files and see every change before it lands, so that a
rename is safe.

2.1 WHEN the user types a replacement and presses **Preview replace** THEN the system SHALL create one pending change
per file with matches, and open the Review tab on them; with regular expression on, `$1`…`$9` SHALL refer to groups.
2.2 Nothing SHALL be written until a change is applied; each SHALL be applied, rejected, verified and undone like any
other change, alone or with Apply all.
2.3 Files that are binary, aren't UTF-8 or are over 1 MB SHALL be skipped and named with the reason; over 200 files,
the system SHALL stop and say how to narrow the search, creating nothing.
2.4 A second preview SHALL replace the first one's changes that are still waiting.

## 3. codepilot knows what you did

3.1 WHEN a replacement the user made is applied THEN codepilot SHALL be told at the next message, as the user's own
change ("the user replaced … in …"), and SHALL NOT be told about ones the user rejected.
3.2 Changes made by replace SHALL NOT appear as codepilot's steps in the conversation; they SHALL appear in the review
bar, the Review tab and the Changes view.
3.3 Edit or Retry on an earlier message SHALL offer to undo applied replacements made since, with the other changes.
