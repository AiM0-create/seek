// What a filter list can ask for on one site, by name: `site.com##+js(set, ads, false)`.
// Written for Seek after how uBlock Origin documents them, sharing none of its code.
// seek-adblock puts this in front of a site's own calls (S.set("ads", "false")), and the
// helper in the page's process (page-helper) runs both before the page's first script,
// on the sites the lists name and nowhere else.
//
// Each one stands in the place of something the page uses, so: what it doesn't
// match passes through untouched, and when anything here fails the page goes on.
const W = window, D = document;
const { apply, get: read, getPrototypeOf, getOwnPropertyDescriptor, defineProperty } = Reflect;
const text = String, noop = () => {}, later = W.setTimeout.bind(W);
const nativeParse = JSON.parse, nativeJson = JSON.stringify;
const FunctionText = Function.prototype.toString;
const token = Math.random().toString(36).slice(2);
const isObject = v => v !== null && (typeof v === 'object' || typeof v === 'function');

const stop = () => { throw new ReferenceError(token); };
W.addEventListener('error', e => {
  if (e.error instanceof ReferenceError && e.error.message === token || text(e.message).includes(token)) {
    e.preventDefault();
    e.stopImmediatePropagation();
  }
}, true);

const escaped = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
// "" is anything, /x/ a pattern, else words to find; "!" in front turns it round where `not` allows it.
const pattern = (s, flags = '') => {
  const m = /^\/(.+)\/([a-z]*)$/s.exec(s);
  try {
    return m ? new RegExp(m[1], [...new Set(m[2] + flags)].join('')) : new RegExp(escaped(s), flags);
  } catch { return /(?!)/; }
};
const matcher = (s = '', not = false) => {
  if (not && s[0] === '!') { const is = matcher(s.slice(1)); return v => !is(v); }
  if (s === '') return () => true;
  const re = pattern(s);
  return v => { re.lastIndex = 0; return re.test(v); };
};
const delayed = (s = '') => {
  if (s === '' || s === '*') return () => true;
  if (s[0] === '!') { const is = delayed(s.slice(1)); return ms => !is(ms); }
  const [from, to] = s.includes('-') ? s.split('-') : [s, s];
  return ms => (from === '' || ms >= Number(from)) && (to === '' || ms <= Number(to));
};
const said = f => {
  try {
    if (typeof f === 'function') return apply(FunctionText, f, []);
    if (isObject(f) && typeof f.handleEvent === 'function') return apply(FunctionText, f.handleEvent, []);
    return text(f);
  } catch { return ''; }
};
// A page asking what a wrapped native looks like is shown the native.
const natives = new WeakMap();
const wrap = (owner, name, handler) => {
  if (!natives.has(Function.prototype.toString)) {
    const shown = new Proxy(FunctionText, { apply: (f, that, args) => apply(f, natives.get(that) ?? that, args) });
    natives.set(shown, FunctionText);
    defineProperty(Function.prototype, 'toString', { value: shown, writable: true, configurable: true, enumerable: false });
  }
  const was = owner && owner[name];
  if (typeof was !== 'function') return;
  const now = new Proxy(was, typeof handler === 'function' ? { apply: handler } : handler);
  natives.set(now, natives.get(was) ?? was);
  const d = getOwnPropertyDescriptor(owner, name);
  if (!d || d.configurable) defineProperty(owner, name, { value: now, writable: true, configurable: true, enumerable: d ? d.enumerable : true });
  else if (d.writable) owner[name] = now;
};
const extras = list => {
  const o = {};
  for (let i = 0; i + 1 < list.length; i += 2) o[list[i]] = list[i + 1];
  return o;
};

// -- properties ----------------------------------------------------------------
// leaf(owner, name) each time something comes to be at the end of a.b.c, whichever
// of a and b the page makes first, or makes again.
const watched = new WeakMap();
const watch = (owner, name, fn) => {
  let names = watched.get(owner);
  if (!names) watched.set(owner, names = new Map());
  const known = names.get(name);
  if (known) { known.push(fn); return; }
  const d = getOwnPropertyDescriptor(owner, name);
  if (d ? !d.configurable || !('value' in d) : name in owner) return;
  let now = d ? d.value : undefined;
  const fns = [fn];
  names.set(name, fns);
  defineProperty(owner, name, {
    configurable: true, enumerable: d ? d.enumerable : true,
    get: () => now,
    set: v => { now = v; if (isObject(v)) for (const f of fns) try { f(v); } catch { } },
  });
};
const follow = (owner, chain, leaf) => {
  const dot = chain.indexOf('.');
  if (dot < 0) { leaf(owner, chain); return; }
  const name = chain.slice(0, dot), rest = chain.slice(dot + 1);
  if (owner === W && (name === 'window' || name === 'self' || name === 'globalThis')) { follow(W, rest, leaf); return; }
  let now;
  try { now = owner[name]; } catch { return; }
  if (isObject(now)) follow(now, rest, leaf);
  try { watch(owner, name, v => follow(v, rest, leaf)); } catch { }
};
// An accessor over whatever is there, a native's own accessor included.
const over = (owner, name, onRead, onWrite) => {
  let d, at = owner;
  while (at && !(d = getOwnPropertyDescriptor(at, name))) at = getPrototypeOf(at);
  if (d && at === owner && !d.configurable) return;
  let now = d && d.value, own = !d || 'value' in d;
  defineProperty(owner, name, {
    configurable: true, enumerable: d ? d.enumerable : false,
    get() { onRead(); return own ? now : d.get ? apply(d.get, this, []) : undefined; },
    set(v) { onWrite(v); if (own) now = v; else if (d.set) apply(d.set, this, [v]); },
  });
};
const VALUES = {
  "''": '', 'undefined': undefined, 'null': null, 'true': true, 'false': false,
  'yes': 'yes', 'no': 'no', 'on': 'on', 'off': 'off',
};
const MADE = {
  '{}': () => ({}), 'emptyObj': () => ({}), '[]': () => [], 'emptyArr': () => [], 'emptyStr': () => '',
  'noopFunc': () => function () { }, 'trueFunc': () => function () { return true; }, 'falseFunc': () => function () { return false; },
  'throwFunc': () => function () { throw ''; },
  'noopCallbackFunc': () => function () { return function () { }; },
  'noopPromiseResolve': () => function () { return Promise.resolve(new Response()); },
  'noopPromiseReject': () => function () { return Promise.reject(); },
};
// Only what is in the two tables, or a number: a list can't put anything else in a page this way.
const valued = s => Object.hasOwn(VALUES, s) ? [VALUES[s]] : Object.hasOwn(MADE, s) ? [MADE[s]()]
  : /^-?\d{1,5}(\.\d+)?$/.test(s) ? [Number(s)] : null;

// -- JSON ------------------------------------------------------------------------
// a.b, with [] or * for each of them and [-] or {-} for "the one that has the rest".
const reach = (o, path, act) => {
  let done = false;
  const walk = (at, keys) => {
    if (!isObject(at)) return false;
    const [key, ...rest] = keys;
    if (key === '[-]' || key === '{-}') {
      const names = Object.keys(at).reverse();
      let any = false;
      for (const k of names) if (walk2(at[k], rest)) { any = true; if (act) Array.isArray(at) ? at.splice(k, 1) : delete at[k]; }
      return any;
    }
    if (key === '[]' || key === '{}' || key === '*') {
      if (!rest.length) { const names = Object.keys(at); if (act) for (const k of names) delete at[k]; return names.length > 0; }
      let any = false;
      for (const k of Object.keys(at)) if (walk(at[k], rest)) any = true;
      return any;
    }
    if (!Object.hasOwn(at, key)) return false;
    if (rest.length) return walk(at[key], rest);
    if (act) delete at[key];
    return true;
  };
  const walk2 = (at, keys) => !keys.length || reach(at, keys, false);
  try { done = walk(o, typeof path === 'string' ? path.split('.') : path); } catch { }
  return done;
};
const pruner = (paths = '', needed = '') => {
  const cut = paths.split(/ +/).filter(Boolean), need = needed.split(/ +/).filter(Boolean);
  return o => {
    if (!isObject(o) || !cut.length || !need.every(p => reach(o, p, false))) return false;
    let any = false;
    for (const p of cut) if (reach(o, p, true)) any = true;
    return any;
  };
};

// -- requests --------------------------------------------------------------------
// "ads", or "url:ads method:POST": every part has to match.
const requested = (props = '') => {
  if (props === '') return () => false;
  const parts = props.split(/ +(?=!?\w+:[^/]|!?\w+:\/[^/])/).map(p => {
    const m = /^(url|method|mode|credentials|referrer|cache|redirect|integrity|body):(.+)$/s.exec(p);
    return m ? [m[1], matcher(m[2], true)] : ['url', p === '*' ? () => true : matcher(p, true)];
  });
  return about => parts.every(([k, is]) => k in about && is(text(about[k])));
};
const answer = (s = '') => {
  if (s === '' || s === 'emptyStr') return '';
  if (s === 'emptyObj' || s === '{}') return '{}';
  if (s === 'emptyArr' || s === '[]') return '[]';
  if (s === 'true' || s === 'false') return s;
  const m = /^length:(\d{1,5})(?:-(\d{1,5}))?$/.exec(s);
  if (!m) return '';
  const n = Math.min(50000, Number(m[1]) + Math.floor(Math.random() * Math.max(0, Number(m[2] || m[1]) - m[1] + 1)));
  let out = '';
  while (out.length < n) out += Math.random().toString(36).slice(2);
  return out.slice(0, n);
};
const aboutFetch = ([what, init]) => {
  const about = { method: 'GET' };
  if (what instanceof Request) for (const k of ['url', 'method', 'mode', 'credentials', 'referrer', 'cache', 'redirect', 'integrity']) about[k] = what[k];
  else about.url = text(what);
  if (isObject(init)) for (const k of Object.keys(init)) if (typeof init[k] === 'string') about[k] = init[k];
  return about;
};
const opened = new WeakMap(); // an XMLHttpRequest -> what it was opened for
let opening = false;
const seeOpens = () => {
  if (opening) return;
  opening = true;
  wrap(XMLHttpRequest.prototype, 'open', (f, that, args) => {
    try { opened.set(that, { method: text(args[0]), url: text(args[1]) }); } catch { }
    return apply(f, that, args);
  });
};

// -- the page's elements ---------------------------------------------------------
const SETTLED_MS = 10000; // after the page has loaded, before the search for a script to change ends
const eachNew = (fn, stay) => {
  for (const n of D.querySelectorAll('*')) fn(n);
  const see = new MutationObserver(all => { for (const m of all) for (const n of m.addedNodes) fn(n); });
  see.observe(D, { childList: true, subtree: true });
  if (!stay) W.addEventListener('load', () => later(() => see.disconnect(), SETTLED_MS), { once: true });
  return () => see.disconnect();
};
const rewriting = (name, change, options) => {
  const named = /^\/.+\/$/.test(name) ? pattern(name, 'i') : new RegExp(`^${escaped(name)}$`, 'i');
  const only = matcher(options.condition || options.includes), never = options.excludes ? matcher(options.excludes) : () => false;
  let left = Number(options.sedCount) || Infinity;
  const end = eachNew(n => {
    named.lastIndex = 0;
    if (left <= 0 || !named.test(n.nodeName)) return;
    const was = n.textContent;
    if (!was || !only(was) || never(was)) return;
    const now = change(was);
    if (now === was) return;
    n.textContent = now;
    if (--left <= 0 && end) end();
  }, options.stay === '1');
};
const attending = (selector, change, how = '') => {
  const all = () => { try { for (const n of D.querySelectorAll(selector)) change(n); } catch { } };
  const begin = () => {
    all();
    if (!/\bstay\b/.test(how)) return;
    let asked = false;
    new MutationObserver(() => {
      if (asked) return;
      asked = true;
      W.requestAnimationFrame(() => { asked = false; all(); });
    }).observe(D.documentElement || D, { childList: true, subtree: true, attributes: true, attributeFilter: ['class', 'style', 'id'] });
  };
  if (/\bcomplete\b/.test(how) && D.readyState !== 'complete') W.addEventListener('load', begin, { once: true });
  else if (D.readyState === 'loading') { if (/\basap\b/.test(how)) all(); D.addEventListener('DOMContentLoaded', begin, { once: true }); }
  else begin();
};

const timer = (name, needle = '', delay = '') => {
  if (needle === '' && delay === '') return;
  const is = matcher(needle, true), when = delayed(delay);
  wrap(W, name, (f, that, args) => {
    if (is(said(args[0])) && when(Number(args[1]) || 0)) args[0] = noop;
    return apply(f, that, args);
  });
};
const faster = (name, needle = '', delay = '', boost = '') => {
  const is = matcher(needle), when = delay === '*' ? () => true : delayed(delay || '1000');
  const by = Math.min(50, Math.max(0.001, Number(boost) || 0.05));
  wrap(W, name, (f, that, args) => {
    if (when(Number(args[1]) || 0) && is(said(args[0]))) args[1] = (Number(args[1]) || 0) * by;
    return apply(f, that, args);
  });
};

const S = {
  set(chain, value, ...more) {
    const { runAt } = extras(more);
    if (runAt && D.readyState === 'loading') { D.addEventListener('DOMContentLoaded', () => run('set', chain, value), { once: true }); return; }
    const v = valued(value ?? '');
    if (!v || !chain) return;
    let is = v[0], given = false; // given up: the page wants something else there
    const other = now => now !== undefined && now !== null && is !== undefined && is !== null && typeof now !== typeof is;
    follow(W, chain, (owner, name) => {
      const d = getOwnPropertyDescriptor(owner, name);
      let now;
      try { now = owner[name]; } catch { }
      if (other(now)) return;
      if (d && !d.configurable) { if (d.writable) owner[name] = is; return; }
      defineProperty(owner, name, {
        configurable: true, enumerable: d ? d.enumerable : false,
        get: () => is,
        set: n => { if (!given && other(n)) given = true; if (given) is = n; },
      });
    });
  },
  // Whoever reads it (or writes it) goes no further.
  aopr(chain) {
    follow(W, chain, (owner, name) => {
      const d = getOwnPropertyDescriptor(owner, name);
      if (d && !d.configurable) return;
      defineProperty(owner, name, { configurable: true, get: stop, set: noop });
    });
  },
  aopw(chain) { follow(W, chain, (owner, name) => over(owner, name, noop, stop)); },
  // The script that is running, if it is the one meant.
  acs(chain, needle = '', source = '') {
    const is = matcher(needle), from = matcher(source), own = D.currentScript;
    const words = s => {
      if (s.textContent.trim()) return s.textContent;
      const m = /^data:[^,]*?(;base64)?,(.*)$/s.exec(s.src);
      try { return m ? m[1] ? W.atob(m[2]) : decodeURIComponent(m[2]) : ''; } catch { return ''; }
    };
    let asking = false; // reading the script may itself read what is watched
    const check = () => {
      if (asking) return;
      let hit = false;
      asking = true;
      try {
        const s = D.currentScript;
        hit = s instanceof HTMLScriptElement && s !== own && (source === '' || from(s.src)) && is(words(s));
      } finally { asking = false; }
      if (hit) stop();
    };
    follow(W, chain, (owner, name) => over(owner, name, check, check));
  },
  aost(chain, needle = '') {
    if (needle === '') return;
    const is = matcher(needle);
    let asking = false;
    const check = () => {
      if (asking) return;
      let hit = false;
      asking = true;
      try {
        const here = location.href.replace(/#.*$/, '');
        const lines = text(new Error(token).stack).split('\n').slice(2).map(l => l.replaceAll(here, 'inlineScript'));
        hit = is(lines.join('\t'));
      } finally { asking = false; }
      if (hit) stop();
    };
    follow(W, chain, (owner, name) => over(owner, name, check, noop));
  },

  nowoif(first = '', second = '', third = '') {
    let needle = first, wait = second, turned = false;
    if (first === '0' || first === '1') { turned = first === '0'; needle = second; wait = third; }
    const is = matcher(needle, true);
    wrap(W, 'open', (f, that, args) => {
      if (is(args.map(a => said(a)).join(' ')) === turned) return apply(f, that, args);
      const seconds = parseInt(wait, 10);
      if (!(seconds > 0)) return null;
      const frame = D.createElement('iframe'); // a window to look at, that is none
      frame.style.setProperty('display', 'none', 'important');
      (D.body || D.documentElement).append(frame);
      later(() => frame.remove(), Math.min(seconds, 60) * 1000);
      return frame.contentWindow;
    });
  },
  nostif(needle, delay) { timer('setTimeout', needle, delay); },
  nosiif(needle, delay) { timer('setInterval', needle, delay); },
  'nano-stb'(needle, delay, boost) { faster('setTimeout', needle, delay, boost); },
  'nano-sib'(needle, delay, boost) { faster('setInterval', needle, delay, boost); },
  aeld(type = '', needle = '', ...more) {
    if (type === '' && needle === '') return;
    const kind = matcher(type), is = matcher(needle), { elements } = extras(more);
    const on = that => {
      if (!elements) return true;
      if (elements === 'window') return that === W;
      if (elements === 'document') return that === D;
      try { return that instanceof Element && that.matches(elements); } catch { return false; }
    };
    wrap(EventTarget.prototype, 'addEventListener', (f, that, args) => {
      if (kind(text(args[0])) && is(said(args[1])) && on(that ?? W)) return undefined;
      return apply(f, that, args);
    });
  },
  noeval() { wrap(W, 'eval', () => undefined); },
  'noeval-if'(needle = '') {
    if (needle === '') return;
    const is = matcher(needle);
    wrap(W, 'eval', (f, that, args) => is(text(args[0])) ? undefined : apply(f, that, args));
  },

  'no-fetch-if'(props = '', body = '', type = '') {
    const is = requested(props), kind = /\b(opaque|cors|basic)\b/.exec(type);
    wrap(W, 'fetch', (f, that, args) => {
      let about;
      try { about = aboutFetch(args); if (!is(about)) about = null; } catch { about = null; }
      if (!about) return apply(f, that, args);
      const r = new Response(answer(body), { status: 200, statusText: 'OK' });
      defineProperty(r, 'url', { value: new URL(about.url, location.href).href });
      if (kind) defineProperty(r, 'type', { value: kind[1] });
      return Promise.resolve(r);
    });
  },
  'no-xhr-if'(props = '', body = '') {
    const is = requested(props);
    seeOpens();
    wrap(XMLHttpRequest.prototype, 'send', (f, that, args) => {
      const about = opened.get(that);
      if (!about || !is(about)) return apply(f, that, args);
      const words = answer(body);
      let made = words;
      if (that.responseType === 'json') try { made = nativeParse(words); } catch { made = null; }
      else if (that.responseType === 'arraybuffer') made = new TextEncoder().encode(words).buffer;
      else if (that.responseType === 'blob') made = new Blob([words]);
      else if (that.responseType === 'document') made = new DOMParser().parseFromString(words, 'text/html');
      const now = { readyState: 4, status: 200, statusText: 'OK', response: made, responseURL: new URL(about.url, location.href).href };
      if (that.responseType === '' || that.responseType === 'text') now.responseText = words;
      later(() => {
        for (const k of Object.keys(now)) defineProperty(that, k, { value: now[k], configurable: true });
        that.dispatchEvent(new Event('readystatechange'));
        for (const e of ['load', 'loadend']) that.dispatchEvent(new ProgressEvent(e, { loaded: words.length }));
      }, 1);
    });
  },

  'json-prune'(paths = '', needed = '') {
    if (paths === '') return;
    const prune = pruner(paths, needed);
    wrap(JSON, 'parse', (f, that, args) => {
      const o = apply(f, that, args);
      try { prune(o); } catch { }
      return o;
    });
    wrap(Response.prototype, 'json', (f, that, args) => apply(f, that, args).then(o => {
      try { prune(o); } catch { }
      return o;
    }));
  },
  'json-prune-fetch-response'(paths = '', needed = '', ...more) {
    const prune = pruner(paths, needed), { propsToMatch } = extras(more);
    const is = propsToMatch ? requested(propsToMatch) : () => true;
    wrap(W, 'fetch', (f, that, args) => {
      const going = apply(f, that, args);
      let meant = false;
      try { meant = is(aboutFetch(args)); } catch { }
      if (!meant) return going;
      return going.then(r => r.clone().json().then(o => {
        if (!prune(o)) return r;
        const now = new Response(nativeJson(o), { status: r.status, statusText: r.statusText, headers: r.headers });
        for (const k of ['url', 'type', 'redirected']) defineProperty(now, k, { value: r[k] });
        return now;
      }).catch(() => r));
    });
  },
  'json-prune-xhr-response'(paths = '', needed = '', ...more) {
    const prune = pruner(paths, needed), { propsToMatch } = extras(more);
    const is = propsToMatch ? requested(propsToMatch) : () => true;
    const kept = new WeakMap(); // a request -> [what came, what is said to have come]
    seeOpens();
    for (const name of ['response', 'responseText']) {
      const d = getOwnPropertyDescriptor(XMLHttpRequest.prototype, name);
      if (!d || !d.get || !d.configurable) continue;
      defineProperty(XMLHttpRequest.prototype, name, {
        ...d,
        get() {
          const came = apply(d.get, this, []);
          try {
            const about = opened.get(this);
            if (this.readyState !== 4 || !came || !about || !is(about)) return came;
            const before = kept.get(this);
            if (before && before[0] === came) return before[1];
            let now = came;
            if (typeof came === 'string') { const o = nativeParse(came); if (prune(o)) now = nativeJson(o); }
            else if (this.responseType === 'json') prune(came);
            kept.set(this, [came, now]);
            return now;
          } catch { return came; }
        },
      });
    }
  },

  // A script's words, changed or gone before it runs.
  rmnt(name = '', needle = '', ...more) {
    if (name === '' || needle === '') return;
    const is = matcher(needle);
    rewriting(name, was => is(was) ? '' : was, extras(more));
  },
  rpnt(name = '', needle = '', by = '', ...more) {
    if (name === '' || needle === '') return;
    const re = pattern(needle), literal = !/^\/.+\/[a-z]*$/s.test(needle);
    rewriting(name, was => { re.lastIndex = 0; return literal ? was.replace(re, () => by) : was.replace(re, by); }, extras(more));
  },
  ra(names = '', selector = '', how = '') {
    const all = names.split(/\s*\|\s*/).filter(Boolean);
    if (!all.length) return;
    attending(selector || all.map(n => `[${CSS.escape(n)}]`).join(','), n => { for (const a of all) if (n.hasAttribute(a)) n.removeAttribute(a); }, how);
  },
  rc(names = '', selector = '', how = '') {
    const all = names.split(/\s*\|\s*/).filter(Boolean);
    if (!all.length) return;
    attending(selector || all.map(n => `.${CSS.escape(n)}`).join(','), n => { for (const c of all) if (n.classList.contains(c)) n.classList.remove(c); }, how);
  },
  nowebrtc() {
    for (const name of ['RTCPeerConnection', 'webkitRTCPeerConnection']) {
      if (!(name in W)) continue;
      const none = function () { };
      none.prototype = {
        close: noop, createDataChannel: () => ({ close: noop, send: noop }), createOffer: () => Promise.reject(), addEventListener: noop,
        setLocalDescription: () => Promise.resolve(), setRemoteDescription: () => Promise.resolve(), toString: () => '[object RTCPeerConnection]',
      };
      W[name] = none;
    }
  },
  'popads-dummy'() {
    const quiet = Object.freeze({});
    for (const name of ['PopAds', 'popns']) defineProperty(W, name, { value: quiet });
  },
};
const run = (name, ...args) => { try { S[name](...args); } catch { } };
