// Seek's own page script. It runs in a world of its own ("seek") beside the
// page's: it sees the same DOM, and the page sees none of it -- no variable,
// no message handler -- so a site can't tell it is there or call into it.
(() => {
  if (window.__seek) return;

  const post = (msg) => {
    try { window.webkit.messageHandlers.seek.postMessage(JSON.stringify(msg)); } catch (e) {}
  };
  const css = (id, text) => {
    let el = document.getElementById(id);
    if (!text) { if (el) el.remove(); return; }
    if (!el) {
      el = document.createElement("style");
      el.id = id;
      (document.head || document.documentElement).appendChild(el);
    }
    el.textContent = text;
  };

  // ---- Hide anything, for good ---------------------------------------------
  // Point at a thing, click, and it goes. The selector is remembered for the
  // site and applied as a user stylesheet before the page draws next time.

  const stableClass = (c) => c && !/\d{3,}|^[a-z0-9]{6,}$|--|__[a-z0-9]{4,}$|^css-|^sc-|^jsx-/i.test(c);
  const stableId = (id) => id && !/\d{3,}|^[a-z0-9]{8,}$|:/i.test(id);

  function selectorFor(el) {
    const parts = [];
    for (let node = el; node && node.nodeType === 1 && node !== document.documentElement; node = node.parentElement) {
      if (stableId(node.id) && document.querySelectorAll("#" + CSS.escape(node.id)).length === 1) {
        parts.unshift("#" + CSS.escape(node.id));
        break;
      }
      let part = node.tagName.toLowerCase();
      const classes = [...node.classList].filter(stableClass).slice(0, 3);
      if (classes.length) part += classes.map((c) => "." + CSS.escape(c)).join("");
      const parent = node.parentElement;
      if (parent) {
        const same = [...parent.children].filter((c) => c.matches(part));
        if (same.length > 1) part += `:nth-of-type(${[...parent.children].filter((c) => c.tagName === node.tagName).indexOf(node) + 1})`;
      }
      parts.unshift(part);
      const sel = parts.join(" > ");
      try { if (document.querySelectorAll(sel).length === 1 && parts.length >= 2) return sel; } catch (e) {}
      if (node === document.body) break;
    }
    return parts.join(" > ");
  }

  let picker = null;
  function startPicker() {
    if (picker) return stopPicker();
    const box = document.createElement("div");
    box.style.cssText = "position:fixed;pointer-events:none;z-index:2147483647;border:2px solid #e5484d;background:rgba(229,72,77,.15);border-radius:3px;transition:all 60ms;display:none";
    const tip = document.createElement("div");
    tip.style.cssText = "position:fixed;z-index:2147483647;left:50%;bottom:24px;transform:translateX(-50%);background:#1c1c1e;color:#fff;font:13px system-ui;padding:8px 14px;border-radius:8px;pointer-events:none;box-shadow:0 4px 20px rgba(0,0,0,.3)";
    tip.textContent = "Click what to hide  ·  ↑ bigger  ↓ smaller  ·  Esc when done";
    document.documentElement.append(box, tip);
    let target = null, trail = [];
    const show = () => {
      if (!target) { box.style.display = "none"; return; }
      const r = target.getBoundingClientRect();
      Object.assign(box.style, { display: "block", left: r.left + "px", top: r.top + "px", width: r.width + "px", height: r.height + "px" });
    };
    const move = (e) => {
      const el = document.elementFromPoint(e.clientX, e.clientY);
      if (el && el !== box && el !== tip && el !== target) { target = el; trail = []; show(); }
    };
    const click = (e) => {
      e.preventDefault(); e.stopPropagation(); e.stopImmediatePropagation();
      if (!target || target === document.body || target === document.documentElement) return;
      const sel = selectorFor(target);
      target.style.setProperty("display", "none", "important");
      post({ type: "hide", host: location.hostname, selector: sel });
      target = null; show();
    };
    const key = (e) => {
      if (e.key === "Escape") { e.preventDefault(); stopPicker(); }
      else if (e.key === "ArrowUp" && target && target.parentElement && target.parentElement !== document.documentElement) { e.preventDefault(); trail.push(target); target = target.parentElement; show(); }
      else if (e.key === "ArrowDown" && trail.length) { e.preventDefault(); target = trail.pop(); show(); }
    };
    const swallow = (e) => { e.preventDefault(); e.stopPropagation(); e.stopImmediatePropagation(); };
    addEventListener("mousemove", move, true);
    addEventListener("click", click, true);
    addEventListener("mousedown", swallow, true);
    addEventListener("mouseup", swallow, true);
    addEventListener("keydown", key, true);
    picker = () => {
      removeEventListener("mousemove", move, true);
      removeEventListener("click", click, true);
      removeEventListener("mousedown", swallow, true);
      removeEventListener("mouseup", swallow, true);
      removeEventListener("keydown", key, true);
      box.remove(); tip.remove();
    };
  }
  function stopPicker() { if (picker) { picker(); picker = null; post({ type: "picker-done" }); } }

  // The site card's list of hidden things: the picker's own hiding (a
  // style on the element) taken off, so that only the remembered rule
  // hides it, and an outline drawn round it while Seek lets it show.
  const findAll = (sel) => { try { return [...document.querySelectorAll(sel)]; } catch (e) { return []; } };
  function unhide(sel) {
    for (const el of findAll(sel)) {
      if (el.style.getPropertyValue("display") === "none") el.style.removeProperty("display");
    }
    return true;
  }
  let outlined = null;
  function outline(sel) {
    if (outlined) { outlined.remove(); outlined = null; }
    if (!sel) return false;
    const els = findAll(sel);
    if (!els.length) return false;
    unhide(sel);
    const layer = document.createElement("div");
    layer.setAttribute("data-seek-outline", "");
    layer.style.cssText = "position:fixed;inset:0;pointer-events:none;z-index:2147483647";
    document.documentElement.append(layer);
    outlined = layer;
    // Redrawn each frame: the element comes back once Seek lifts its rule,
    // a moment after this, and the page can move under the pointer.
    const draw = () => {
      if (outlined !== layer) return;
      layer.replaceChildren();
      for (const el of els) {
        const r = el.getBoundingClientRect();
        if (!r.width && !r.height) continue;
        const box = document.createElement("div");
        box.style.cssText = `position:fixed;left:${r.left - 2}px;top:${r.top - 2}px;width:${r.width}px;height:${r.height}px;border:2px solid #e5484d;background:rgba(229,72,77,.12);border-radius:3px`;
        layer.append(box);
      }
      requestAnimationFrame(draw);
    };
    draw();
    return true;
  }

  // ---- Reading mode ----------------------------------------------------------
  // The article is the part of the page carrying the most prose, punished for
  // every link in it: navigation, related-article rails and comment threads
  // are made of links, and prose is not.

  function findArticle() {
    const direct = document.querySelector("article [itemprop=articleBody], [itemprop=articleBody], article");
    const scores = new Map();
    for (const p of document.querySelectorAll("p, pre, blockquote, li")) {
      const len = (p.innerText || "").trim().length;
      if (len < 40) continue;
      const add = (el, amount) => el && scores.set(el, (scores.get(el) || 0) + amount);
      add(p.parentElement, len);
      add(p.parentElement && p.parentElement.parentElement, len / 2);
    }
    let best = null, bestScore = 0;
    for (const [el, s] of scores) {
      const text = (el.innerText || "").length || 1;
      const links = [...el.querySelectorAll("a")].reduce((n, a) => n + (a.innerText || "").length, 0);
      const score = s * (1 - Math.min(0.9, links / text));
      if (score > bestScore) { best = el; bestScore = score; }
    }
    if (direct && (direct.innerText || "").length > 600 && (!best || direct.contains(best))) return direct;
    return best;
  }

  function cleanCopy(el) {
    const copy = el.cloneNode(true);
    copy.querySelectorAll("script,style,noscript,iframe,form,button,input,select,textarea,nav,aside,footer,svg,[aria-hidden=true],[role=navigation],[class*=share],[class*=social],[class*=related],[class*=newsletter],[class*=promo],[id*=comments]").forEach((n) => n.remove());
    copy.querySelectorAll("*").forEach((n) => {
      for (const a of [...n.attributes]) {
        if (!["href", "src", "alt", "srcset", "colspan", "rowspan"].includes(a.name)) n.removeAttribute(a.name);
      }
      if (n.tagName === "IMG" && n.getAttribute("src") && !/^(https?:|data:)/.test(n.getAttribute("src"))) {
        try { n.setAttribute("src", new URL(n.getAttribute("src"), location.href).href); } catch (e) {}
      }
      if (n.tagName === "A" && n.getAttribute("href")) {
        try { n.setAttribute("href", new URL(n.getAttribute("href"), location.href).href); } catch (e) {}
      }
    });
    return copy;
  }

  function reader() {
    const article = findArticle();
    if (!article) return false;
    const h1 = document.querySelector("h1");
    const title = (h1 && h1.innerText.trim()) || document.title;
    const body = cleanCopy(article);
    body.querySelectorAll("h1").forEach((h) => { if (h.innerText.trim() === title) h.remove(); });
    const minutes = Math.max(1, Math.round((body.innerText || "").split(/\s+/).length / 230));
    const dark = matchMedia("(prefers-color-scheme: dark)").matches;
    const html = `<!doctype html><html><head><meta charset="utf-8"><title></title><style>
      :root{color-scheme:${dark ? "dark" : "light"}}
      body{margin:0;background:${dark ? "#1b1b1d" : "#fbfaf7"};color:${dark ? "#e4e2dd" : "#24231f"};font:20px/1.65 Charter,"Bitstream Charter","Noto Serif",Georgia,serif}
      main{max-width:680px;margin:0 auto;padding:56px 28px 120px}
      h1{font:700 38px/1.2 system-ui,sans-serif;margin:0 0 10px;letter-spacing:-.01em}
      .meta{font:14px system-ui,sans-serif;opacity:.6;margin-bottom:40px}
      h2,h3,h4{font-family:system-ui,sans-serif;line-height:1.3;margin-top:1.8em}
      img,video,figure{max-width:100%;height:auto;border-radius:6px} figure{margin:1.5em 0} figcaption{font-size:15px;opacity:.7}
      a{color:${dark ? "#8ab4f8" : "#1a5fb4"}} pre{overflow:auto;font-size:15px;background:${dark ? "#2a2a2d" : "#f0eee8"};padding:14px;border-radius:6px}
      blockquote{margin:1.5em 0;padding-left:20px;border-left:3px solid ${dark ? "#555" : "#ccc"};opacity:.85}
      table{border-collapse:collapse;font-size:16px} td,th{border:1px solid #8884;padding:4px 8px}
    </style></head><body><main><h1></h1><div class="meta"></div></main></body></html>`;
    const doc = new DOMParser().parseFromString(html, "text/html");
    doc.title = title;
    doc.querySelector("h1").textContent = title;
    doc.querySelector(".meta").textContent = `${location.hostname.replace(/^www\./, "")} · ${minutes} min read`;
    doc.querySelector("main").append(doc.importNode(body, true));
    document.documentElement.replaceWith(doc.importNode(doc.documentElement, true));
    scrollTo(0, 0);
    return true;
  }

  // ---- Floating video --------------------------------------------------------
  // WebKitGTK has no picture-in-picture. So the page itself is changed: all
  // but the video is made invisible and the video fills the viewport, then
  // Seek moves the whole web view into a small window of its own. The video
  // never stops, because it is the same page it always was.

  function bestVideo() {
    const vids = [...document.querySelectorAll("video")].filter((v) => v.readyState > 0);
    vids.sort((a, b) => (Number(!b.paused) - Number(!a.paused)) || (b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight));
    return vids[0] || null;
  }
  function float(on) {
    document.querySelectorAll("[data-seek-float]").forEach((v) => v.removeAttribute("data-seek-float"));
    if (!on) { css("seek-float-style", ""); return true; }
    const v = bestVideo();
    if (!v) return false;
    v.setAttribute("data-seek-float", "");
    css("seek-float-style", `
      html,body{overflow:hidden!important}
      html *{visibility:hidden!important}
      video[data-seek-float]{visibility:visible!important;position:fixed!important;inset:0!important;left:0!important;top:0!important;width:100vw!important;height:100vh!important;max-width:none!important;max-height:none!important;z-index:2147483647!important;background:#000!important;object-fit:contain!important;transform:none!important;margin:0!important}`);
    if (v.paused) v.play().catch(() => {});
    return true;
  }

  // ---- Something typed ---------------------------------------------------------
  // A tab with words typed into it and not sent isn't put to sleep: they would
  // be lost. Forgotten once the form is sent or the field is empty again.

  const typedIn = new Set();
  addEventListener("input", (e) => {
    const el = e.composedPath()[0];
    if (e.isTrusted && el && (el.isContentEditable || /^(INPUT|TEXTAREA)$/.test(el.tagName))) typedIn.add(el);
  }, true);
  addEventListener("submit", () => typedIn.clear(), true);
  const typed = () => [...typedIn].some((el) =>
    el.isConnected && !/^(checkbox|radio|range|color|search)$/.test(el.type || "")
    && String(el.isContentEditable ? el.textContent : el.value).trim() !== "");

  // ---- Pausing from the column's player ------------------------------------------

  let halted = [];
  const pause = () => {
    halted = [...document.querySelectorAll("audio,video")].filter((m) => !m.paused && !m.ended);
    halted.forEach((m) => m.pause());
    return halted.length;
  };
  const play = () => {
    halted.splice(0).forEach((m) => m.play().catch(() => {}));
  };

  window.__seek = {
    typed,
    pause,
    play,
    picker: startPicker,
    stopPicker,
    outline,
    unhide,
    reader,
    float,
    hasVideo: () => !!bestVideo(),
    scroll: () => [scrollX, scrollY],
    scrollTo: (x, y) => scrollTo(x, y),
  };
})();
