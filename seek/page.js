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
      if (/nth-of-type/.test(sel) && !/[#.-]/.test(sel.replace(/nth-of-type/g, ""))) continue; // by its place alone: all the way up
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
  // Whether a video worth watching plays, not a picture that moves (screen.py).
  const film = () => [...document.querySelectorAll("video")].some((v) => !v.paused && !v.ended && v.clientWidth >= 200 && v.clientHeight >= 110)
    || !!document.fullscreenElement;
  // Whether all that plays here is muted: WebKit counts that as a sound too.
  // A frame of another site can't be asked, so one of any size may be heard.
  const quiet = (doc = document) => {
    const on = [...doc.querySelectorAll("video,audio")].filter((m) => !m.paused && !m.ended);
    if (!on.every((m) => m.muted || !m.volume)) return false;
    let inside = false;
    for (const f of doc.querySelectorAll("iframe")) {
      if (f.clientWidth < 150 || f.clientHeight < 80) continue;
      if (!f.contentDocument || quiet(f.contentDocument) === false) return false;
      inside = inside || quiet(f.contentDocument);
    }
    return on.length || inside ? true : null;
  };
  let wasQuiet = null;
  const again = () => { const q = quiet(); if (q !== wasQuiet) { wasQuiet = q; post({ type: "sound" }); } };
  for (const e of ["volumechange", "playing", "pause", "ended"]) document.addEventListener(e, again, true);
  // Whether there is a video here to float, playing or paused: one that was
  // started, of some size, and not a silent picture going round behind a page.
  const floats = () => sounds().length > 0 || [...document.querySelectorAll("video")].some((v) => v.readyState > 0 && (!v.paused || v.currentTime > 0)
    && v.clientWidth >= 200 && v.clientHeight >= 110 && !(v.muted && v.loop && !v.controls));
  let could = false;
  const look = () => { const f = floats(); if (f !== could) { could = f; post({ type: "film" }); } };
  for (const e of ["playing", "pause", "ended", "emptied", "loadeddata", "volumechange"])
    document.addEventListener(e, () => { look(); setTimeout(look, 600); }, true);  // its size may come after it
  const shape = () => { const v = bestVideo(); return v && v.videoWidth ? v.videoHeight / v.videoWidth : 0; };
  document.addEventListener("seek-camera-off", () =>
    webkit.messageHandlers.seek.postMessage(JSON.stringify({ type: "camera-off", host: location.hostname })));

  // The video goes to the page's top layer, over everything and out of whatever box
  // the site keeps it in (YouTube: transform, contain). The rest of the page stays as
  // it is, so there is little to draw anew on the way out or back.
  function float(on) {
    const was = document.querySelector("video[data-seek-float]");
    if (was) {
      try { was.hidePopover(); } catch (e) {}
      was.removeAttribute("popover");
      was.removeAttribute("data-seek-float");
    }
    if (!on) { css("seek-float-style", ""); return true; }
    const v = bestVideo();
    if (!v) return false;
    led = v;
    css("seek-float-style", `
      html{overflow:hidden!important}
      video[data-seek-float]{display:block!important;visibility:visible!important;opacity:1!important;position:fixed!important;inset:0!important;width:100vw!important;height:100vh!important;max-width:none!important;max-height:none!important;min-width:0!important;min-height:0!important;margin:0!important;padding:0!important;border:0!important;background:#000!important;object-fit:contain!important;transform:none!important;clip-path:none!important;filter:none!important}`);
    v.setAttribute("data-seek-float", "");
    v.setAttribute("popover", "manual");
    try { v.showPopover(); } catch (e) {}
    if (v.paused) v.play().catch(() => {});
    return true;
  }

  // What the small window leads: the floating video, or what plays here.
  let led = null;
  const sounds = () => [...document.querySelectorAll("audio")].filter((a) => a.readyState > 0 && !a.muted && (!a.paused || a.currentTime > 0));
  const lead = () => led && led.isConnected ? led : led = sounds().find((a) => !a.paused) || bestVideo() || sounds()[0] || null;
  // The site's own next and previous, where it has them.
  const step = (to) => [...document.querySelectorAll(to > 0 ? ".ytp-next-button, ytmusic-player-bar .next-button" : ".ytp-prev-button, ytmusic-player-bar .previous-button")]
    .find((b) => getComputedStyle(b).display !== "none" && b.getAttribute("aria-disabled") !== "true");

  // Some of the page's words, and the language it says it is in.
  const tongue = () => {
    let text = "";
    for (const which of ["p", "h1,h2,h3,li,td,dd", "a,span,div"]) {
      for (const el of document.querySelectorAll(which)) {
        if (text.length > 2500) break;
        if (el.closest("pre,code,[translate=no],.notranslate")) continue;
        text += " " + (which === "a,span,div" ? [...el.childNodes].map((n) => n.nodeType === 3 ? n.data : "").join(" ") : el.textContent).trim().slice(0, 600);
      }
      if (text.length > 400) break;
    }
    return JSON.stringify({ text: text.slice(0, 2500), lang: document.documentElement.lang || document.querySelector("meta[http-equiv=content-language i]")?.content || "" });
  };

  // A video someone watches: with sound, large enough, and no loop or preview.
  const watching = () => [...document.querySelectorAll("video")].some((v) => !v.paused && !v.ended && !v.muted && v.volume > 0 && !v.loop
    && v.readyState > 2 && v.clientWidth >= 300 && v.clientHeight >= 160 && !(v.duration < 20) && !v.closest("a"));

  // The small window's buttons: does what it is told, and says how things stand.
  // What has no end (live) has no length.
  function floated(does = {}) {
    const v = lead();
    if (!v) return "";
    if (does.toggle) v.paused ? v.play().catch(() => {}) : v.pause();
    if (does.pause) v.pause();
    if (does.by) v.currentTime = Math.max(0, Math.min(v.duration || 0, v.currentTime + does.by));
    if (does.to != null) v.currentTime = does.to;
    if (does.step) { const b = step(does.step); if (b) b.click(); }
    return JSON.stringify({ at: v.currentTime, long: Number.isFinite(v.duration) ? v.duration : 0, paused: v.paused, next: !!step(1), previous: !!step(-1) });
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

  // Before a page sleeps soon after it was left: is it still at something? One
  // being written to (an answer coming in, a build's log) shows it in its
  // words; one with a frame you were in may hold words this script can't see.
  let inFrame = false;
  addEventListener("blur", () => {
    if (document.activeElement && document.activeElement.tagName === "IFRAME") inFrame = true;
  });
  const words = () => document.body ? document.body.textContent : "";
  const busy = async () => {
    if (inFrame) return true;
    const before = words();
    await new Promise((done) => setTimeout(done, 1500));
    return words() !== before;
  };

  // The page's sessionStorage, which WebKit doesn't keep with its history.
  const session = () => {
    try {
      const items = Object.keys(sessionStorage).map((k) => [k, sessionStorage.getItem(k)]);
      return items.length ? JSON.stringify([location.origin, items]) : null;
    } catch (e) { return null; }
  };

  // ---- Scrolled panels -----------------------------------------------------------
  // Where the page's own panels (a chat, a list beside an article) are scrolled
  // to: WebKit keeps the page's place with its history, but not theirs. Looked
  // for only as the page goes to sleep, so a page in use pays nothing.

  const MOST_PANELS = 30, SETTLE_MS = 8000;
  const pathTo = (el) => {
    const steps = [];
    for (; el && el !== document.documentElement; el = el.parentElement) {
      // An id with a number in it may be another one next time.
      if (el.id && !/\d/.test(el.id) && document.querySelectorAll("#" + CSS.escape(el.id)).length === 1) {
        steps.unshift("#" + CSS.escape(el.id));
        break;
      }
      const alike = el.parentElement ? [...el.parentElement.children].filter((c) => c.localName === el.localName) : [el];
      steps.unshift(`${CSS.escape(el.localName)}:nth-of-type(${alike.indexOf(el) + 1})`);
    }
    return steps.join(" > ");
  };
  const panels = () => {
    const found = [];
    for (const el of document.body ? document.body.querySelectorAll("*") : []) {
      if (!el.scrollTop && !el.scrollLeft || el.localName === "textarea") continue;
      const { overflowX, overflowY } = getComputedStyle(el);
      if (!/auto|scroll/.test(overflowX + overflowY)) continue;  // moved by the page itself, a carousel
      const end = el.scrollTop > 0 && el.scrollTop + el.clientHeight >= el.scrollHeight - 2;
      found.push([pathTo(el), el.scrollLeft, el.scrollTop, end]);
      if (found.length === MOST_PANELS) break;
    }
    return found.length ? [location.href, found] : null;
  };
  // What a panel holds may come late: tried again for a while, until it's there
  // or you do something yourself.
  const scrollPanels = (href, all) => {
    if (location.href !== href) return;
    let left = all, timer = 0;
    const until = Date.now() + SETTLE_MS, yours = ["wheel", "pointerdown", "keydown", "touchstart"];
    const stop = () => {
      clearInterval(timer);
      yours.forEach((t) => removeEventListener(t, stop, true));
    };
    const go = () => {
      left = left.filter(([path, x, y, end]) => {
        const el = document.querySelector(path);
        if (!el) return true;
        const most = el.scrollHeight - el.clientHeight;
        if (y > most + 2) return true;  // not all there yet
        el.scrollTo({ left: x, top: end ? most : y, behavior: "instant" });
        return false;
      });
      if (!left.length || Date.now() > until) stop();
    };
    yours.forEach((t) => addEventListener(t, stop, true));
    timer = setInterval(go, 250);
    go();
  };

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
    busy,
    session,
    pause,
    play,
    picker: startPicker,
    stopPicker,
    outline,
    unhide,
    float,
    tongue,
    watching, floated,
    film,
    floats,
    quiet: () => quiet() === true,
    shape,
    hasVideo: () => !!bestVideo(),
    scroll: () => [scrollX, scrollY],
    scrollTo: (x, y) => scrollTo(x, y),
    panels: () => { try { return panels(); } catch (e) { return null; } },
    scrollPanels,
  };
})();
