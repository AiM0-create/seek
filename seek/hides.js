// Hides what the filter lists hide on every site. They name some 28,000 classes
// and ids; WebKit given them all weighs every one in every page and frame, a
// tenth of a second each time. So, as Brave does it: the classes and ids that
// are in the page are looked up as they come, and only their rules are added.
// `look` is page-helper's: names, one on each line -> selectors, the same way.
// It runs apart from the page's own scripts, and before the page is drawn.
const not = look("/").trim();
if (!not || !new RegExp(not, "i").test(location.href)) {
  const seen = new Set(), texts = new Set();
  let fresh = [], sheet = null;
  const name = (n) => {
    if (n.length < 200 && !seen.has(n)) { seen.add(n); fresh.push(n); }
  };
  const meet = (el) => {
    const id = el.getAttribute("id"), all = el.getAttribute("class");
    if (id && !/\s/.test(id)) name("#" + id);
    if (all && !texts.has(all)) {
      if (texts.size > 5000) texts.clear();
      texts.add(all);
      for (const c of all.split(/\s+/)) if (c) name("." + c);
    }
  };
  const wear = () => {
    if (sheet && !document.adoptedStyleSheets.includes(sheet)) document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
  };
  const hide = () => {
    if (fresh.length) {
      const found = look(fresh.join("\n"));
      fresh = [];
      if (found) {
        sheet ||= new CSSStyleSheet();
        for (const s of found.trim().split("\n")) {
          // The :not() is true of everything; it outweighs the page's own rules.
          try { sheet.insertRule(`${s}:not(#_#_#_) { display: none !important; }`); } catch (e) {}
        }
      }
    }
    wear(); // a page that sets its own sheets takes this one off
  };
  new MutationObserver((records) => {
    for (const r of records) {
      if (r.type === "attributes") meet(r.target);
      else for (const el of r.addedNodes) {
        if (el.nodeType !== 1) continue;
        meet(el);
        if (el.firstElementChild) for (const e of el.querySelectorAll("[id],[class]")) meet(e);
      }
    }
    hide();
  }).observe(document, { childList: true, subtree: true, attributes: true, attributeFilter: ["id", "class"] });
  for (const e of document.querySelectorAll("[id],[class]")) meet(e);
  hide();
}
