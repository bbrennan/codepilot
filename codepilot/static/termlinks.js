"use strict";
// termlinks.js — clickable URLs in the terminal panel.
//
// Cmd-click (Mac) or Ctrl-click on an http/https URL opens it in a new tab. Plain clicks show the
// hover decoration xterm draws automatically but do nothing: activate guards on the modifier key
// because xterm's _handleMouseUp fires activate on any click, not just Cmd/Ctrl (verified in vendor).
//
// registerUrlLinks(xterm) is called once per terminal instance from app.js; termLinkProvider holds
// the most recently registered provider so browser tests can call provideLinks directly.

let termLinkProvider = null;  // most recently registered provider, for test access

function registerUrlLinks(xterm) {
  const provider = {
    provideLinks(y, cb) {
      const line = xterm.buffer.active.getLine(y);
      if (!line) { cb([]); return; }
      const text = line.translateToString(true);
      const links = [], re = /https?:\/\/[^\s\])"'>]+/g;
      let m;
      while ((m = re.exec(text)) !== null) {
        const col = m.index, url = m[0];
        links.push({
          range: { start: { x: col + 1, y: y + 1 }, end: { x: col + url.length, y: y + 1 } },
          text: url,
          // noopener: a page opened from the terminal gets no handle on this tab, so it can't redirect it.
          activate(ev, text) { if (ev.metaKey || ev.ctrlKey) window.open(text, "_blank", "noopener,noreferrer"); },
        });
      }
      cb(links);
    },
  };
  xterm.registerLinkProvider(provider);
  termLinkProvider = provider;
}
