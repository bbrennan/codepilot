# Tasks

One branch and PR per numbered task. After keyboard-access task 1 (search hits by keyboard).

- [x] 1. Search switches (`feature/search-options`)
  - [x] 1.1 One matcher, and `grep` literal by default with match spans
    - Test first (unit): `replace.matcher`, `lines`, `search`; the endpoint's defaults, switches, spans and 400.
    - `codepilot/replace.py` (new: `matcher`, `lines`, `scan`, `search`, `ReplaceError`), `server.py` (`grep` wiring),
      `tools.py` (`iter_files` made public); `docs/architecture.md`.
    - _Requirements: 1.1, 1.2, 1.3_
    - _Tests: tests/test_replace.py (each switch; whole word beside `(`, `-` and `é`, where `\b` never matches; an
      alternation grouped before the edges; a bad expression's message and empty text refused; a match is at least one
      character: `^`, `$`, `a*`; `^`, `$` and `\s` about one line; `lines` keeps CRLF, LF, a lone CR, no final newline
      and a BOM exactly; the search's spans; literal by default; `.github/` searched; a match on a 2,000-column line,
      shown cut around it; `.gitignore` and binary files; a Latin-1 file searched; the glob rule; every folder, main
      first; a link out of the folders never read; the 300 stop; CRLF and BOM lines; the Turkish İ and ı, and the Kelvin
      sign, found ignoring case; a newer search stops an older one); tests/test_server.py (`grep` literal and
      case-insensitive by default, each switch, spans; a bad expression's 400 with its message; `matches_empty`;
      ripgrep never run, `.github/` found; the 300 stop); tests/test_fuzz_api.py (hostile input, unchanged)_
  - [x] 1.2 The Search view moves to `searchview.js` and gets its three switches
    - Test first (Playwright): each switch; the highlight; the bad-expression message; remembered after a reload;
      `aria-pressed`.
    - `static/searchview.js` (new), `index.html`, `app.js` (the block removed), `app.css`; `docs/usage.md`.
    - _Requirements: 1.1, 1.2, 1.3, 1.4_
    - _Tests: tests/e2e/test_search_replace_ui.py (literal ignoring case with all off; each switch changes the results
      and its `aria-pressed`; the highlight is exactly the matches, every one on a line, without the indent; a match
      far along a line, or on a line the server cut, is in view after "…"; a bad expression under the box in the
      error colour, `aria-invalid`, announced, nothing listed; `^` says why it finds nothing; remembered after a
      reload, as one `cp-search` record; the switches by keyboard with their names, and the audit; a late answer never
      replaces a newer one, nor shows after a session switch (both held back with `page.route`, and both fail without
      the check); the status says the list stops at 300; box and switches fit at 1024×700 with a 180 and a 200px
      sidebar); test_keyboard_access_ui.py (search hits by keyboard, the audit, unchanged); test_multi_folder_ui.py
      (an added folder's hit, now clicked by its path: "PORT" ignoring case also matches "import")_
- [x] 2. Replace, as changes to review (`feature/search-replace`)
  - [x] 2.1 Plan a replacement across the session's folders
    - Test first (unit): the cases in design.md for `plan`.
    - `codepilot/replace.py` (`plan`, `template`, `replaced`).
    - _Requirements: 2.1, 2.3_
    - _Tests: tests/test_replace.py (every match in each file, counted, nothing written; each switch; `$1` and two
      groups swapped; a group that took no part is empty; a missing group refused with its number and the count;
      `$0`, `$$`, `$x`, a last `$`, backslashes and `$10` as text, and `$1` literal without regex; `a*` and `^` replace
      only real matches; CRLF, LF, a lone CR, a BOM and no final newline kept byte for byte; `\s` and `$` line by line;
      binary, Latin-1 (with the byte) and over 1 MB named, a binary file without a match not; an unsaved file named; a
      link out of the folders named and never read; a link to a changed file named, not planned twice; an added
      folder; more than 200 files refused with how to narrow it; the rule: every changed file is one the search lists,
      and changed plus named is exactly what it lists, over six queries)_
  - [x] 2.2 Changes that know who made them
    - Test first (unit): the migration on an old database; `propose` and superseding; the turn-context sentence; the
      frozen system prompt unchanged; each place that asks whether changes are waiting.
    - `store.py` (column, `add_proposal`, `Proposal`, `mark_reported`, `discard_pending_since`), `codepilot/replace.py`
      (`propose`, `label`, `outcome_note`), `agent.py` (the outcome note), `tools.py` (`proposal_view`'s source;
      auto-apply marks only its own change and retires stale ones; `update_task`; a whole-file change applies only to
      the file as previewed), `verification.py` (`pending_of`), `server.py` (`_proposal_json`, `_review_batch`, the
      replace route, an out-of-date replacement on Apply).
    - _Requirements: 2.2, 2.4, 3.1, 3.3_
    - _Tests: tests/test_replace.py (an old database built in the test gets the column, its rows codepilot's, twice
      unchanged; one waiting change per file as the user's, nothing written; the label names the switches; no write with
      auto-apply on for the session or everywhere; a second preview supersedes all the first left, codepilot's stays;
      apply and undo to the exact bytes with CRLF and a BOM; an added folder's file, and Undo; only an applied one is
      told, silence for six other statuses; a file appended to, prepended to or edited inside since the preview can't
      apply); tests/test_agent.py (the sentence at the next message, never "Proposal #", the system prompt byte for byte;
      silence for rejected, outdated, superseded; with auto-apply, a replacement applied mid-turn is still told, and
      codepilot's own auto-applied change isn't told twice: failed before); tests/test_tools.py (an auto-applied change
      puts your waiting replacement of that file out of date at once, with its event; codepilot's new version never
      supersedes yours); tests/test_queue_rewind.py (Edit discards codepilot's waiting change, keeps yours, and offers
      your applied one for undo); tests/test_task_tests.py (your waiting replacement doesn't hold up a task);
      tests/test_verification.py (neither tested nor in the fingerprint); tests/test_server.py (the endpoint's answer,
      counts and superseded; switches, filter and unsaved; never written with auto-apply on, two ways; each refusal a
      400 with why, the 200-file stop making nothing; the header's 403, bad JSON, a non-object, no session 404, no folder
      409, a foreign host; an added folder's apply and Undo; out of date says preview it again, status outdated; not in
      the review batch); tests/test_fuzz_api.py (the route in the hostile-input sweep and the bad-JSON list)_
  - [x] 2.3 Replace in the Search view
    - Test first (Playwright): Preview replace, Review, nothing written; Apply all and Undo; a second preview; skipped
      files; no chat rows; the Changes heading; out of date, with Preview again; Apply all's order; spec runs and
      "Continuing after your review"; the layout at 1024×700.
    - `static/searchview.js`, `index.html`, `app.js` (`byCodepilot` and the places that ask; Apply all's order and
      what went out of date), `specrun.js`, `verify.js`, `app.css`; `docs/usage.md` ("Search and replace" under Files
      and folders), `docs/architecture.md`.
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 3.2_
    - _Tests: tests/e2e/test_search_replace_ui.py (Preview replace opens Review with one change per file, its label,
      the server's counts in the toast, nothing written, no row in the chat or Progress, "Waiting for review" in
      Changes; Apply all writes and Undo restores; a second preview supersedes; an unsaved file and a Latin-1 file named
      with why; the text and switches as they are when pressed; disabled without text or results; the status and toast
      say replace covers every file past 300; auto-apply ticked writes nothing; your replacement neither holds up nor
      starts "Continuing after your review"; Apply all applies codepilot's first and offers Preview again, which takes
      codepilot's change in (fails with the order removed); a file changed since says so, with Preview again; a waiting
      preview doesn't pause a spec run; an added folder's file and Undo; the chevron by keyboard, Enter previews, the
      audit with Replace open, remembered after a reload; box, switches, chevron, field and button fit at 1024×700 with
      a 180 and a 200px sidebar)_
