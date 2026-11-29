# Requirements: small things between the editor and the chat

## Introduction

Roadmap 4, item 9. Three small gaps from the UI review of 2026-11-26:

- **Referencing code.** The welcome page says "select lines in a file", but dragging over code does nothing. Lines are
  referenced by clicking line numbers (Shift-click for a range), and nothing on screen says so.
- **Replies.** A reply can't be copied as a whole, and a code block doesn't say what language it is.
- **Memory & context.** One long page holds working memory, the summary, notes, the allow list, token usage,
  analysers, modes, skills and steering. The first screen is full before the things you act on, and a long path runs
  under the sidebar's edge.

Out of scope: editing or rating replies; exporting a conversation (`/export` exists); moving Memory's content to
other views.

## 1. Selecting code is referencing it

**User story:** As the developer, I want the lines I select to be the lines I'm asking about, so that pointing
codepilot at code is one gesture.

1.1 WHEN text is selected with the mouse in a file's read view THEN the lines it touches SHALL become the tab's
selected lines, exactly as clicking their numbers does, and the toolbar SHALL show them ("L 5–10", "Add lines").
1.2 WHEN ⌘L is pressed with lines selected in the file being shown THEN the reference SHALL be put in the message box
and the box focused; with none selected ⌘L SHALL focus the box, as today.
1.3 Line numbers SHALL have a tooltip saying that a click references the line and Shift-click a range.

## 2. Replies you can take away

2.1 Each reply SHALL offer Copy, on hover and on keyboard focus, which copies the reply's Markdown as codepilot wrote
it.
2.2 A code block SHALL show its language beside its Copy button when the reply named one.
2.3 Both Copy buttons SHALL be named for assistive technology ("Copy reply", "Copy code").

## 3. A Memory view you can scan

3.1 Each section of Memory & context SHALL fold, and the view SHALL remember which are open.
3.2 On first use, working memory, the summary, notes, the allow list and token usage SHALL be open, and analysers,
modes, skills and steering SHALL be folded, each showing a count.
3.3 Paths in the view SHALL be shown with `~` for the home folder and SHALL wrap inside the sidebar.
