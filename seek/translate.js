// Translating a page: run in Seek's own world when it is asked for. It hands out the
// page's words, what is on the screen first, and puts what comes back in the same
// text nodes. Links, bold and pictures inside a sentence move with their words; no
// element is made or taken away, and `original()` puts everything back.
(() => {
  if (window.__seekWords) return;

  const SKIP = "script,style,noscript,template,code,pre,kbd,samp,textarea,svg,math,canvas,object,embed,iframe,audio,video,[translate=no],.notranslate,"
    + "[contenteditable]:not([contenteditable=false]),[class*=material-icons],[class*=material-symbols]";
  const INLINE = new Set("A ABBR B BDI BDO CITE DEL DFN EM FONT I INS LABEL MARK Q S SMALL SPAN STRIKE STRONG SUB SUP TIME U".split(" "));
  const BLOCK = "address,article,aside,blockquote,br,button,dd,details,div,dl,dt,fieldset,figure,footer,form,h1,h2,h3,h4,h5,h6,header,hr,li,main,nav,ol,p,section,select,table,ul,input";
  const ASIDE = "nav,aside,footer,[role=navigation],[role=complementary],[role=contentinfo]";
  const NAMES = ["placeholder", "title", "alt", "aria-label"];
  const LETTER = /\p{L}/u;
  const FIRST = 500, MOST = 1600; // letters handed out at once: on the screen, and below it

  let direction = "", target = "", stopped = false, told = false;
  let waiting = new Map(); // its parent → the runs of it still to do
  let names = []; // [element, attribute]
  const near = new Set(), known = new Map(), out = new Map();
  const texts = new Map(), turned = new Map(), orders = [], made = new Set(), labels = new Map(); // what was there
  let count = 0, wake = null;

  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const plain = (s) => s.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#0?39;|&apos;/g, "'").replace(/&nbsp;/g, "\u00a0").replace(/&amp;/g, "&");
  const skipped = (el) => el.matches(SKIP) || el.lang && target && el.lang.toLowerCase().split("-")[0] === target.split("-")[0].toLowerCase() && el !== document.documentElement;
  const done = (node) => texts.has(node) && texts.get(node).put === node.data;
  const flows = (el) => INLINE.has(el.tagName) && !el.shadowRoot && !el.querySelector(BLOCK) && getComputedStyle(el).display.startsWith("inline")
    && !/flex|grid/.test(getComputedStyle(el).display);

  const sight = new IntersectionObserver((seen) => {
    for (const s of seen) if (s.isIntersecting) near.add(s.target); else near.delete(s.target);
    poke();
  }, { rootMargin: "60% 0px" });

  function poke() { if (wake) { const go = wake; wake = null; go(); } }

  function walk(el) {
    if (skipped(el)) return;
    for (const name of NAMES) if (el.hasAttribute(name) && LETTER.test(el.getAttribute(name)) && !labels.get(el)?.[name]) names.push([el, name]);
    if (el.tagName === "INPUT" && /^(submit|button|reset)$/.test(el.type) && LETTER.test(el.value)) names.push([el, "value"]);
    if (el.shadowRoot) { watch(el.shadowRoot); children(el.shadowRoot); }
    children(el);
  }

  function children(parent) {
    let run = [];
    const flush = () => { if (run.length) sentence(parent, run); run = []; };
    for (const node of [...parent.childNodes]) {
      if (node.nodeType === 3) run.push(node);
      else if (node.nodeType !== 1) continue;
      else if (node.tagName === "IMG" || node.matches(SKIP) && !/^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE)$/.test(node.tagName)) run.push(node);
      else if (flows(node)) run.push(node);
      else if (!/^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE)$/.test(node.tagName)) { flush(); walk(node); }
    }
    flush();
  }

  // Words with links among them are one sentence; links and nothing else are a row of them.
  function sentence(parent, run) {
    const own = run.filter((n) => n.nodeType === 3 && LETTER.test(n.data));
    if (!own.length) {
      for (const n of run) if (n.nodeType === 1) walk(n);
      return;
    }
    if (own.every(done)) return;
    for (const n of run) if (n.nodeType === 1) for (const el of [n, ...n.querySelectorAll("*")]) for (const name of NAMES)
      if (!skipped(n) && el.hasAttribute(name) && LETTER.test(el.getAttribute(name)) && !labels.get(el)?.[name]) names.push([el, name]);
    const runs = waiting.get(parent) || [];
    if (!runs.length) { waiting.set(parent, runs); if (parent.nodeType === 1) sight.observe(parent); }
    if (!runs.some((r) => r[0] === run[0])) runs.push(run);
  }

  function marked(run) {
    const els = [];
    const write = (node) => {
      if (node.nodeType === 3) return esc(node.data.replace(/\s+/g, " "));
      if (node.nodeType !== 1) return "";
      const i = els.push(node);
      if (node.tagName === "IMG" || skipped(node)) return `<img data-i="${i}">`;
      return `<b data-i="${i}">${[...node.childNodes].map(write).join("")}</b>`;
    };
    return { text: run.map(write).join("").trim(), els };
  }

  function grown(text) { // what came back, as a tree
    const top = { kids: [] }, open = [top];
    for (const m of text.matchAll(/<(\/?)(\w+)(?:\s+data-i="?(\d+)"?)?[^>]*>|([^<]+)/g)) {
      const here = open[open.length - 1];
      if (m[4]) here.kids.push(plain(m[4]));
      else if (m[1]) { if (open.length > 1) open.pop(); }
      else {
        const one = { i: +m[3], kids: [] };
        here.kids.push(one);
        if (m[2] !== "img") open.push(one);
      }
    }
    return top.kids;
  }

  const words = (kids) => kids.map((k) => typeof k === "string" ? k : words(k.kids)).join("");

  function set(node, data) {
    const was = texts.get(node);
    texts.set(node, { old: was && was.put === node.data ? was.old : node.data, put: data });
    if (node.data !== data) node.data = data;
  }

  function lay(parent, nodes, kids, els, used) {
    const mine = nodes.filter((n) => n.nodeType === 3), want = [];
    let words_ = "";
    const say = () => {
      if (!words_) return;
      let node = mine.shift();
      if (!node) { node = document.createTextNode(""); made.add(node); }
      want.push([node, words_]);
      words_ = "";
    };
    for (const kid of kids) {
      const el = typeof kid === "string" ? null : els[kid.i - 1];
      if (!el || used.has(el) || el.parentNode !== parent) { words_ += typeof kid === "string" ? kid : words(kid.kids); continue; }
      used.add(el);
      say();
      want.push([el, kid]);
    }
    say();
    for (const n of nodes) if (n.nodeType === 1 && !used.has(n)) { used.add(n); want.push([n, { kids: [] }]); }
    for (const n of mine) want.push([n, ""]);
    const end = nodes[nodes.length - 1].nextSibling;
    const order = want.map((w) => w[0]), now = nodes.filter((n) => order.includes(n));
    if (order.length !== now.length || order.some((n, i) => n !== now[i])) {
      orders.push([parent, [...parent.childNodes].filter((n) => !made.has(n))]);
      for (const n of order) parent.insertBefore(n, end);
    }
    want.forEach(([node, what], at) => {
      if (node.nodeType === 3) {
        // A picture or a bit of code keeps the space beside it, which the engine drops.
        const before = order[at - 1], after = order[at + 1];
        if (what && before && before.tagName && skippedOrPicture(before) && /^[\p{L}\d]/u.test(what)) what = " " + what;
        if (what && after && after.tagName && skippedOrPicture(after) && /[\p{L}\d]$/u.test(what)) what += " ";
        set(node, what);
      } else if (!skippedOrPicture(node) && node.childNodes.length) lay(node, [...node.childNodes].filter((n) => n.nodeType === 3 || n.nodeType === 1), what.kids, els, used);
    });
  }
  const skippedOrPicture = (el) => el.tagName === "IMG" || skipped(el);

  function put(run, els, text) {
    const parent = run[0].parentNode;
    if (!parent || run.some((n) => n.parentNode !== parent)) return; // the page moved on
    const whole = run.map((n) => n.textContent).join("");
    const lead = /^\s*/.exec(whole)[0], tail = /\s*$/.exec(whole)[0];
    const kids = grown(text);
    if (lead) kids.unshift(lead);
    if (tail) kids.push(tail);
    lay(parent, run, kids, els, new Set());
    const box = parent.nodeType === 1 ? parent : null;
    if (direction && box && !turned.has(box) && getComputedStyle(box).direction !== direction) {
      turned.set(box, box.getAttribute("dir"));
      box.setAttribute("dir", direction);
    }
  }

  function name(el, which, text) {
    const was = which === "value" ? el.value : el.getAttribute(which);
    labels.set(el, { ...labels.get(el), [which]: { old: was, put: text } });
    if (which === "value") el.value = text; else el.setAttribute(which, text);
  }

  // What the page adds or changes, but not what is put there here.
  function changed(all) {
    const again = new Set();
    for (const m of all) {
      if (m.type === "characterData") { if (!done(m.target) && m.target.parentElement) again.add(m.target.parentElement); }
      else for (const n of m.addedNodes) if (n.parentNode && !(n.nodeType === 3 && (done(n) || !LETTER.test(n.data)))) again.add(n.nodeType === 1 ? n : n.parentNode);
    }
    for (let el of again) {
      if (!el.isConnected) continue;
      while (el.nodeType === 1 && INLINE.has(el.tagName) && el.parentElement) el = el.parentElement;
      if (el.nodeType === 11) children(el); else if (!el.closest(SKIP)) walk(el);
    }
    if (again.size) { told = false; poke(); }
  }
  const observer = new MutationObserver(changed), WHAT = { childList: true, characterData: true, subtree: true };
  const watch = (root) => observer.observe(root, WHAT);
  const quietly = (act) => { changed(observer.takeRecords()); act(); observer.takeRecords(); };

  function handful() {
    const jobs = [], list = [];
    let size = 0, seen = false;
    const take = (parent, most) => {
      const runs = waiting.get(parent);
      while (runs && runs.length && size < most) {
        const run = runs.shift();
        if (!run[0].isConnected) continue;
        const { text, els } = marked(run);
        const old = known.get(text);
        if (old !== undefined) { quietly(() => put(run, els, old)); continue; }
        jobs.push({ run, els, text });
        list.push(text);
        size += text.length;
      }
      if (!runs || !runs.length) { waiting.delete(parent); near.delete(parent); if (parent.nodeType === 1) sight.unobserve(parent); }
    };
    // On the screen from the top, then what is just off it.
    const far = (p) => { const r = p.getBoundingClientRect(); return r.bottom < 0 ? innerHeight - r.bottom : r.top > innerHeight ? r.top : Math.max(0, r.top) / 4 + (p.nodeType === 1 && p.closest(ASIDE) ? innerHeight / 2 : 0); };
    for (const [at, p] of [...near].filter((p) => waiting.has(p)).map((p) => [far(p), p]).sort((a, b) => a[0] - b[0])) {
      if (size >= FIRST) break;
      take(p, FIRST);
      if (size && at < innerHeight) seen = true;
    }
    if (!size) for (const p of [...waiting.keys()]) { if (size >= MOST) break; take(p, MOST); }
    while (!size && names.length && list.length < 40) {
      const [el, which] = names.shift();
      if (!el.isConnected || labels.get(el)?.[which]) continue;
      const text = esc(which === "value" ? el.value : el.getAttribute(which) || "");
      if (known.has(text)) { name(el, which, plain(known.get(text))); continue; }
      if (text.length < 300) { jobs.push({ el, which, text }); list.push(text); }
    }
    return [jobs, list, seen];
  }

  window.__seekWords = {
    begin(to, dir) {
      target = to;
      direction = dir;
      watch(document.documentElement);
      if (document.body) walk(document.body);
      return true;
    },
    // The next texts to translate, when there are any. `done`, once, as all there was is in place.
    async next() {
      if (!told) await new Promise((go) => setTimeout(go, 30)); // what is in sight is known by then
      for (;;) {
        if (stopped) return JSON.stringify({ stopped });
        const [jobs, list, seen] = handful();
        if (jobs.length) {
          out.set(++count, jobs);
          jobs.seen = seen;
          return JSON.stringify({ id: count, texts: list, left: waiting.size, seen: seen || [...out.values()].some((j) => j.seen) });
        }
        if (!told && !out.size) { told = true; return JSON.stringify({ done: true }); }
        await new Promise((go) => { const other = wake; wake = () => { other?.(); go(); }; });
      }
    },
    put(id, answers) {
      const jobs = out.get(id) || [];
      out.delete(id);
      if (stopped) return;
      quietly(() => jobs.forEach((job, i) => {
        const text = answers[i];
        if (typeof text !== "string" || !text) return;
        known.set(job.text, text);
        try { if (job.run) put(job.run, job.els, text); else name(job.el, job.which, plain(text)); } catch (e) {}
      }));
      if (!out.size) poke();
    },
    original() {
      stopped = true;
      observer.disconnect();
      sight.disconnect();
      for (const [parent, nodes] of orders.reverse()) if (nodes.every((n) => n.parentNode === parent) && nodes.length === [...parent.childNodes].filter((n) => !made.has(n)).length) for (const n of nodes) parent.appendChild(n);
      for (const n of made) n.remove();
      for (const [node, t] of texts) if (node.data === t.put && !made.has(node)) node.data = t.old;
      for (const [el, all] of labels) for (const [which, t] of Object.entries(all)) {
        if (which === "value") { if (el.value === t.put) el.value = t.old; } else if (el.getAttribute(which) === t.put) el.setAttribute(which, t.old);
      }
      for (const [el, dir] of turned) if (dir === null) el.removeAttribute("dir"); else el.setAttribute("dir", dir);
      poke();
      delete window.__seekWords;
    },
  };
})();
