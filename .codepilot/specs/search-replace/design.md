# Design

## One matcher and one file list: `codepilot/replace.py` (new)

_Corrected while building task 1: the first version had the Search view keep `search_code`, which uses ripgrep when it
is installed. ripgrep skips hidden folders (`.github/`), has its own regular-expression dialect and glob rule, and
drops lines over 300 columns, so the results and a replacement walking the files in Python could disagree._

- `Query(text, regex, case, word)` and `matcher(q) -> re.Pattern`: `re.escape(text)` unless `regex`; `re.IGNORECASE`
  unless `case`. Whole word is `(?<!\w)(?:…)(?!\w)`, not `\b…\b`: `\b` never matches beside a character that isn't a
  word character, so `(foo` or `-x-` as a whole word would find nothing. The rule is the same at every edge: no letter,
  digit or underscore right before or after the match. A bad expression raises `ReplaceError` with Python's message
  (1.2); empty text is refused too.
- **Line by line.** `lines(text)` cuts a file on `"\n"` only, keeping each line's ending (`"\r\n"`, `"\n"` or none on
  the last line) and a byte order mark aside, so `lines(t).text() == t` for every text. Each line is matched without
  its ending, so `^`, `$` and `\s` mean the same in the results as in what is replaced; a pattern can't span lines
  (multi-line patterns are out of scope).
- **A match is at least one character** (`spans()`): `^`, `$` alone, or `a*` where there's no `a`, are not results,
  and a replacement can't land on them. `matches_empty(pattern)` lets the view say why `^` finds nothing.
- `scan(ctx, glob)`: the files, for the search and for `plan` alike: every folder of the session, main first, through
  `tools.iter_files` (made public; `.gitignore` honoured in a checkout, hidden files included), the glob about the path
  in its own folder or the name (`search_code`'s Python rule). A link to a file outside the session's folders is
  listed with the reason and never read (only the file itself can be a link: neither git nor the walk goes into a
  linked folder).
- `search(ctx, q, glob, limit=300, cancelled)`: each line with a match, `{path, line, text, spans}`. The spans come from
  the matcher, never from matching the returned text again; a line over 300 columns is cut to 300 around its first
  match, the spans moved with it. Binary files (a NUL in the first 8,000 bytes, git's rule) are left out; a file that
  isn't UTF-8 is searched as best it can be (a replacement then skips it, see `plan`). `truncated` says the list
  stopped at `limit`. A newer search in the same session cancels a running one (each key typed starts one).
- **Speed, measured** (a generated folder of 20,000 files, 160 MB, warm cache, on the owner's Mac): a word in no file
  took 12.6 s with a plain line-by-line loop. Most of that was path handling per file (now only a link is resolved)
  and case-insensitive `re` search, which has no fast path for literal text. Literal text is now first looked for in
  the whole file's case folding (exact: text the user typed can't hold a line break, `re`'s case-insensitive match
  implies equal case foldings over all of Unicode except the Turkish İ and ı, which fall back to the line-by-line
  search). Now: 2.2 s for literal text in no file, 1.9 s as a whole word, 0.6 s for a common word (it stops at 300),
  4.9 s for an expression in no file. `search_code`'s own Python engine takes 6.8 s and `git grep` 0.2 s on the same
  folder. On codepilot's own folder every search is under 0.4 s. Reading files on threads was slower (the GIL).
  ripgrep isn't brought back.

_Corrected while building task 2._

- `plan(ctx, q, replacement, glob, unsaved) -> Plan`: the files `scan` lists (the search's own), each matched line by
  line as the search matches it (`replaced()`: every line ending, a byte order mark and the last line kept exactly; a
  match of no characters left alone). One `Change(path, before, after, count)` per file with matches; `Plan.matches`
  counts them. A file with a match that can't be changed is **skipped and named** (`{path, why}`), and only then (a
  binary file with no match isn't listed): a link out of the session's folders (never read, at preview time, not as a
  failure at Apply), over 1 MB, binary, not UTF-8 (with the byte), **open with unsaved edits** (the page sends their
  paths: the search and the change read the disk, not the editor), or a link to a file that is changed under its own
  name (one file, one change). More than 200 files raises `ReplaceError` with how to narrow it.
- **The rule, tested:** with the same text, switches and filter, every file a plan changes is a file `search` lists,
  and the changed files plus the named ones are exactly what it lists (cases where ripgrep and a Python walk
  disagreed: a hidden folder, a long line, a lookbehind, the glob, CRLF, a BOM, a Latin-1 file).
- **The replacement** (`template`): literal unless `regex`. With it, `$1`…`$9` are groups, one digit (`$10` is group 1
  then "0"); a group that took no part is empty; naming a group the expression doesn't have is a `ReplaceError` (a 400
  with the message, never a 500). Every other `$` (`$0`, `$$`, `$x`, a last `$`) and every backslash is itself: the
  replacement is expanded by hand, never handed to `re` as a template, so `\n` or `\g<0>` can't mean anything.
- `propose(ctx, plan, label) -> list[Proposal]`: first supersedes **every** change an earlier preview left waiting (2.4:
  a second preview is what you want now, whether or not it touches the same files; codepilot's stay), then adds one
  proposal per file with `old_text = before`, `new_text = after`, `reason = label` (`Replace "foo" with "bar"`, plus
  the switches that are on), `source = "user"`. Never applied there, whatever auto-apply says. A preview that changes
  nothing (no match, or every file skipped) leaves what's waiting as it is.
- **Exactly the file as previewed.** The first version relied on `apply_proposal`'s "found exactly once" check to fail
  if the file changed. It doesn't: after a line is added before or after it, the whole old file is still found once,
  and Apply would have quietly changed a file you hadn't previewed. `apply_proposal` and `can_apply` now require a
  user-made change's file to equal its `old_text` (`tools._whole_file`), and its diff is always the stored before and
  after.

`tools._iter_files` gets a public name (`iter_files`, in task 1, where `scan` first uses it); nothing else in `tools.py`
changes for the search. (`_is_binary` stays private: `scan` uses git's 8,000-byte rule, as `textfile.kind` does.)

## Store and agent (wiring)

- `store.py`: additive migration `proposals.source TEXT NOT NULL DEFAULT 'agent'`; `add_proposal(…, source="agent")`;
  `Proposal.source`; `proposal_view` (and so `_proposal_json` and every `proposal` event) includes it.
- `agent.py`, the turn context: for an outcome with `source == "user"`, `replace.outcome_note`: applied reads `The user
  replaced text in {path} themselves (change #{id}: {reason}).`; rejected, outdated, superseded, failed, discarded and
  undone ones are silent (3.1: codepilot reads a file before changing it, and a change made against an old version
  fails cleanly). This is the user message's `<turn_context>`, so the frozen system prompt is untouched (tested: byte
  for byte across a replacement).
- **Who made a change matters wherever the app asks "are changes waiting?"** Checked one by one; "waiting" means
  codepilot's (`p.source != "user"`) in each of these:
  - `store.discard_pending_since` (Edit or Retry discards waiting changes by time): yours stay waiting (3.3). Applied
    ones are still offered for undo: `checkpoints.since` lists applied changes whatever their source.
  - `server._review_batch`, and in the page `maybeResumeAfterReview` and the two places that set `state.reviewBatch`:
    your replacement neither holds up nor starts "Continuing after your review".
  - `specrun.js`: a waiting preview doesn't make a spec task "waiting for your review".
  - `tools.update_task`: a waiting preview doesn't stop codepilot marking a task done (it isn't codepilot's untested
    work).
  - `verification.pending_of` (and `verify.js`'s `pendingIds`, which must agree): a receipt tells codepilot how "your
    pending changes" did, so yours are neither tested nor in its fingerprint, and a preview doesn't make it stale.
  - Chat and Progress: `openSession`'s "still waiting" loop and the `proposal` event never draw yours as a row, so
    nothing is filed under a Progress step either (3.2). The review bar, the Review tab and the Changes view list them.
- **Auto-apply told the model everything.** `propose_edit`'s auto-apply called `take_unreported_outcomes` and threw the
  answer away, so a change you applied mid-turn (or any other outcome) was never told. Now it marks only its own change
  as heard (`store.mark_reported`). It also retires changes the write put out of date (`retire_stale_proposals`, as
  Apply, saves and uploads already did) and sends each as a `proposal` event, so a replacement of that file says it's
  out of date at once. A new version of codepilot's change never supersedes yours.

## Server (`server.py`, wiring)

- `grep`: reads `regex`, `case`, `word` (each `1` or absent; all absent means literal and case-insensitive), answers
  `replace.search` (each hit's `spans`, from the matcher, so the page highlights what matched: 1.3), `truncated`, and
  `matches_empty`; 400 with the message for a bad expression. `search_code`, the model's tool, is unchanged: it stays a
  regular-expression search and may use ripgrep.
- `POST /api/sessions/{sid}/replace` `{q, with, regex, case, word, glob, unsaved}` → `{proposals, superseded, skipped,
  files, matches}` (the counts the toast shows come from here). The request checks of the other endpoints that write:
  the `X-Codepilot` header (403), the trusted host, a JSON object body (400), each field's type (400), the session
  (404) and its folder (409); in the fuzz sweep and the bad-JSON list. `ReplaceError` is a 400. Runs in a worker
  thread. Allowed while a turn runs: it only adds pending changes.
- Apply of a user-made change whose file has changed: `outdated` (not `failed`) and "{path} changed since your
  preview, so this replacement can't be applied: preview it again."

## Front end: `static/searchview.js` (new, loaded after `app.js`)

The Search view's code moves here from `app.js` (`runGrep` and its listeners), unchanged, first. Then:

- **Late answers are dropped.** `runGrep` drew whichever answer arrived last, so a slow answer could replace a newer
  one, or show another session's files after a switch. Each search gets a number, and an answer is drawn only if it is
  the newest one's and for the session still shown; `openSession` calls `searchSessionChanged()`, which clears the list
  and searches the box's text in the new session.
- **By keyboard.** `a11y.js` decorates `.grep-file > .row` and `.grep-hit` by selector, so the move keeps them as
  they were (the classes don't change). The switches are real buttons with `aria-label` and `aria-pressed`. A bad
  expression sets `aria-invalid` on the box (described by `#grepStatus`) and is announced once, politely, through
  `a11y.announce`, not again at each key while it stays wrong.
- **What's shown.** A line is shown without its indent; one whose first match is far along (or that the server cut)
  starts a little before it after "…", so a 180px sidebar doesn't hide what matched. The status line says when the list
  stops at 300.

- `index.html`: inside the search box, three toggles (`Aa`, `ab` underlined, `.*`) with names and `aria-pressed`; a
  chevron left of the box (`aria-expanded`) opens a Replace field and a **Preview replace** button on its own line
  (open or not is remembered in `localStorage["cp-search"]` with the three switches). Measured at 1024×700 with a 180
  and a 200px sidebar: every part inside the view, the switches inside the box, 60px or more left for the text.
- Results use the returned spans for `<mark>`; a bad expression shows its message in `#grepStatus` in `--err`.
  The three switches sit inside the right end of the box (`.grep-opt`, not `.chip-btn`, whose 24px squares wouldn't
  leave room to read what's typed at 180px).
- **Preview replace** sends the text, the switches and the filter as they are when pressed (not as last searched),
  and the paths of tabs with unsaved edits. It then puts the returned and superseded proposals in `state.proposals`,
  calls `renderProposalList()` and `renderReviewBar()`, opens `openReview(firstId)`, and toasts the server's counts
  (`12 changes in 5 files to review`, adding ": more than the list shows" when the list had stopped at 300; the status
  line says "Preview replace covers every match" then). Skipped files are listed under the button, each with its
  reason. The button is disabled with no search text, or when the list shows no results for the text as it is. Enter
  in the Replace field presses it.
- **Out of date, said on screen.** The last preview (what it asked, and its changes' ids) is kept per session in
  `localStorage["cp-replace:<sid>"]`. Whenever the review bar redraws, `replaceChangesChanged()` says under the button
  which of them changed since the preview, with **Preview again** (which asks the same again). A failed Apply of
  yours toasts with a **Preview again** button.
- **Apply all, when codepilot and you both have changes waiting for one file:** codepilot's first, then yours
  (`applyOrder`). Yours, being the whole file, then goes out of date; `bulkProposals` skips any change that went out of
  date while it ran (it used to send it, and show an error), and `afterApplyAll` toasts "Your replacement went out of
  date in {files}: codepilot's change to it was applied first", with **Preview again**, which takes codepilot's change
  in. The other order would put codepilot's change out of date where it overlaps yours, and making it again takes a
  turn; previewing again is free.
- `app.js` (wiring): `byCodepilot(p)`, used in the checks listed above; the Changes view heading reads "Waiting for
  review" rather than "Proposed by codepilot" when any change is yours. In the Review list your change shows its label
  as its reason.

## Decisions

- **Whole-file proposals.** A proposal is "this exact text becomes that text, found once". Per-match proposals would be
  hundreds of rows and would break on repeated lines; the whole file is one diff per file, which is how you review a
  rename anyway. The cost is storing each file twice, bounded by 200 files of 1 MB. (Kept. Corrected in how it's
  checked: the file must be exactly as previewed, see above.)
- **Literal by default.** The old behaviour guessed. The switch says what is happening.
- **Told as the user's change.** "Proposal #7 was applied by the user" would have the model believe it proposed #7.
- **No direct "Replace all".** It would be the one way to change files without a diff.

## Decided while building (not in the first version)

- One matcher and one file list for the view and for replace; ripgrep isn't used for either (measured above).
- A match is at least one character, in the results and in a replacement.
- `$` and backslash rules in the replacement, as above; a missing group is a 400.
- Whole word is "no letter, digit or underscore either side", the same at every edge.
- A second preview supersedes everything an earlier one left waiting, not just its files.
- Apply all: codepilot's changes first, then yours.
- An undone replacement is silent in the turn context, like a rejected one.
- Unsaved files and links out of the folders are skipped and named at preview time.

## Tests

The tests each task names are in `tasks.md`, under each sub-task's `_Tests:` line.
