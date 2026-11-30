# Requirements: codepilot learns you and the project across sessions

## Introduction

Roadmap 6, item 1. The owner wants codepilot to feel like it is learning them across sessions, as ChatGPT and Claude
do: noting what they prefer, what they corrected, what a bug taught, and getting better each time ("true Kaizen").

Today codepilot has the pieces but doesn't learn:

- **Workspace notes.** One file per folder in `~/.codepilot/notes/`, given to every new session on that folder. The
  `remember` tool appends one line to it. Nothing is ever updated, merged, dated or removed, so the file can only grow
  and go stale, and all of it is sent with every request.
- **Saving is silent and rare.** The model saves only when it happens to think of it mid-task, and nothing in the chat
  says it did. The owner's notes folder is empty.
- **`recall`** searches earlier sessions' messages by keyword. It finds what was said, not what was learned.
- **Steering docs** hold rules the owner writes. Nothing moves a lesson there.
- **Nothing about the owner follows them** from one folder to another.

The rule for this spec: **codepilot keeps what you teach it, tells you each time, and you can always see, change,
undo or remove it.** A wrong memory repeats itself in every later session, so being visible matters more than being
clever.

Out of scope:

- Embeddings, vector search or any new dependency.
- Syncing memories between machines, or sharing them with other people.
- Learning from anything but codepilot's own sessions (not your editor, shell history or other tools' memory).
- A project's memories used in another project. Only global memories cross folders (1.3).
- Changing what `recall` does.
- A memory moving into the project without you choosing it (6.1).

## 1. A memory has a kind and a reason

**User story:** As the developer, I want each thing codepilot learns to say what kind of thing it is and why it holds,
so that codepilot can judge an unusual case and I can judge whether the memory is right.

1.1 A memory SHALL have: a short name, a kind, a one-line description, the memory itself, when it was saved and last
changed, and the session it came from. A correction or a lesson SHALL also say why it holds and how to apply it.
1.2 There SHALL be five kinds:
- **About you**: how you work and like to be worked with.
- **Correction**: something you told codepilot to do or stop doing.
- **Project fact**: how this project is built, run or tested, and where things are.
- **Lesson**: what a bug or a failure taught: the symptom, the cause, how to avoid it.
- **Pointer**: where to find something outside the code (a dashboard, a document, a ticket system).

1.3 Each memory SHALL be kept in one of two places, its **scope**:
- **Everywhere** (global memory): given to every session, in every folder.
- **This project** (the session's main folder): given only to sessions on that folder.

Memories about you SHALL always be everywhere, and project facts and pointers always in this project. A correction or
a lesson SHALL be everywhere when it is about how you work or about a tool or language in general ("write the failing
test first", "pytest's `tmp_path` is per test"), and in this project when it is about this code ("the e2e tests need
`make e2e-setup` once"). codepilot SHALL choose, the chat line SHALL show which it chose (4.1), and **Move to
everywhere** or **Move to this project** SHALL change it.
1.4 WHEN a project memory and a global one disagree THEN the project's SHALL win in that folder, and codepilot SHALL be
told both.
1.5 Memories SHALL be kept as one readable Markdown file each, under `~/.codepilot/memory/`, never in the project
folder unless you promote one (6.1).
1.6 The first time a folder is opened after the upgrade, its workspace notes SHALL become project facts, one per line,
and the notes file SHALL be kept, renamed so that it is not imported twice.
1.7 A memory SHALL never hold a secret. Text that matches codepilot's secret patterns (keys, tokens, passwords, email
addresses) SHALL be refused, and the refusal SHALL say what matched.
1.8 You SHALL be able to add a memory yourself, from the Memory view or by asking in the chat ("remember that…").

## 2. What codepilot is given

**User story:** As the developer, I want codepilot to start each session knowing what matters without filling its
memory with everything it ever learned.

2.1 At the start of a session codepilot SHALL be given memories about you and corrections in full, global and this
project's, and an index of the rest: one line each with its name, kind, scope, description and date.
2.2 It SHALL be able to read any memory in full, and SHALL be told to read one before acting on it.
2.3 What it is given at the start SHALL not change during the session. A memory saved, changed or forgotten during a
session SHALL be told to codepilot in the next turn.
2.4 WHEN what it is given would pass its budget THEN the memories used most recently SHALL be given first, codepilot
SHALL be told how many were left out, and the Memory view SHALL say so and offer **Tidy** (5.2).
2.5 WHEN codepilot reads a memory in a turn THEN the chat SHALL show which, as it shows the steering docs it loaded.

## 3. Learning at the moments that teach

**User story:** As the developer, I want codepilot to notice when there is something worth keeping, so that it learns
without my having to ask.

3.1 WHEN you correct how codepilot works, or state a preference that holds beyond the task at hand, THEN codepilot
SHALL save it at once, as a correction or as a memory about you.
3.2 After a moment that usually teaches something, codepilot SHALL be reminded once to consider saving a lesson or a
fact: a spec task marked done, a failing test that passes after a fix, Verify passing after it failed, a spec run
ending, and a command that failed and then worked. "Nothing worth keeping" SHALL be a fine answer.
3.3 `/reflect`, and **Reflect on this session** in the Memory view, SHALL ask codepilot to look back over the session
and keep at most five memories.
3.4 WHEN a session is compacted, or continued in a new session, THEN the summary SHALL also suggest up to three
memories, shown for you to keep or discard.
3.5 codepilot SHALL update a memory that says nearly the same thing instead of saving another, and SHALL say which it
updated.
3.6 codepilot SHALL not save: an instruction for the task at hand only, or what a steering doc already says; nor what
the code or git history already records, unless you stated it or it took more than one try to find (in use, every
session tripped on a command a Makefile records).

## 4. You see and control every memory

**User story:** As the developer, I want to see what codepilot learned the moment it learns it, so that a wrong lesson
never sticks.

4.1 Each memory saved, updated or forgotten SHALL show one line in the chat, for example "Remembered (correction):
Diagnose before building", with **Show**, **Edit** and **Forget** (or **Undo** for a change or a removal).
4.2 A setting SHALL choose how memories are kept:
- **On** (the default): kept at once and shown (4.1).
- **Ask first**: each one waits in the chat with **Keep** and **Discard**.
- **Off**: nothing is saved and nothing is given to codepilot.
4.3 The Memory view SHALL list global memories (**Everywhere**), then this project's, each by kind, with a search box. Each SHALL open to
show the whole memory, with Edit, Forget and Promote (6.1). **Add memory** SHALL be there too.
4.4 Asking in the chat ("forget that…", "that's wrong, it's…") SHALL change or remove the memory, shown as in 4.1.
4.5 Every change and removal SHALL keep the version before it, so that Undo restores it exactly.
4.6 A memory file edited outside codepilot SHALL be read as it is at the next session.

## 5. Memories stay true

**User story:** As the developer, I want memories to keep up with the project, so that what codepilot knows improves
instead of piling up.

5.1 A memory that names a file or a folder in backticks that no longer exists in the folder SHALL be marked "may be
out of date", in the index codepilot gets and in the Memory view.
5.2 **Tidy** SHALL ask codepilot to propose merges, rewrites and removals as a list you review one by one. Nothing SHALL
change until you accept it. Tidy SHALL be offered when the budget is passed (2.4) or 30 memories have been saved since
the last tidy.
5.3 WHEN a new memory contradicts one already kept THEN codepilot SHALL ask you which is right, not keep both.
5.4 Each memory SHALL record when it was last read. Tidy SHALL show the ones unused for 90 days. Nothing SHALL be
removed without you.

## 6. Promote to the project

**User story:** As the developer, I want a memory that has proved itself to become part of the project, so that it is
versioned with the code and every tool that reads the project gets it.

6.1 **Promote** on a project memory SHALL propose a steering doc in `.codepilot/steering/` (loaded when relevant, with
the memory's description) as a change to review. Once it is applied the memory SHALL be removed, with Undo.
6.2 **Promote** on a global memory SHALL do the same into your global steering folder, `~/.codepilot/steering/`.
