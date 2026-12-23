// Reading mode: the article, and nothing that was arranged around it. From
// Search (Reader.swift; MIT, Copyright (c) 2026 Office Commun).
//
// The article is the box with the most prose, less the share of its text that
// is link: menus, rails of related pages and comment threads are made of links,
// and prose is not. What the page shows is read off it while its own styles
// still apply; then the page's place is taken by a plain one.
//
// Run in Seek's own script world when it is asked for. The value of this file
// is whether there was an article.
(() => {
  if (document.getElementById("seek-reader")) return true;

  const SHEET = `
    :root{color-scheme:light;--ground:#fff;--ink:#171717;--quiet:#8a8a8a;--aside:#555;--rule:#e8e8e8;--code:#f5f5f5;--picture:none}
    @media (prefers-color-scheme:dark){:root{color-scheme:dark;--ground:#1c1c1c;--ink:#e0e0e0;--quiet:#8a8a8a;--aside:#a8a8a8;--rule:#333;--code:#2a2a2a;--picture:brightness(.92)}}
    html,body{background:var(--ground)!important;margin:0!important;padding:0!important}
    #seek-reader{max-width:38em;margin:0 auto;padding:72px 24px 160px;font:400 18px/1.72 ui-serif,Charter,"Bitstream Charter","Noto Serif",Georgia,serif;color:var(--ink);overflow-wrap:break-word}
    h1{font:600 30px/1.24 system-ui,sans-serif;margin:0 0 8px;letter-spacing:-.01em}
    .seek-from{font:400 13px/1.4 system-ui,sans-serif;color:var(--quiet);margin:0 0 40px}
    p{margin:0 0 1.35em}
    img,video,iframe{max-width:100%;height:auto;border-radius:6px;margin:1.6em 0;display:block}
    img{filter:var(--picture)}
    iframe{width:100%;aspect-ratio:16/9;border:0}
    iframe.seek-chart{aspect-ratio:auto}
    svg{max-width:100%}
    figure{margin:1.8em 0}
    figcaption{font:400 13px/1.5 system-ui,sans-serif;color:var(--quiet);margin-top:.6em}
    figcaption>*+*{margin-left:.35em}
    .seek-above{font:400 14px/1.55 system-ui,sans-serif;color:var(--aside);margin:0 0 1.6em}
    .seek-above ul{padding-left:1.2em}
    .seek-above h2{margin:.4em 0}
    a{color:var(--ink);text-underline-offset:3px}
    h2,h3{font:600 20px/1.3 system-ui,sans-serif;margin:2em 0 .6em}
    h4,h5,h6{font:600 16px/1.4 system-ui,sans-serif;margin:1.8em 0 .5em}
    pre,code,kbd{font-family:ui-monospace,monospace;font-size:14px}
    pre{background:var(--code);padding:14px;border-radius:8px;overflow:auto}
    :not(pre)>code{background:var(--code);padding:.1em .35em;border-radius:4px}
    blockquote{margin:1.6em 0;padding-left:1.2em;border-left:2px solid var(--rule);color:var(--aside)}
    ul,ol{margin:0 0 1.35em;padding-left:1.4em}
    li{margin:.3em 0}
    li>ul,li>ol{margin-bottom:0}
    hr{border:0;border-top:1px solid var(--rule);margin:2.4em 0}
    .seek-wide{overflow-x:auto;margin:1.6em 0}
    table{border-collapse:collapse;font:400 15px/1.5 system-ui,sans-serif}
    th,td{border-bottom:1px solid var(--rule);padding:8px 12px 8px 0;text-align:left;vertical-align:top}
    th{font-weight:600}
    details{margin:0 0 1.35em}
    summary{cursor:pointer}`;

  const all = (root, what) => [...root.querySelectorAll(what)];
  const said = (el) => el.textContent.replace(/\s+/g, " ").trim();

  // ---- Which part it is ----------------------------------------------------

  // Every box's paragraphs and links, added up in one pass from the inside
  // out: asked box by box, a deep page is read once for each of its levels.
  const words = new Map(), paragraphs = new Map(), linked = new Map();
  const add = (map, from, n) => {
    for (let el = from.parentElement; el; el = el.parentElement) map.set(el, (map.get(el) || 0) + n);
  };
  for (const p of all(document, "p")) {
    add(paragraphs, p, 1);
    add(words, p, (p.innerText || "").length);
  }
  for (const a of all(document, "a")) add(linked, a, a.textContent.length);

  function prose(el) {
    const letters = words.get(el) || 0;
    if ((paragraphs.get(el) || 0) < 2 || letters < 400) return 0;
    // The share that is link, not how many links there are: an article that
    // cites its sources has many, and is a tenth link at most.
    // More than half, and it's a front page or a list of pages.
    const share = (linked.get(el) || 0) / el.textContent.length;
    return share > 0.5 ? 0 : letters * (1 - share);
  }

  function best() {
    let top = null, mark = 0;
    for (const el of all(document, 'article,main,[role="main"],.post,.entry,.article,.content,#content,div,section')) {
      const score = prose(el);
      if (!score) continue;
      // Of a box and one inside it, the smaller, unless the larger is clearly
      // better: around an article and its comments the box scores a little
      // more than the article.
      const wins = !top || (top.contains(el) ? score * 1.25 > mark : el.contains(top) ? score > mark * 1.25 : score > mark);
      if (wins) { top = el; mark = score; }
    }
    if (top) return top;
    // Text not in paragraphs, in what the site itself calls the article; or
    // a page with nothing around its text.
    const named = document.querySelector('[itemprop="articleBody"],article');
    if (named && (named.innerText || "").length > 600 && (linked.get(named) || 0) < named.textContent.length / 2) return named;
    if (document.body && prose(document.body)) return document.body;
    // An older page, its paragraphs only line breaks: the box with the most
    // text straight in it.
    let most = 1000, box = null;
    for (const el of new Set(all(document, "br").map((br) => br.parentElement))) {
      const own = [...el.childNodes].reduce((n, c) => n + (c.nodeType === 3 ? c.data.trim().length : 0), 0);
      if (own > most) { most = own; box = el; }
    }
    return box;
  }

  const article = best();
  if (!article) return false;
  const heading = document.querySelector("h1");
  const title = (heading && heading.innerText.trim()) || document.title;

  // ---- What goes with it ---------------------------------------------------

  const AROUND = 'nav,aside,footer,[role="banner"]';
  const before = (a, b) => !!(b.compareDocumentPosition(a) & Node.DOCUMENT_POSITION_PRECEDING) && !a.contains(b);

  // The picture it opens with may stand beside it: the first large one before
  // the text, no more than four boxes out.
  let lead = null;
  for (let up = article.parentElement, n = 0; article !== document.body && up && up !== document.body && n < 4 && !lead; up = up.parentElement, n++) {
    lead = all(up, "figure,picture").find((f) => {
      const face = f.querySelector("img");
      return face && before(f, article) && !f.closest(AROUND) && face.getBoundingClientRect().width >= 400;
    }) || null;
  }

  // So may the byline, a summary, a subheading and the first paragraphs,
  // between title and text.
  const above = [];
  if (heading) {
    for (const part of all(document, '[class*="byline" i],[class*="takeaways" i],[class*="lede" i],h2,p')) {
      if (part.tagName === "P" && (said(part).length < 80 || (linked.get(part) || 0) > part.textContent.length / 2)) continue;
      if (part.contains(article) || article.contains(part) || part.contains(heading) || above.some((o) => o.contains(part))) continue;
      if (lead && (lead.contains(part) || part.contains(lead))) continue;
      if (!before(heading, part) || !before(part, article)) continue;
      if (part.closest(AROUND) || !part.getClientRects().length) continue;
      above.push(part);
    }
  }
  const parts = [...above, ...(lead ? [lead] : []), article];

  // ---- Read off the page while it stands -----------------------------------

  // A chart's own script made its frame as tall as it is; a drawing, an icon
  // as often as not, fills the column if its size isn't written on it.
  for (const f of all(article, "iframe")) f.setAttribute("data-seek-tall", Math.round(f.getBoundingClientRect().height));
  for (const d of parts.flatMap((p) => all(p, "svg"))) {
    if (d.parentElement.closest("svg")) continue;
    const box = d.getBoundingClientRect();
    d.setAttribute("width", Math.round(box.width));
    d.setAttribute("height", Math.round(box.height));
  }

  // currentSrc is the picture the page chose and loaded. One not loaded yet
  // keeps its address in an attribute of the site's own.
  const LATE = ["data-src", "data-original", "data-lazy-src", "data-lazy", "data-full-src", "data-hi-res-src", "data-image", "data-echo"];
  for (const img of parts.flatMap((p) => all(p, "img"))) {
    img.setAttribute("loading", "eager");
    let real = img.currentSrc || img.getAttribute("src") || "";
    if (!real || real.startsWith("data:image") || (img.complete && img.naturalWidth <= 2)) {
      real = LATE.map((k) => img.getAttribute(k)).find(Boolean) || real;
    }
    if (real) img.setAttribute("src", real);
    const set = img.getAttribute("data-srcset");
    if (set && !img.getAttribute("srcset")) img.setAttribute("srcset", set);
  }

  // What the page's styles hide would come into view without them: a label
  // for screen readers, a folded menu, the phone's copy of a table. Not a box
  // with paragraphs in it: an article's folded rest is still the article.
  const INHERENT = /^(SOURCE|TRACK|PARAM|AREA|TEMPLATE|BR|WBR|SCRIPT|STYLE|NOSCRIPT)$/;
  for (const el of parts.flatMap((p) => all(p, "*"))) {
    if (INHERENT.test(el.tagName) || el.closest("details:not([open])")) continue;
    const look = getComputedStyle(el);
    let gone = look.display === "none" || look.visibility === "hidden";
    if (!gone && (look.overflow === "hidden" || look.clip !== "auto")) {
      const box = el.getBoundingClientRect();
      gone = box.width <= 1 && box.height <= 1;
    }
    if (gone && !(look.display === "none" && el.querySelector("p"))) el.setAttribute("data-seek-gone", "");
  }

  // ---- The copy, and what goes from it -------------------------------------

  const page = document.createElement("main");
  page.id = "seek-reader";
  for (const part of above) {
    const copy = part.cloneNode(true);
    if (part.tagName !== "P") copy.classList.add("seek-above");
    page.append(copy);
  }
  if (lead) page.append(lead.cloneNode(true));
  page.append(...article.cloneNode(true).childNodes);

  all(page, "[data-seek-gone]").forEach((n) => n.remove());
  all(page, "[style]").forEach((n) => n.removeAttribute("style"));
  // A picture in a button, a click to see it larger, is the picture.
  for (const b of all(page, "button")) if (b.querySelector("img,picture,video")) b.replaceWith(...b.childNodes);
  // Not a header: the opening picture is in it as often as not.
  all(page, 'script,style,link,noscript,form,nav,aside,footer,button,input,select,textarea,[role="complementary"],[role="navigation"],'
    + '[role="banner"],[aria-hidden="true"],.video-js>[class*="vjs-"]:not(video)').forEach((n) => n.remove());
  // A site's own elements draw what they like (a Copy button) once they are in
  // the page again: only what was put inside them stays.
  for (const own of all(page, "*").filter((n) => n.localName.includes("-")).reverse()) own.replaceWith(...own.childNodes);
  // Boxes set in the text that aren't of it. A short one only: a page about
  // newsletters may keep all it says in a box named so.
  for (const n of all(page, '[class*="newsletter" i],[class*="related" i],[class*="promo" i],[class*="share" i],[class*="social" i],[id*="comments" i]')) {
    if (n.querySelectorAll("p").length < 3) n.remove();
  }

  // Video is part of the article, and so is a chart or a map. Any other frame
  // is an advertisement or a widget.
  const PLAYERS = /(^|\.)(youtube|youtube-nocookie|vimeo|dailymotion|loom|streamable|wistia|ted)\.(com|net)$|^youtu\.be$/i;
  const CHARTS = /(^|\.)(flourish\.studio|flo\.uri\.sh|datawrapper\.de|dwcdn\.net|infogram\.com|tableau\.com|ig\.ft\.com)$/i;
  for (const f of all(page, "iframe")) {
    let at = null;
    try { at = new URL(f.getAttribute("src") || f.getAttribute("data-src") || "", location.href); } catch (e) {}
    const chart = at && (CHARTS.test(at.hostname) || (/(^|\.)google\.com$/.test(at.hostname) && at.pathname.startsWith("/maps")));
    if (!at || !/^https?:$/.test(at.protocol) || !(chart || PLAYERS.test(at.hostname))) { f.remove(); continue; }
    if (f.getAttribute("src") !== at.href) f.setAttribute("src", at.href);
    f.removeAttribute("width");
    f.removeAttribute("height");
    if (chart) {
      const tall = +f.getAttribute("data-seek-tall");
      f.className = "seek-chart";
      f.style.height = `${tall > 60 ? tall : 420}px`;
    }
  }

  // A video fed by its player has nothing to play without it: it plays from
  // the plain address it names beside that, or is its poster, or goes.
  const videos = all(page, "video"), posters = videos.map((v) => v.poster).filter(Boolean);
  for (const img of all(page, "img")) if (posters.includes(img.src)) img.remove();
  for (const v of videos) {
    const sources = all(v, "source");
    if (![v, ...sources].some((s) => /^blob:/.test(s.getAttribute("src") || ""))) { v.controls = true; continue; }
    const plain = sources.map((s) => s.src).find((s) => /^https?:/.test(s));
    if (plain) {
      sources.forEach((s) => s.remove());
      v.preload = "metadata";
      v.src = plain;
      v.controls = true;
      v.removeAttribute("autoplay");
      const player = v.parentNode.closest(".video-js");
      if (player) player.replaceWith(v);
    } else if (v.poster) {
      const still = document.createElement("img");
      still.src = v.poster;
      v.replaceWith(still);
    } else v.remove();
  }

  // A picture with nothing behind it, then a box with nothing left in it.
  for (const img of all(page, "img")) if (!img.getAttribute("src") || img.getAttribute("src").startsWith("data:image")) img.remove();
  for (const box of all(page, "figure,picture,div,section,p,ul,ol,li").reverse()) {
    if (!box.textContent.trim() && !box.querySelector("img,video,audio,iframe,svg,canvas,table")) box.remove();
  }
  for (const t of all(page, "table")) {
    const wide = document.createElement("div");
    wide.className = "seek-wide";
    t.replaceWith(wide);
    wide.append(t);
  }
  const again = title.replace(/\s+/g, " ").toLowerCase();
  all(page, "h1").filter((h) => said(h).toLowerCase() === again).forEach((h) => h.remove());

  // ---- In the page's place -------------------------------------------------

  const minutes = Math.max(1, Math.round(said(page).split(" ").length / 230));
  const top = document.createElement("h1"), from = document.createElement("p");
  top.textContent = title;
  from.className = "seek-from";
  from.textContent = [location.hostname.replace(/^www\./, ""), `${minutes} min read`].filter(Boolean).join(" · ");
  page.prepend(top, from);

  all(document, 'style,link[rel~="stylesheet" i]').forEach((s) => s.remove());
  for (const el of [document.documentElement, document.body]) for (const a of ["style", "class", "bgcolor", "text"]) el.removeAttribute(a);
  document.body.replaceChildren(page);
  // Not a <style>: a site may forbid those (Content-Security-Policy).
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(SHEET);
  document.adoptedStyleSheets = [sheet];
  scrollTo(0, 0);
  return true;
})()
