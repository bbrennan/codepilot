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

- `plan(ctx, text, replacement, *, regex, case, word, glob) -> Plan`: walks the files the search walks
  (`tools._iter_files`, every folder of the session, the same glob rule), skips with a reason what `tools._is_binary`
  flags, what `textfile.read` refuses (`NotUTF8`) and files over 1 MB, and for each file with matches returns
  `(path, before, after, count)`. `replacement` is literal unless `regex`, where `$n` becomes `\g<n>` and every other
  backslash is escaped. More than 200 files with matches raises `ReplaceError` (2.3).
- `propose(ctx, plan, label) -> list[Proposal]`: for each file, supersedes that file's pending user-made changes (2.4)
  and adds a proposal with `old_text = before`, `new_text = after` (the whole file: unique by construction, so
  `apply_proposal`'s "found exactly once" check holds, and it fails cleanly if the file changed since), `reason =
  label` (`Replace "foo" with "bar"`), `source = "user"`.

`tools._iter_files` gets a public name (`iter_files`, in task 1, where `scan` first uses it); nothing else in `tools.py`
changes for the search. (`_is_binary` stays private: `scan` uses git's 8,000-byte rule, as `textfile.kind` does.)

## Store and agent (wiring)

- `store.py`: additive migration `proposals.source TEXT NOT NULL DEFAULT 'agent'`; `add_proposal(…, source="agent")`;
  `Proposal.source`; `_proposal_json` includes it.
- `agent.py`, the turn context (line 447): for an outcome with `source == "user"`, applied reads `The user replaced
  text in {path} themselves (change #{id}: {reason}).`; any other status of a user-made change is not reported (3.1).
  This is the user message's `<turn_context>`, so the frozen system prompt is untouched.
- Checkpoints need nothing: `checkpoints.since` lists changes applied after a message whatever their source (3.3).

## Server (`server.py`, wiring)

- `grep`: reads `regex`, `case`, `word` (each `1` or absent; all absent means literal and case-insensitive), answers
  `replace.search` (each hit's `spans`, from the matcher, so the page highlights what matched: 1.3), `truncated`, and
  `matches_empty`; 400 with the message for a bad expression. `search_code`, the model's tool, is unchanged: it stays a
  regular-expression search and may use ripgrep.
- `POST /api/sessions/{sid}/replace` `{q, with, regex, case, word, glob}` → `{proposals: […], skipped: [{path, why}]}`;
  `ReplaceError` is a 400. Runs in a worker thread. Allowed while a turn runs: it only adds pending changes.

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

- `index.html`: inside the search box's row, three `.chip-btn` toggles (`Aa`, `ab` underlined, `.*`) with `title`s and
  `aria-pressed`; a second field "Replace with" and a **Preview replace** button, shown when a chevron beside the
  search box is opened (state remembered in `localStorage["cp-search"]` with the three switches).
- Results use the returned spans for `<mark>`; a bad expression shows its message in `#grepStatus` in `--err`.
  The three switches sit inside the right end of the box (`.grep-opt`, not `.chip-btn`, whose 24px squares wouldn't
  leave room to read what's typed at 180px).
- **Preview replace** posts, then for each returned proposal `state.proposals.set(id, p)`, calls `renderProposalList()`
  and `renderReviewBar()`, opens `openReview(firstId)`, and toasts `12 changes in 5 files to review`; skipped files are
  listed under the button with their reasons. The button is disabled with no search text or no results.
- `app.js`: `openSession`'s "anything still waiting that wasn't drawn goes last" loop (line 277) and the `proposal`
  event skip `source === "user"` changes, so they never become chat rows (3.2). In the Review list a user-made change
  shows the label instead of codepilot's reason, and the Changes view heading reads "Waiting for review" rather than
  "Proposed by codepilot" when any are the user's.

## Decisions

- **Whole-file proposals.** A proposal is "this exact text becomes that text, found once". Per-match proposals would be
  hundreds of rows and would break on repeated lines; the whole file is one diff per file, which is how you review a
  rename anyway. The cost is storing each file twice, bounded by 200 files of 1 MB.
- **Literal by default.** The old behaviour guessed. The switch says what is happening.
- **Told as the user's change.** "Proposal #7 was applied by the user" would have the model believe it proposed #7.
- **No direct "Replace all".** It would be the one way to change files without a diff.

## Tests

- `tests/test_replace.py` (new): `pattern` for each switch and a bad expression; `plan` across two folders; `$1`; a
  literal `$` and backslash in the replacement; binary, Latin-1 and oversized files skipped with reasons; the 200-file
  stop; `propose` superseding an earlier preview; applying and undoing a planned change restores the bytes, CRLF kept.
- `tests/test_server.py`: `grep` literal by default (`a.b` doesn't match `axb`), each switch, spans, the 400; the
  replace endpoint's answer.
- `tests/test_agent.py`: the turn context's sentence for an applied user-made change, and silence for a rejected one;
  the system prompt is byte-identical before and after.
- `tests/e2e/test_search_replace_ui.py` (new): the switches change the results and survive a reload; the highlight is
  the match; a bad expression's message; Preview replace opens Review with one change per file and writes nothing;
  Apply all writes; Undo restores; a second preview supersedes; no row is added to the chat; a skipped file is named.
