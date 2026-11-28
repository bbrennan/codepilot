# Tasks

One branch and PR per numbered task. After keyboard-access task 1 (search hits by keyboard).

- [ ] 1. Search switches (`feature/search-options`)
  - [ ] 1.1 One pattern builder, and `grep` literal by default with match spans
    - Test first (unit): `replace.matcher`, `lines`, `search`; the endpoint's defaults, switches, spans and 400.
    - `codepilot/replace.py` (new: `matcher`, `lines`, `scan`, `search`, `ReplaceError`), `server.py` (`grep` wiring),
      `tools.py` (`iter_files` made public); `docs/architecture.md`.
    - _Requirements: 1.1, 1.2, 1.3_
  - [ ] 1.2 The Search view moves to `searchview.js` and gets its three switches
    - Test first (Playwright): each switch; the highlight; the bad-expression message; remembered after a reload;
      `aria-pressed`.
    - `static/searchview.js` (new), `index.html`, `app.js` (the block removed), `app.css`; `docs/usage.md`.
    - _Requirements: 1.1, 1.2, 1.3, 1.4_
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
