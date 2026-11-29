"use strict";
// Replies you can take away (spec chat-details): each reply gets Copy once it is complete, which copies its Markdown as
// codepilot stored it, so the text is the same live (the `text` chunks, joined) and after a reload (the `assistant`
// event). A stopped reply keeps its "_(stopped)_": it is stored with it, and it tells whoever reads the copy that the
// reply was cut off. One reply is one .msg.assistant: a turn with steps has several, each with its own Copy.
// Loaded after app.js and using its helpers.

// app.js calls this when a reply is complete: from endText() for a streamed reply (redrawn on every chunk until then,
// so nothing added earlier would survive), and from the `assistant` case for one drawn from history. The button is
// always there, so Tab reaches it even in a reply with nothing else to focus; CSS shows it on hover and on focus.
function replyDone(el, src) {
  if (!el || el._src != null) return;
  el._src = src;
  el.insertAdjacentHTML("beforeend", `<div class="reply-actions"><button type="button" class="reply-copy" title="Copy reply" aria-label="Copy reply">${icon("copy")}</button></div>`);
}

// Delegated on the document: a reply works the same wherever it is drawn. (Not the class `copy`: chatClick reads
// that as a code block's button, and the `code` beside it.)
document.addEventListener("click", (e) => {
  const b = e.target.closest?.(".reply-copy"); if (!b) return;
  const reply = b.closest(".msg.assistant");
  if (reply?._src != null) copyText(reply._src, "reply");
});
