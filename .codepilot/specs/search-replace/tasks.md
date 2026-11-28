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
- [ ] 2. Replace, as changes to review (`feature/search-replace`)
  - [ ] 2.1 Plan a replacement across the session's folders
    - Test first (unit): the cases in design.md for `plan`.
    - `codepilot/replace.py` (`plan`).
    - _Requirements: 2.1, 2.3_
  - [ ] 2.2 Changes that know who made them
    - Test first (unit): the migration on an old database; `propose` and superseding; the turn-context sentence; the
      frozen system prompt unchanged.
    - `store.py` (column, `add_proposal`, `Proposal`), `codepilot/replace.py` (`propose`), `agent.py` (the outcome
      note), `server.py` (`_proposal_json`, the replace route).
    - _Requirements: 2.2, 2.4, 3.1, 3.3_
  - [ ] 2.3 Replace in the Search view
    - Test first (Playwright): Preview replace, Review, nothing written; Apply all and Undo; a second preview; skipped
      files; no chat rows; the Changes heading.
    - `static/searchview.js`, `index.html`, `app.js` (the two places that draw waiting changes skip the user's),
      `app.css`; `docs/usage.md` (a "Search and replace" part under Files and folders).
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 3.2_
