// Collecting what a page lists: finds what repeats on it (products, results,
// rows), and reads each one as a row with named columns. Run in Seek's own
// script world when the panel (collect.rs) asks; it only reads, but for the
// press on "next page" it is told to make.
//
// Each value is read relative to the record it is in, and one that is missing
// stays empty, so it can't slip into the record after it. That, tables with
// their spans filled in, and what a page says of itself in its metadata, are
// after Blood Browser's `extract` (MIT, Context.dev); the code is Seek's own.
(() => {
  if (window.__collect) return;

  const MOST_ROWS = 5000, MOST_COLUMNS = 24, MOST_TEXT = 2000, LISTS = 8;
  const INLINE = /^(A|ABBR|B|BDI|BR|CITE|CODE|DATA|EM|FONT|I|MARK|Q|S|SMALL|SPAN|STRONG|SUB|SUP|TIME|U|VAR|WBR)$/;
  const SKIP = /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|SVG|svg|BUTTON|SELECT|INPUT|TEXTAREA|IFRAME|OBJECT|CANVAS|VIDEO|AUDIO)$/;
  const MONEY = /^(from\s+)?([$€£¥₹₽₩₺₫฿]|(USD|EUR|GBP|INR|Rs\.?|CHF|CAD|AUD|JPY|kr|zł)\s?)\s?\d[\d.,\s]*|^\d[\d.,\s]*\s?([$€£¥₹₽₩₺₫฿]|USD|EUR|GBP|INR|Rs|CHF|kr|zł)/i;
  const tidy = (s) => String(s || "").replace(/\s+/g, " ").trim().slice(0, MOST_TEXT);
  const own = (el) => [...el.childNodes].some((n) => n.nodeType === 3 && n.data.trim());
  const shown = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width <= 1 || r.height <= 1) return false;
    const s = getComputedStyle(el);
    return s.visibility !== "hidden" && s.opacity !== "0";
  };
  const all = (sel, of = document) => { try { return [...of.querySelectorAll(sel)]; } catch (e) { return []; } };
  const web = (u) => { if (!u) return ""; try { const a = new URL(u, document.baseURI); return /^https?:$/.test(a.protocol) ? a.href : ""; } catch (e) { return ""; } };
  const classes = (el) => [...el.classList].filter((c) => c.length < 60).sort();
  const tag = (el) => CSS.escape(el.localName);
  const named = (el, cs) => tag(el) + cs.map((c) => "." + CSS.escape(c)).join("");

  const pathTo = (el) => {
    const steps = [];
    for (; el && el !== document.documentElement; el = el.parentElement) {
      if (el.id && !/\d/.test(el.id) && all("#" + CSS.escape(el.id)).length === 1) { steps.unshift("#" + CSS.escape(el.id)); break; }
      const alike = el.parentElement ? [...el.parentElement.children].filter((c) => c.localName === el.localName) : [el];
      steps.unshift(alike.length > 1 ? `${tag(el)}:nth-of-type(${alike.indexOf(el) + 1})` : tag(el));
    }
    return steps.join(" > ");
  };

  // ---- A record, as the values in it -------------------------------------------

  // {path: [value, …]} in the order of the page. A record can be more than one
  // element (a title's row and the line under it): `parts`.
  function fields(parts) {
    const found = new Map();
    const put = (path, value) => {
      if (!value) return;
      if (!found.has(path)) found.set(path, []);
      found.get(path).push(value);
    };
    const walk = (el, path) => {
      if (SKIP.test(el.tagName) || el.hasAttribute("data-seek-own")) return;
      if (el.tagName === "IMG") {
        // What stands in for it until it comes is no picture.
        const real = (u) => (u && !/^data:|placeholder|spacer|blank\.|pixel\.|transparent/i.test(u) ? web(u) : "");
        put(path + "@src", real(el.currentSrc) || real(el.src) || real(el.dataset.src) || real((el.dataset.srcset || "").split(" ")[0]));
        return;
      }
      if (!shown(el) && !el.querySelector("img") && getComputedStyle(el).display !== "contents") return;
      if (el.tagName === "A" && el.getAttribute("href") && !el.getAttribute("href").startsWith("#")) put(path + "@href", web(el.href));
      const inside = [...el.children];
      if (own(el) && inside.every((c) => INLINE.test(c.tagName) && !c.querySelector("img,div,p,ul,table"))) {
        const text = whole(el);
        put(path, text);
        // "by <b class=author>Ada</b>, 3 days ago": the named part for itself too.
        if (!MONEY.test(text)) for (const c of el.querySelectorAll("[class]")) {
          const part = whole(c);
          if (part.length > 2 && part !== text && shown(c)) put(`${path}>${step(c)}`, part);
        }
        for (const a of inside) if (a.tagName === "A" && a.getAttribute("href")) put(`${path}>${step(a)}@href`, web(a.href));
        return;
      }
      if (own(el)) put(path, tidy([...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.data).join(" ")));
      if (!inside.length && !own(el)) {
        // Nothing to read but what it is called: stars, icons.
        const word = el.getAttribute("aria-label") || el.getAttribute("title") || el.getAttribute("content") || "";
        put(path + "@label", tidy(word));
      }
      for (const c of inside) walk(c, `${path}>${step(c)}`);
    };
    parts.forEach((el, i) => walk(el, i ? `+${i}` : ""));
    return found;
  }
  const step = (el) => {
    if (/^(TD|TH)$/.test(el.tagName)) return `${el.localName}[${el.cellIndex}]`;
    const first = el.classList[0];
    return first ? `${el.localName}.${first}` : el.localName;
  };
  // Its words, and in full where the page cut them short itself.
  const whole = (el) => {
    let text = tidy(el.innerText || el.textContent);
    if ([...el.querySelectorAll("sup")].some((s) => /^\[\w{1,3}\]$/.test(tidy(s.textContent)))) text = tidy(text.replace(/\[\w{1,3}\]/g, "")); // footnotes
    const title = tidy(el.getAttribute("title"));
    return /(…|\.\.\.)$/.test(text) && title.startsWith(text.replace(/\s*(…|\.\.\.)$/, "").slice(0, 200)) ? title : text;
  };

  // "path" is all there is at that path, "path#1" the second.
  // "one || other": the first of them that is there.
  const value = (got, key) => {
    if (key.includes(" || ")) return key.split(" || ").map((k) => value(got, k)).find(Boolean) || "";
    const m = /^(.*)#(\d+)$/.exec(key), list = got.get(m ? m[1] : key) || [];
    return m ? list[+m[2]] || "" : list.join(", ").slice(0, MOST_TEXT);
  };

  // ---- Which elements are the records ------------------------------------------

  function records(sel, parts) {
    const els = all(sel).slice(0, MOST_ROWS);
    if (!parts) return els.map((el) => [el]);
    const heads = new Set(els);
    return els.map((el) => {
      const record = [el];
      for (let n = el.nextElementSibling; n && !heads.has(n) && record.length < 4; n = n.nextElementSibling) record.push(n);
      return record;
    });
  }

  // The elements alike among a parent's children, as selectors.
  function groups(parent, least) {
    const byTag = new Map(), out = [];
    for (const c of parent.children) {
      if (SKIP.test(c.tagName) || c.tagName === "BR" || c.tagName === "HR" || c.tagName === "OPTION") continue;
      if (!byTag.has(c.localName)) byTag.set(c.localName, []);
      byTag.get(c.localName).push(c);
    }
    for (const els of byTag.values()) {
      if (els.length < least) continue;
      const count = new Map();
      els.forEach((el) => classes(el).forEach((c) => count.set(c, (count.get(c) || 0) + 1)));
      const sets = [els];
      [...count].filter(([, n]) => n >= least && n < els.length).sort((a, b) => b[1] - a[1]).slice(0, 2)
        .forEach(([c]) => sets.push(els.filter((el) => el.classList.contains(c))));
      for (const set of sets) {
        const same = classes(set[0]).filter((c) => set.every((el) => el.classList.contains(c))).slice(0, 4);
        const me = named(set[0], same);
        const up = classes(parent).slice(0, 3);
        // With a name of its own, wherever its like is; without, in this place only.
        out.push({ sel: same.length && up.length ? `${named(parent, up)} > ${me}` : `${pathTo(parent)} > ${me}`, parent, n: set.length, set });
      }
    }
    return out;
  }

  const SIDE = "nav,footer,[role=navigation],[role=contentinfo],[role=menu],[role=menubar],[role=tablist]";
  function weigh(sel, parts) {
    const found = records(sel, parts).filter((r) => shown(r[0]));
    if (found.length < 2) return null;
    const some = found.slice(0, 12), count = new Map();
    let text = 0, area = 0, links = 0, many = 0;
    for (const record of some) {
      const got = fields(record);
      for (const k of got.keys()) count.set(k, (count.get(k) || 0) + 1);
      for (const [k, v] of got) { const n = v.join(" ").length; if (!k.includes("@")) { text += n; if (v.length > 4) many += n; } if (/(^|>)a[^>]*$/.test(k)) links += n; }
      for (const el of record) { const r = el.getBoundingClientRect(); area += r.width * r.height; }
    }
    const usual = [...count.values()].filter((n) => n >= some.length * 0.6).length;
    if (!usual || !text && !area) return null;
    const share = Math.min(4, area / some.length * found.length / (innerWidth * Math.max(innerHeight, 400)));
    let score = Math.min(found.length, 60) ** 0.6 * Math.min(usual, 12) * Math.sqrt(share);
    if (usual <= 2 && text / some.length < 30) score *= 0.3;
    if (text && links / text > 0.9 && usual <= 2) score *= 0.5;
    if (text && many / text > 0.5) score *= 0.2;  // a list of lists
    if (found[0][0].closest(SIDE)) score *= 0.1;
    else if (found[0][0].closest("header,aside")) score *= 0.4;
    return { score, n: found.length };
  }

  // Lines between the records belong to the one before, where every gap has them.
  const together = (set) => {
    if (set.length < 3 || set[0].parentElement !== set[1].parentElement) return false;
    const gaps = set.slice(0, -1).map((el) => { let n = 0; for (let x = el.nextElementSibling; x && x !== set[set.indexOf(el) + 1]; x = x.nextElementSibling) n++; return n; });
    return gaps.every((n) => n >= 1 && n <= 3) && gaps.filter((n) => n === gaps[0]).length >= gaps.length * 0.8;
  };

  const label = (el) => {
    const near = el.closest("table")?.caption || null;
    if (near) return tidy(near.innerText).slice(0, 40);
    for (let up = el, i = 0; up && i < 5; up = up.parentElement, i++) {
      const said = up.getAttribute && up.getAttribute("aria-label");
      if (said) return tidy(said).slice(0, 40);
      for (let p = up.previousElementSibling, j = 0; p && j < 4; p = p.previousElementSibling, j++) {
        const h = /^H[1-6]$/.test(p.tagName) ? p : p.querySelector("h1,h2,h3,h4");
        if (h && shown(h)) return tidy(h.innerText).slice(0, 40);
      }
    }
    return "";
  };

  const realTable = (t) => !t.querySelector("table") && t.rows.length >= 2 && (t.querySelector("th") || t.rows[0].cells.length > 1 && t.tBodies.length)
    && !/^(presentation|none)$/.test(t.getAttribute("role") || "") && shown(t) && [...t.rows].some((r) => r.cells.length > 1)
    && (t.querySelector("th") || [...t.rows].every((r) => r.cells.length === t.rows[0].cells.length));

  function find(least = 3) {
    const out = new Map();
    const inTable = new Set();
    for (const t of all("table").filter(realTable).slice(0, 30)) {
      const r = t.getBoundingClientRect(), wide = Math.max(...[...t.rows].slice(0, 20).map((x) => x.cells.length));
      const share = Math.min(4, r.width * r.height / (innerWidth * Math.max(innerHeight, 400)));
      const heads = !!t.querySelector("th");
      if (!heads && t.rows.length < 3) continue;
      const score = Math.min(t.rows.length, 60) ** 0.6 * Math.min(wide, 12) * Math.sqrt(share) * (heads ? 1.3 : 0.8) * (t.closest(SIDE) ? 0.1 : 1);
      const sel = pathTo(t);
      out.set(sel, { kind: "table", sel, score, n: grid(t).rows.length, label: label(t) });
      inTable.add(t);
    }
    const tried = new Set();
    for (const parent of document.body ? [document.body, ...document.body.querySelectorAll("*")] : []) {
      if (parent.childElementCount < least || SKIP.test(parent.tagName) || parent.tagName === "TR" || parent.hasAttribute("data-seek-own")) continue;
      const t = parent.closest("table");
      if (t && inTable.has(t)) continue;
      for (const g of groups(parent, least)) {
        if (tried.has(g.sel) || tried.size > 1500) continue;
        tried.add(g.sel);
        const parts = together(g.set), w = weigh(g.sel, parts);
        if (w) out.set(g.sel, { kind: "list", sel: g.sel, parts, score: w.score, n: w.n, label: label(parent) });
      }
    }
    const best = [...out.values()].sort((a, b) => b.score - a.score), kept = [];
    for (const c of best) {
      if (kept.length >= LISTS || c.score < best[0].score * 0.04) break;
      // The same records by another name.
      const mine = all(c.sel);
      if (kept.some((k) => k.first === mine[0] && k.n === c.n)) continue;
      kept.push({ ...c, first: mine[0] });
    }
    return kept;
  }

  // ---- Columns -------------------------------------------------------------------

  const DATE = /^(\d{4}-\d\d-\d\d|\d{1,2}[./]\d{1,2}[./]\d{2,4}|(\d{1,2}(st|nd|rd|th)?\s+)?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?(\s+\d{4})?|.*\b(ago|yesterday|today)$)/i;
  const PLAIN = new Set(("text item col column row left right wrapper container content box block inner outer body main info data value label link list element component module "
    + "span wrap small large medium big title-text field cell top bottom center meta first last a b c d x primary secondary default base root group section part line card normal none bold muted gray grey hidden visible flex inline icon btn button present link links js ellipsis truncate weight color font size").split(" "));
  const wordOf = (path) => {
    const last = path.replace(/@\w+$|#\d+$/g, "").split(">").reverse();
    for (const s of last.slice(0, 2)) {
      if (/[A-Z]{2}|\d/.test(s.split(".")[1] || "")) continue;  // made by a machine
      const c = (s.split(".")[1] || "").replace(/([a-z])([A-Z])/g, "$1-$2").toLowerCase();
      if (!/^[a-z]+([-_]+[a-z]+)*$/.test(c)) continue;
      const w = c.split(/[-_]+/).filter((x) => x.length > 2 && x.length < 15 && !PLAIN.has(x));
      if (w.length) return w.slice(-2).join(" ");
    }
    return "";
  };
  const big = (s) => s.charAt(0).toUpperCase() + s.slice(1);

  function columns(got) {
    const n = got.length, seen = new Map();
    for (const g of got) for (const [path, v] of g) {
      if (!seen.has(path)) seen.set(path, { has: 0, most: 0, least: 99 });
      const s = seen.get(path);
      s.has++; s.most = Math.max(s.most, v.length); s.least = Math.min(s.least, v.length);
    }
    let out = [];
    for (const [path, s] of seen) {
      if (s.has < Math.max(1, n * 0.1)) continue;
      // As many in every record: each is something of its own. Else one list.
      if (s.most > 1 && s.most === s.least && s.most <= 6) for (let i = 0; i < s.most; i++) out.push(`${path}#${i}`);
      else out.push(path);
    }
    // Cards of two makes have the same thing at two places: one column, where no
    // record has both.
    const full = (k) => got.map((g) => !!value(g, k)), leaf = (k) => k.replace(/#\d+$/, "").split(">").pop();
    for (let i = 0; i < out.length; i++) for (let j = i + 1; j < out.length; j++) {
      if (!leaf(out[i]) || leaf(out[i]) !== leaf(out[j]) || /#/.test(out[i] + out[j])) continue;
      const a = full(out[i]), b = full(out[j]);
      if (a.some((x, r) => x && b[r]) || a.every(Boolean)) continue;
      out[i] += " || " + out[j];
      out.splice(j--, 1);
    }
    const lot = (key) => key.split(" || ").some((k) => (seen.get(k) || { most: 1 }).most > 1);
    const told = new Map(), names = new Map();
    let named = false;
    out = out.map((key) => {
      const values = got.map((g) => value(g, key)), full = values.filter(Boolean), same = values.join("\u0001");
      if (told.has(same)) told.get(same).push(key);
      if (!full.length || told.has(same)) return null;
      const also = [key];  // where else the same is
      told.set(same, also);
      const path = key.replace(/#\d+$/, ""), at = (/@(\w+)$/.exec(path) || [])[1], most = (re) => full.filter((v) => re.test(v)).length > full.length * 0.7;
      const once = n > 2 && full.length === n && new Set(values).size === 1;
      let kind = "text", name = "";
      if (at === "href") { kind = "link"; name = "Link"; }
      else if (at === "src") { kind = "picture"; name = "Picture"; }
      else if (most(MONEY)) { kind = "price"; name = "Price"; }
      else if (most(DATE) || />time[.\w-]*$/.test(path)) { kind = "date"; name = "Date"; }
      else {
        const long = full.reduce((a, v) => a + v.length, 0) / full.length;
        const head = /(^|>)(h[1-6]|dt)\b/.test(path) || /(title|name|heading|subject)/i.test(path.split(">").slice(-2).join(">"));
        const word = wordOf(path);
        if (!named && !once && !lot(key) && long > 2 && (head || /(^|>)a(\.[^>]*)?$/.test(path) && long > 8)) { name = "Name"; named = true; }
        else name = word ? big(word) : long > 120 ? "Description" : "Text";
      }
      return { key, kind, name, shown: !once && !(at && lot(key)), also };
    }).filter(Boolean);
    const last = (c) => (c.kind === "link" ? 1 : c.kind === "picture" ? 2 : 0);
    out = out.map((c, i) => [c, i]).sort((a, b) => last(a[0]) - last(b[0]) || a[1] - b[1]).map(([c]) => c);
    if (out.length > MOST_COLUMNS) out = [...out.filter((c) => c.shown), ...out.filter((c) => !c.shown)].slice(0, MOST_COLUMNS);
    let links = 0;
    // The link of the name is the record's own, not the one to sign in or to vote.
    const title = out.find((c) => c.name === "Name"), at = title ? title.key.split(" || ")[0].replace(/#\d+$/, "") : null;
    const mine = at === null ? -1 : out.findIndex((c) => c.kind === "link" && c.also.join(" || ").split(" || ").some((k) => { const p = k.replace(/@href(#\d+)?$/, ""); return p === at || p && at.startsWith(p + ">") || p.startsWith(at + ">"); }));
    const first = out.findIndex((c) => c.kind === "link");
    if (mine > first) out.splice(first, 0, out.splice(mine, 1)[0]);
    for (const c of out) {
      // The first link is the record's own; the others are there to be ticked.
      if (c.kind === "link" && ++links > 1) c.shown = false;
      const k = names.get(c.name) || 0;
      names.set(c.name, k + 1);
      if (k) c.name += " " + (k + 1);
      delete c.also;
    }
    return out;
  }

  // ---- Tables ----------------------------------------------------------------------

  // Every row as wide as the table, a cell that spans written in each place.
  function grid(t) {
    const rows = [], down = [];
    let heads = null;
    for (const tr of [...t.rows].slice(0, MOST_ROWS)) {
      const row = [], links = [];
      let c = 0;
      const fall = () => { while (down[c] && down[c].left > 0) { row[c] = down[c].text; links[c] = down[c].link; down[c].left--; c++; } };
      for (const cell of tr.cells) {
        fall();
        const text = whole(cell), a = cell.querySelector("a[href]"), link = a && !a.getAttribute("href").startsWith("#") ? web(a.href) : "";
        for (let i = 0; i < Math.min(cell.colSpan || 1, 50); i++, c++) {
          row[c] = text; links[c] = link;
          if (cell.rowSpan > 1) down[c] = { text, link, left: cell.rowSpan - 1 };
        }
      }
      fall();
      const head = tr.cells.length && [...tr.cells].every((x) => x.tagName === "TH");
      if (head && (!rows.length || tr.closest("thead"))) heads = heads ? heads.map((h, i) => (row[i] && row[i] !== h ? `${h} ${row[i]}`.trim() : h)) : row;
      else if (!head && row.some(Boolean) && shown(tr)) rows.push({ row, links });
    }
    return { heads, rows };
  }
  function readTable(t, asked) {
    const { heads, rows } = grid(t), wide = Math.min(MOST_COLUMNS, Math.max(0, ...rows.map((r) => r.row.length)));
    let cols = asked;
    if (!cols) {
      cols = [];
      const names = new Map();
      for (let i = 0; i < wide; i++) {
        let name = (heads && heads[i] || "").replace(/\[\w+\]/g, "").trim().slice(0, 60) || `Column ${i + 1}`;
        const k = names.get(name) || 0;
        names.set(name, k + 1);
        if (k) name += " " + (k + 1);
        if (rows.some((r) => r.row[i])) cols.push({ key: `c${i}`, kind: "text", name, shown: true });
        if (rows.filter((r) => r.links[i]).length > rows.length * 0.5) cols.push({ key: `c${i}@href`, kind: "link", name: `${name} link`, shown: false });
      }
    }
    const cell = (r, key) => { const i = parseInt(key.slice(1), 10); return (key.endsWith("@href") ? r.links[i] : r.row[i]) || ""; };
    return { columns: cols, rows: rows.map((r) => cols.map((c) => cell(r, c.key))) };
  }

  // ---- The page itself, as one row ---------------------------------------------------

  function about() {
    const meta = (...names) => { for (const n of names) { const m = document.querySelector(`meta[property="${n}"],meta[name="${n}"],meta[itemprop="${n}"]`); if (m && m.content) return tidy(m.content); } return ""; };
    const things = [];
    const dig = (x, deep) => {
      if (deep > 4 || !x || typeof x !== "object" || things.length > 200) return;
      if (Array.isArray(x)) return x.forEach((y) => dig(y, deep + 1));
      things.push(x);
      dig(x["@graph"], deep + 1); dig(x.mainEntity, deep + 1);
    };
    for (const s of all('script[type="application/ld+json"]').slice(0, 20)) try { dig(JSON.parse(s.textContent), 0); } catch (e) {}
    const main = things.find((t) => /Product|Article|Recipe|Event|JobPosting|Book|Movie|Place|Restaurant|Hotel|Course|Vehicle|Accommodation/.test(String(t["@type"]))) || {};
    const one = (v) => (Array.isArray(v) ? one(v[0]) : v && typeof v === "object" ? one(v.name || v.url || v["@id"]) : v === undefined || v === null ? "" : tidy(v));
    const offer = [].concat(main.offers || [])[0] || {}, price = one(offer.price || offer.lowPrice);
    const h1 = all("h1").find(shown);
    const row = [
      ["Name", "text", one(main.name || main.headline || main.title) || (h1 ? tidy(h1.innerText) : "") || meta("og:title") || tidy(document.title)],
      ["Price", "price", price ? `${price} ${one(offer.priceCurrency)}`.trim() : [meta("product:price:amount", "og:price:amount"), meta("product:price:currency", "og:price:currency")].join(" ").trim()],
      ["Availability", "text", one(offer.availability).replace(/^https?:\/\/schema\.org\//, "").replace(/([a-z])([A-Z])/g, "$1 $2")],
      ["Brand", "text", one(main.brand)],
      ["Rating", "text", one((main.aggregateRating || {}).ratingValue)],
      ["Author", "text", one(main.author) || meta("author", "article:author")],
      ["Date", "date", one(main.datePublished || main.startDate || main.datePosted) || meta("article:published_time")],
      ["Description", "text", one(main.description) || meta("og:description", "description")],
      ["Link", "link", web(document.querySelector("link[rel=canonical]")?.href || location.href) || location.href],
      ["Picture", "picture", web(one(main.image) || meta("og:image"))],
    ];
    return row;
  }
  function readPage(asked) {
    const row = about(), cols = asked || row.filter((x) => x[2]).map(([name, kind]) => ({ key: name, kind, name, shown: true }));
    return { columns: cols, rows: [cols.map((c) => (row.find((x) => x[0] === c.key) || [])[2] || "")] };
  }

  // ---- What the panel asks --------------------------------------------------------------

  function read(what) {
    if (what.kind === "page") return readPage(what.columns);
    if (what.kind === "table") { const t = all(what.sel)[0]; return t && t.rows ? readTable(t, what.columns) : { columns: what.columns || [], rows: [] }; }
    const got = records(what.sel, what.parts).filter((r) => shown(r[0]) || r[0].querySelector("img")).map(fields).filter((g) => g.size);
    const cols = what.columns || columns(got);
    return { columns: cols, rows: got.map((g) => cols.map((c) => value(g, c.key))).filter((r) => r.some(Boolean)) };
  }
  const plain = ({ kind, sel, parts, label: l, n }) => ({ kind, sel: sel || "", parts: !!parts, label: l || "", n: n || 1 });
  const lists = () => [...find().map(plain), { kind: "page", sel: "", parts: false, label: "This page", n: 1 }];

  // ---- Showing which they are, and choosing another by a click --------------------------

  const layer = () => {
    const l = document.createElement("div");
    l.setAttribute("data-seek-own", "");
    l.style.cssText = "position:fixed;inset:0;pointer-events:none;z-index:2147483647";
    document.documentElement.append(l);
    return l;
  };
  const draw = (l, els) => {
    l.replaceChildren();
    for (const el of els) {
      const r = el.getBoundingClientRect();
      if (r.bottom < 0 || r.top > innerHeight || r.width < 2 || r.height < 2) continue;
      const box = document.createElement("div");
      box.style.cssText = `position:fixed;box-sizing:border-box;left:${r.left}px;top:${r.top}px;width:${r.width}px;height:${r.height}px;border:2px solid #3b82f6;background:rgba(59,130,246,.10);border-radius:5px`;
      l.append(box);
    }
  };
  const marked = (what) => (what.kind === "table" ? all(what.sel) : what.kind === "list" ? records(what.sel, what.parts).flat() : []);
  function flash(what) {
    const els = marked(what), l = layer(), until = performance.now() + 1400;
    if (els[0] && !els.some((el) => { const r = el.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight; })) els[0].scrollIntoView({ block: "center" });
    const go = () => { if (performance.now() > until) return l.remove(); draw(l, els); requestAnimationFrame(go); };
    go();
    return true;
  }

  // What repeats that `el` is in: the best of the lists round it.
  function around(el) {
    const t = el.closest("table");
    if (t && realTable(t)) return plain({ kind: "table", sel: pathTo(t), n: grid(t).rows.length, label: label(t) });
    let best = null;
    for (let me = el, far = 0; me && me.parentElement && me !== document.body; me = me.parentElement, far++) {
      for (const g of groups(me.parentElement, 2)) {
        if (!g.set.includes(me)) continue;
        const parts = together(g.set), w = weigh(g.sel, parts);
        // The nearer the better, but not one word of a record.
        const score = w && w.score * 0.9 ** far;
        if (w && (!best || score > best.score)) best = { kind: "list", sel: g.sel, parts, n: w.n, label: label(me.parentElement), score };
      }
    }
    return best && plain(best);
  }
  let over = null;
  const pick = () => new Promise((done) => {
    if (over) over(null);
    const l = layer(), tip = document.createElement("div");
    tip.setAttribute("data-seek-own", "");
    tip.style.cssText = "position:fixed;z-index:2147483647;left:50%;bottom:24px;transform:translateX(-50%);background:#1c1c1e;color:#fff;font:13px system-ui;padding:8px 14px;border-radius:8px;pointer-events:none;box-shadow:0 4px 20px rgba(0,0,0,.3)";
    tip.textContent = "Click one of the things to collect  ·  Esc to stop";
    document.documentElement.append(tip);
    let last = null, here = null, wait = 0;
    const look = (e) => {
      const el = document.elementFromPoint(e.clientX, e.clientY);
      if (!el || el === last) return;
      last = el;
      clearTimeout(wait);
      wait = setTimeout(() => { here = around(el); draw(l, here ? marked(here) : []); tip.textContent = here ? `${here.n} like this  ·  Click to collect them  ·  Esc to stop` : "Nothing else like this here  ·  Esc to stop"; }, 40);
    };
    const end = (said) => {
      clearTimeout(wait);
      for (const [name, f] of on) removeEventListener(name, f, true);
      l.remove(); tip.remove(); over = null;
      done(said ? JSON.stringify(said) : null);
    };
    const swallow = (e) => { e.preventDefault(); e.stopPropagation(); e.stopImmediatePropagation(); };
    // Kept from the page only: WebKit gives no click after a pointerdown that was prevented.
    const hush = (e) => e.stopImmediatePropagation();
    const on = [["mousemove", look], ["mousedown", swallow], ["mouseup", swallow], ["pointerdown", hush], ["pointerup", hush],
      ["click", (e) => { swallow(e); const w = around(document.elementFromPoint(e.clientX, e.clientY) || document.body); if (w) end(w); }],
      ["scroll", () => { if (here) draw(l, marked(here)); }],
      ["keydown", (e) => { if (e.key === "Escape") { swallow(e); end(null); } }]];
    for (const [name, f] of on) addEventListener(name, f, true);
    over = end;
  });

  // ---- The page after this one ------------------------------------------------------------

  const NEXT = /^((go to )?next( page| results?)?|older( posts| entries)?|(load|show|see|view) more.*|more( results| items| posts)?|weiter|nächste( seite)?|suivante?|siguiente|próxima?|successiv[ao]|volgende|अगला|[›»→❯>]{1,2})( [›»→❯>]{1,2})?$/i;
  const dead = (el) => el.disabled || el.getAttribute("aria-disabled") === "true" || /\bdisabled\b/.test(el.className + " " + (el.parentElement ? el.parentElement.className : ""));
  function next(what) {
    const end = marked(what).pop(), low = end ? end.getBoundingClientRect().top : 0;
    const found = all("a,button,[role=button],input[type=submit]").filter((el) => {
      const text = tidy(el.innerText || el.value || ""), said = tidy(el.getAttribute("aria-label") || el.getAttribute("title"));
      if (!(el.rel && /\bnext\b/.test(el.rel)) && !(text && text.length < 40 && NEXT.test(text)) && !(said && said.length < 40 && NEXT.test(said))) return false;
      // "More" above the list is a menu's.
      if (!(el.rel && /\bnext\b/.test(el.rel)) && /more/i.test(text || said) && el.getBoundingClientRect().top < low) return false;
      if (!shown(el) || dead(el) || end && end.contains(el) || el.closest("pre,code,[data-seek-own]")) return false;
      // Another site's "more" isn't this list's next page.
      return !(el.tagName === "A" && el.href && /^https?:/.test(el.href) && new URL(el.href).host !== location.host);
    });
    const worth = (el) => (/\bnext\b/.test(el.rel || "") ? 4 : 0) + (/next/i.test(el.innerText + el.getAttribute("aria-label")) ? 2 : 0) + (el.getBoundingClientRect().top >= low ? 2 : 0);
    return found.sort((a, b) => worth(b) - worth(a))[0] || null;
  }
  // Goes there: "press", "scroll", or "" where the list has no more.
  function advance(what) {
    const el = next(what);
    if (el) {
      if (el.target) el.removeAttribute("target");
      el.scrollIntoView({ block: "center" });
      el.click();
      return "press";
    }
    const last = marked(what).pop();
    if (!last) return "";
    last.scrollIntoView({ block: "end" });
    scrollTo(scrollX, document.documentElement.scrollHeight);
    return "scroll";
  }

  window.__collect = {
    lists: () => JSON.stringify(lists()),
    read: (what) => JSON.stringify(read(what)),
    hasNext: (what) => !!next(what),
    advance, flash, pick,
    stop: () => { if (over) over(null); },
  };
})();
