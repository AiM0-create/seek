// Sign-in forms, from Search (Forms.swift; MIT, Copyright (c) 2026 Office
// Commun): which boxes are a sign-in's, what was typed into them as they are
// sent, and putting a kept account in. passwords.py decides the rest. It runs
// in Seek's own script world, in the page itself and not in the frames inside
// it; a page can't reach it or call it.
(function () {
  if (window.__seekForms) return;
  function post(msg) {
    msg.type = 'forms';
    msg.token = window.__seekToken;
    window.webkit.messageHandlers.seek.postMessage(JSON.stringify(msg));
  }
  function formOf(el) { return el.form || (el.closest && el.closest('form')) || null; }
  // A password box, or a text box that says it takes the password (a
  // page that draws its own dots, or a "show password" left on).
  function passwordBox(el) {
    if (!el || el.tagName !== 'INPUT') return false;
    var kind = (el.type || '').toLowerCase();
    return kind === 'password' || (kind === 'text' && /(^|\s)current-password(\s|$)/i.test(el.getAttribute('autocomplete') || ''));
  }
  // A password box a password can be put in: a text box only while it
  // draws dots over what is typed (-webkit-text-security), so a fill
  // never shows the password in clear text.
  function maskedBox(el) {
    if (!passwordBox(el)) return false;
    if ((el.type || '').toLowerCase() === 'password') return true;
    try {
      var s = getComputedStyle(el);
      var mask = s.webkitTextSecurity || s.getPropertyValue('-webkit-text-security') || 'none';
      return mask !== 'none';
    } catch (e) { return false; }
  }
  // A box there to see and type in, asked of the boxes a sign-in could
  // be filled into: a few pixels each way at least, not faded to
  // nothing, hidden or clipped away, and somewhere on the page rather
  // than far off past its edges. A box kept out of sight ahead of the
  // real one, to catch robots or a password, is passed over.
  function shown(el) {
    var r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return false;
    var doc = document.documentElement, x = window.scrollX, y = window.scrollY;
    if (r.right + x <= 0 || r.bottom + y <= 0
        || r.left + x >= Math.max(doc.scrollWidth, doc.clientWidth)
        || r.top + y >= Math.max(doc.scrollHeight, doc.clientHeight)) return false;
    try {
      if (el.checkVisibility && !el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) return false;
    } catch (e) {}
    for (var up = el, i = 0; up && up.nodeType === 1 && i < 12; up = up.parentElement || (up.getRootNode && up.getRootNode().host), i++) {
      var s = getComputedStyle(up);
      if (!(parseFloat(s.opacity) > 0)) return false;
      if (up === el && s.visibility !== 'visible') return false;
      if (/inset\(\s*(50|100)%|circle\(\s*0|polygon\(\s*0(px)?\s+0(px)?\s*\)/.test(s.clipPath || '')) return false;
      var clip = /^rect\((.*)\)$/.exec(s.clip || '');
      if (clip && (s.position === 'absolute' || s.position === 'fixed')) {
        var edge = clip[1].split(/[\s,]+/).map(parseFloat);
        if (edge.length === 4 && edge.every(isFinite) && (edge[1] - edge[3] < 4 || edge[2] - edge[0] < 4)) return false;
      }
      if (up !== el && (s.overflowX !== 'visible' || s.overflowY !== 'visible')) {
        var b = up.getBoundingClientRect();
        if (b.width < 4 || b.height < 4) return false;
      }
    }
    return true;
  }
  var passwordBoxes = 'input[type="password"], input[autocomplete~="current-password" i]';
  // The box the caret is in, inside open shadow roots too: from out
  // here, the active element is only their host.
  function active() {
    var a = document.activeElement;
    for (var i = 0; a && a.shadowRoot && a.shadowRoot.activeElement && i < 32; i++) a = a.shadowRoot.activeElement;
    return a;
  }
  // Every box on the page in its order, those in open shadow roots
  // where their host is: web components (a design system's inputs,
  // a sign-in widget) keep theirs there. Only looked through for a box
  // in a shadow root.
  function deepInputs() {
    var out = [];
    (function walk(root, depth) {
      var all = root.querySelectorAll('*');
      for (var i = 0; i < all.length; i++) {
        if (all[i].tagName === 'INPUT') out.push(all[i]);
        if (all[i].shadowRoot && depth < 8) walk(all[i].shadowRoot, depth + 1);
      }
    })(document, 0);
    return out;
  }
  // Password boxes something typed or filled into: a keystroke, a
  // paste, a password manager or Seek's own fill all say so with an
  // input or a change. Only their passwords are offered a place in the
  // keychain. A box the page filled by itself — a masked key or secret
  // shown on a dashboard — never is, whatever button is pressed near it.
  var touched = new WeakSet(), lastTyped = null;
  function touch(box) { try { if (box) { touched.add(box); lastTyped = box; } } catch (e) {} }
  // The box itself, inside an open shadow root too: the event's target
  // is only its host from out here. The path is asked for only then:
  // made for every input event, it cost a page's own work (Speedometer).
  // A target with no open shadow root is the path's first step anyway.
  function boxOf(e) {
    var t = e.target;
    if (!t || !t.shadowRoot || !e.composedPath) return t;
    return e.composedPath()[0] || t;
  }
  ['input', 'change'].forEach(function (kind) {
    document.addEventListener(kind, function (e) {
      var box = boxOf(e);
      if (passwordBox(box)) { touch(box); watchSwaps(); }
    }, true);
  });
  // A "show password" that swaps the box for a new one holding the
  // same value: the new one is as secret as the one it replaced.
  //
  // Watched only once a password was typed: watching every change to every
  // page costs its own work dearly.
  var swaps = null;
  function watchSwaps() {
    if (swaps) return;
    try {
    swaps = new MutationObserver(function (changes) {
      var gone = [], came = [];
      function inputs(node, into) {
        if (!node || node.nodeType !== 1) return;
        if (node.tagName === 'INPUT' || node.tagName === 'TEXTAREA') into.push(node);
        if (node.querySelectorAll) Array.prototype.push.apply(into, node.querySelectorAll('input, textarea'));
      }
      changes.forEach(function (c) {
        Array.prototype.forEach.call(c.removedNodes, function (n) { inputs(n, gone); });
        Array.prototype.forEach.call(c.addedNodes, function (n) { inputs(n, came); });
      });
      var typed = gone.filter(function (b) { return touched.has(b) && b.value; }).map(function (b) { return b.value; });
      if (typed.length) came.forEach(function (b) { if (typed.indexOf(b.value) >= 0) touch(b); });
    });
    swaps.observe(document, { childList: true, subtree: true });
    } catch (err) {}
  }

  // The password box, and the last box before it that could hold a name.
  // `near`, the box the caret is in: the password box it is, or the
  // first after it in its form, or else on the page. Without it, or
  // with nothing to go by, the first password box to see on the page —
  // which on a page with a sign-up form above the sign-in, or a box
  // kept out of sight ahead of the real one, is not the sign-in's.
  function pair(near) {
    var root = near && near.getRootNode ? near.getRootNode() : document;
    var shadowed = root !== document && root.nodeType === 11;
    function seenBox(b) { return maskedBox(b) && shown(b); }
    var boxes = Array.prototype.filter.call((shadowed ? root : document).querySelectorAll(passwordBoxes), seenBox);
    if (shadowed && !boxes.length) boxes = deepInputs().filter(seenBox);
    if (!boxes.length) return null;
    var pass = boxes[0];
    if (near && boxes.indexOf(near) >= 0) {
      pass = near;
    } else if (near && near.tagName === 'INPUT') {
      var form = formOf(near);
      var mine = form ? boxes.filter(function (b) { return formOf(b) === form; }) : boxes;
      var after = mine.filter(function (b) { return near.compareDocumentPosition(b) === Node.DOCUMENT_POSITION_FOLLOWING; });
      if (after.length) pass = after[0];
      else if (form && mine.length) pass = mine[0];
    }
    return { user: nameBefore(pass), pass: pass };
  }
  // The last box before a password box that could hold the name.
  function nameBefore(pass) {
    var scope = formOf(pass);
    var all = scope ? scope.querySelectorAll('input')
      : pass.getRootNode() === document ? document.querySelectorAll('input') : deepInputs();
    var user = null, blind = blanket(pass);
    for (var i = 0; i < all.length; i++) {
      if (all[i] === pass) break;
      if (couldBeName(all[i], !scope, blind)) user = all[i];
    }
    return user;
  }
  // The password box last typed or filled into, as a sign-in sends it,
  // with its name: still a password box, or one the page's "show
  // password" eye has turned into a text box just before the button
  // that sends it (the same element, type="text", or a new one holding
  // the same value: see the swap watch above). pair() looks for dots
  // only, so a sign-in sent with its password showing was never offered
  // a place in the keychain at all. Null unless it is still on the page
  // and holds something.
  function typedPair() {
    var box = lastTyped;
    if (!box || !box.isConnected || !box.value || !touched.has(box)) return null;
    if (maskedBox(box) && shown(box)) return pair(box);
    return { user: nameBefore(box), pass: box };
  }
  // Whether the sign-in is still on the page to see: a password box with
  // dots, or the one typed in still showing its password in clear. A
  // sign-in refused in place with its password showing is still a
  // sign-in, not one that took.
  function present() {
    if (pair()) return true;
    var box = lastTyped;
    return !!(box && box.isConnected && touched.has(box) && !maskedBox(box) && shown(box));
  }
  // A box a sign-in's name could be in: one to type text, an address
  // or a phone number into, that is there to see and to type in. Not a
  // list's picker, a page size, a search or a code: a dashboard's
  // "40 items" was offered as the name. One marked autocomplete=
  // "username" or "email" is, even hidden or read-only, as the name a
  // password step keeps out of sight for password managers. With no
  // form around the password, any box on the page comes before it, so
  // only one that says it takes a name counts. `blind`: the page marks
  // every box new-password (blanket, below), so a name box saying so
  // counts, form or not.
  function couldBeName(el, loose, blind) {
    var kind = (el.type || 'text').toLowerCase();
    if (kind !== 'text' && kind !== 'email' && kind !== 'tel') return false;
    if (passwordBox(el)) return false;
    if (vouched(el) && !elsewhere(el)) return true;
    if (el.disabled || el.readOnly || el.getAttribute('aria-hidden') === 'true') return false;
    if (!shown(el)) return false;
    var off = !!blind && sayNothing(el);
    return !aside(el) && !elsewhere(el, off) && (off || !loose || claimsName(el));
  }
  // A page that turns password managers off by marking every box
  // autocomplete="new-password", the box for the name too: an app
  // framework's sign-in (an airline crew portal's, idea 1169) with no
  // form, no names and a placeholder alone. A box to type a name in that
  // says new-password, and is not a password shown in clear, says
  // nothing; nor then does the one password box after it, the only one
  // in its form (or on the page): a sign-up asks for the name with its
  // own hint and, often, for the password twice.
  function sayNothing(el) {
    if (!el || el.tagName !== 'INPUT' || passwordBox(el) || el.disabled || el.readOnly) return false;
    var kind = (el.type || 'text').toLowerCase();
    if (kind !== 'text' && kind !== 'email' && kind !== 'tel') return false;
    return tokens(el).indexOf('new-password') >= 0
      && !/pass|pwd|mot de passe|contrase|kennwort|wachtwoord|senha|parol/.test(words(el));
  }
  function blanket(pass) {
    if (!pass || tokens(pass).indexOf('new-password') < 0) return false;
    var within = formOf(pass) || (pass.getRootNode ? pass.getRootNode() : document);
    var boxes = Array.prototype.filter.call(within.querySelectorAll(passwordBoxes), function (b) { return maskedBox(b) && shown(b); });
    if (boxes.length !== 1 || boxes[0] !== pass) return false;
    var all = within.querySelectorAll('input');
    for (var i = 0; i < all.length && all[i] !== pass; i++) {
      if (sayNothing(all[i]) && shown(all[i])) return true;
    }
    return false;
  }

  // Which boxes a saved account is offered in. Strict on purpose, as
  // Safari's and Chrome's are: an account list under a project's name
  // or a message is noise, and a pick there types a login into a page
  // that never asked for one (#631).
  //
  // A password box, unless it is for a new password. A name box beside
  // a password, in its form or saying it is one. Or, with no password
  // box in sight — impots.gouv.fr, Google, Microsoft, Okta, which ask
  // for the name first — a box that says it takes a name, an address
  // or a phone number, alone in its form or nearly, and never one for
  // a search, a code, a title, a message or a checkout. Its page then
  // has to look like a sign-in's (its address, its form's, a button
  // labelled Next or Sign in) for the site's other hosts' accounts to
  // come; otherwise only accounts kept for this very host do (wide:
  // false).
  function texty(el) {
    if (!el || (el.tagName || '').toLowerCase() !== 'input' || el.disabled || el.readOnly) return false;
    var kind = (el.type || 'text').toLowerCase();
    if (['text', 'email', 'tel', 'number'].indexOf(kind) < 0) return false;
    var r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }
  function tokens(el) {
    return (el.getAttribute('autocomplete') || '').toLowerCase().split(/\s+/).filter(Boolean);
  }
  // autocomplete says it is something else: a person's name, an
  // organisation, an address, a card, a code, a delivery's email.
  var foreign = /^(name|honorific-prefix|given-name|additional-name|family-name|honorific-suffix|nickname|organization|organization-title|one-time-code|new-password|street-address|postal-code|country|country-name|bday(-.*)?|sex|url|photo|language|impp|transaction-.*|cc-.*|address-.*|shipping|billing)$/;
  // `blind`: new-password, from a page marking every box so (blanket), is no sign.
  function elsewhere(el, blind) {
    return tokens(el).some(function (t) { return !(blind && t === 'new-password') && foreign.test(t); });
  }
  function vouched(el) {
    return tokens(el).some(function (t) { return /^(username|email|webauthn)$/.test(t); });
  }
  function labels(el) {
    var out = [];
    try { (el.labels || []).forEach(function (l) { out.push(l.textContent || ''); }); } catch (e) {}
    var by = el.getAttribute('aria-labelledby');
    if (by) by.split(/\s+/).forEach(function (id) {
      var l = document.getElementById(id);
      if (l) out.push(l.textContent || '');
    });
    return out.join(' ').slice(0, 200);
  }
  function words(el) {
    return [el.name, el.id, el.getAttribute('aria-label'), el.getAttribute('placeholder'), labels(el)]
      .join(' ').toLowerCase();
  }
  function aside(el) {
    if (/^(q|to|cc|bcc|subject)$/.test(((el.name || '') + '').toLowerCase()) || /^(q|to|cc|bcc|subject)$/.test((el.id || '').toLowerCase())) return true;
    if (/(^|[\s_\-\[])title($|[\s_\-\]])|query|search|recherche|suche|buscar|otp|otc|one-time|captcha|code|coupon|promo|voucher|gift|recipient|destinataire|comment|message|description|project|projet/.test(words(el))) return true;
    return !!(el.closest && el.closest('[role="search"], [role="combobox"] input, form[role="search"]'))
      || (el.getAttribute('role') || '') === 'combobox' && !vouched(el);
  }
  // What a box says it takes: a name to sign in with, in a few languages.
  var who = /user|login|log-in|logon|e-?mail|courriel|correo|identifi|account|compte|cuenta|konto|phone|mobile|portable|t[e\u00e9]l[e\u00e9]phone|benutzer|nutzer|anmelde|usuario|utente|utilizador|gebruiker|nom d.utilisateur|fiscal|(^|[\s_\-])spi($|[\s_\-])/;
  function claimsName(el) {
    return vouched(el) || (el.type || '').toLowerCase() === 'email' || who.test(words(el)) || who.test(caption(el));
  }
  // What is written just above or before a box that has no <label>, no
  // name and no placeholder, as an app's boxes are drawn (a div saying
  // "Email" over a bare input, idea 1031): the element before it, or
  // before its wrapper, when that is a few words with no box of its own.
  function caption(el) {
    var up = el;
    for (var i = 0; up && i < 3; i++, up = up.parentElement) {
      var before = up.previousElementSibling;
      if (!before) continue;
      if (before.matches('input, select, textarea, button') || before.querySelector('input, select, textarea, button')) return '';
      var said = (before.textContent || '').replace(/\s+/g, ' ').trim();
      return said.length <= 40 ? said.toLowerCase() : '';
    }
    return '';
  }
  // A form, or a page, that is clearly about something else.
  var otherForm = /project|projet|title|titre|descri|comment|message|compose|reply|(?<!e-?mail[\s_\-]?)address|adresse|coupon|promo|newsletter|subscri|abonn|checkout|cart|basket|panier|shipping|billing|payment|paiement|search|contact|feedback|survey|invite|share/;
  var otherPage = /checkout|\/cart|basket|panier|commande|payment|paiement|newsletter|subscribe|abonnement/;
  function about(scope) {
    if (!scope || scope === document || !scope.getAttribute) return '';
    return [scope.id, scope.getAttribute('name'), scope.getAttribute('class'), scope.getAttribute('aria-label'),
      scope.getAttribute('action')].join(' ').toLowerCase();
  }
  // The page looks like a sign-in: its address or its form's says so,
  // or a button near the box is a sign-in's.
  var signInPath = /log-?in|log-?on|sign-?in|sign_in|signon|auth(?!or)|account|identif|connexion|connect|session|sso|saml|idp/;
  var signInHost = /^(login|signin|auth|accounts?|sso|id|idp|identity|connexion|connect|secure|compte)\./;
  var signInButton = /^(next|continue|continuer|suivant|sign ?in|log ?in|login|log on|se connecter|connexion|me connecter|s.identifier|weiter|anmelden|einloggen|siguiente|continuar|iniciar sesi[o\u00f3]n|entrar|acceder|avanti|accedi|volgende|inloggen|doorgaan|dalej|zaloguj)(\s|$)/;
  function looksLikeSignIn(el, scope) {
    if (signInHost.test(location.hostname) || signInPath.test(location.pathname.toLowerCase())) return true;
    var action = scope && scope.getAttribute ? scope.getAttribute('action') : '';
    if (action) {
      try { if (signInPath.test(new URL(action, location.href).pathname.toLowerCase())) return true; } catch (e) {}
    }
    // The nearest buttons: the form's, or those of the few boxes around
    // the field when there is no form (Google's Next is outside it).
    var near = el;
    for (var up = 0; near && up < 5; up++, near = near.parentElement) {
      var buttons = near.querySelectorAll('button, input[type="submit"], [role="button"]');
      for (var i = 0; i < buttons.length && i < 20; i++) {
        var b = buttons[i];
        var said = ((b.tagName || '').toLowerCase() === 'input' ? b.value : b.textContent) || b.getAttribute('aria-label') || '';
        said = said.replace(/[^\p{L}\s']/gu, ' ').replace(/\s+/g, ' ').trim().toLowerCase();
        if (said.length <= 40 && signInButton.test(said)) return true;
      }
      if (near === scope) break;
    }
    return false;
  }
  // The name box of a sign-in that asks for the password on the next
  // page: "wide", "exact" (only this host's accounts), or nothing.
  function firstStep(el) {
    // What the box says of itself first: texty measures it, which lays
    // the page out, and most boxes never claim a name (each focus runs this).
    if (!el || (el.tagName || '').toLowerCase() !== 'input' || elsewhere(el) || !claimsName(el) || aside(el) || !texty(el)) return null;
    var scope = el.form || (el.closest && el.closest('form')) || document;
    if (otherForm.test(about(scope)) || otherPage.test(location.pathname.toLowerCase())) return null;
    var all = scope.querySelectorAll('input'), others = 0;
    for (var i = 0; i < all.length; i++) {
      if (all[i] !== el && texty(all[i]) && !aside(all[i])) others++;
    }
    if (others > (vouched(el) ? 1 : 0)) return null;
    if (!vouched(el) && !scope.querySelector('button, input[type="submit"], input[type="image"], [role="button"]')) return null;
    return looksLikeSignIn(el, scope) ? 'wide' : 'exact';
  }
  function nameBox(el) { return !!firstStep(el); }
  function newPassword(el) { return tokens(el).indexOf('new-password') >= 0 && !blanket(el); }
  // The boxes a new password goes into, when the caret is in the first of
  // them: one marked new-password, or two where the second says to repeat it.
  // Only empty ones of an encrypted page, and never the one for the password
  // in use now. `maker` checks a password against the site's own pattern.
  var MADE = 20;  // passwords.strong's length
  var again = /confirm|repeat|retype|re-?enter|re-?type|again|verif|bevestig|wiederhol|best[\u00e4a]tig|r[\u00e9e]p[\u00e9e]t|repet|ripeti|conferma|(password|pwd|pass)_?-?2$/;
  function empty(b) {
    return !b.value && !b.disabled && !b.readOnly && shown(b) && b.minLength <= MADE
      && (b.maxLength < 0 || b.maxLength >= MADE) && !b.getAttribute('passwordrules');
  }
  function fresh(el) {
    if (!window.isSecureContext || !el || el.type !== 'password' || tokens(el).indexOf('current-password') >= 0) return null;
    var form = formOf(el);
    var all = Array.prototype.filter.call((form || el.getRootNode()).querySelectorAll('input[type="password"]'), shown);
    var boxes = all.slice(all.indexOf(el));
    if (boxes[0] !== el || boxes.length > 2 || !boxes.every(empty)) return null;
    if (form && /^http:/i.test(form.action || '') && !/^http:/.test(location.protocol)) return null;
    var twice = boxes.length === 2 && again.test(words(boxes[1])) && !again.test(words(el));
    if (boxes.length === 2 && !twice && !newPassword(boxes[1])) return null;
    return newPassword(el) || twice ? boxes : null;
  }
  // What a box the caret is in is offered: null for nothing.
  function judge(el) {
    if (!el || (el.tagName || '').toLowerCase() !== 'input') return null;
    var both = pair(el);
    if (both) {
      if (el === both.pass) {
        var made = !!fresh(el), only = newPassword(el);
        return only && !made ? null : { name: false, wide: true, fresh: made, only: only };
      }
      if (el !== both.user || newPassword(both.pass)) return null;
      var off = sayNothing(el) && blanket(both.pass);
      if (aside(el) || elsewhere(el, off)) return null;
      var together = !!el.form && el.form === both.pass.form;
      return together || off || claimsName(el) ? { name: false, wide: true } : null;
    }
    var step = firstStep(el);
    return step ? { name: true, wide: step === 'wide' } : null;
  }
  // The name box of a first step, if this page is one: the box the
  // caret is in, or else the one box on the page that is. A page with
  // more than a handful of boxes to type in is not a first step.
  function named() {
    if (pair()) return null;
    var el = active();
    if (nameBox(el)) return el;
    var all = document.querySelectorAll('input'), seen = [];
    for (var i = 0; i < all.length; i++) {
      if (texty(all[i]) && !aside(all[i])) seen.push(all[i]);
      if (seen.length > 6) return null;
    }
    for (var j = 0; j < seen.length; j++) { if (nameBox(seen[j])) return seen[j]; }
    return null;
  }

  function put(box, value) {
    // Assigning to .value behind a framework's back leaves a sign-in button
    // that stays grey: the box's own setter, and the events typing makes.
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(box, value);
    box.dispatchEvent(new Event('input', { bubbles: true }));
    box.dispatchEvent(new Event('change', { bubbles: true }));
  }

  // ---- a sign-in going out ------------------------------------------------------

  // What the boxes held as the button was pressed, for a page whose own click
  // handler takes the form away before offer() looks.
  var offered = 0, early = null;
  function sentPair() {
    var both = pair();
    if (lastTyped && lastTyped.isConnected && (!both || (lastTyped !== both.pass && shown(lastTyped)))) both = typedPair() || both;
    return both;
  }
  function snapshot() {
    var both = sentPair();
    if (!both || !both.pass.value || !touched.has(both.pass)) return null;
    return { user: both.user ? both.user.value : '', password: both.pass.value, at: Date.now() };
  }
  function say(user, password) {
    offered = Date.now();
    post({ kind: 'submit', user: user, password: password });
    leaving.observe(document, { childList: true, subtree: true, attributes: true, attributeFilter: ['style', 'class', 'hidden'] });
    look();  // the button's own handler may have taken the form away already
  }
  function offer() {
    var held = early;
    early = null;
    var both = sentPair();
    // Only a password that was typed or filled in: one the page put there by
    // itself is not a sign-in going out.
    if (both && both.pass.value && touched.has(both.pass)) return say(both.user ? both.user.value : '', both.pass.value);
    if (held && Date.now() - held.at < 1500) return say(held.user, held.password);
    if (both) return;
    var box = named(), name = box ? box.value.trim() : '';
    if (name) {
      offered = Date.now();
      post({ kind: 'name', user: name });
    }
  }
  document.addEventListener('submit', offer, true);
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter') return;
    var el = active(), both = pair(el);
    if (both ? el === both.pass || el === both.user : nameBox(el)) offer();
    else if (el && el === lastTyped && touched.has(el)) offer();
  }, true);
  // Plenty of sign-in buttons aren't in a form and never fire submit.
  document.addEventListener('click', function (e) {
    var el = boxOf(e);
    if (!el || !el.closest || !el.closest('button, input[type="submit"], [role="button"]')) return;
    early = lastTyped && lastTyped.value && touched.has(lastTyped) ? snapshot() : null;
    setTimeout(offer, 0);
  }, true);

  // The boxes going away without a new page is the other way a sign-in shows
  // it took. Looked for only after one went out, and a quarter of a second
  // after the page changes rather than at every change.
  var looking = null, settling = null, leaving = new MutationObserver(look);
  function look() {
    if (Date.now() - offered > 45000) return leaving.disconnect();
    if (looking) return;
    looking = setTimeout(function () {
      looking = null;
      if (present()) return;
      clearTimeout(settling);
      settling = setTimeout(function () {
        if (present()) return;
        leaving.disconnect();
        post({ kind: 'settled' });
      }, 400);
    }, 250);
  }

  // ---- the caret in a sign-in's box -----------------------------------------------

  // `filled`: the box an account was just put in, which isn't offered it again.
  var said = '', filled = null, judged = { el: null, verdict: null };
  function caret(scrolled) {
    var el = active();
    if (scrolled !== true || judged.el !== el) judged = { el: el, verdict: judge(el) };
    if (el !== filled) filled = null;
    var v = filled ? null : judged.verdict, rect = null;
    if (v) {
      var r = el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) rect = [r.left, r.top, r.width, r.height];
    }
    var now = rect ? [v.name, v.wide, v.fresh].concat(rect).join() : '';
    if (now === said) return;
    said = now;
    post({ kind: 'focus', rect: rect, name: !!(v && v.name), wide: !!(v && v.wide),
           fresh: !!(v && v.fresh), only: !!(v && v.only) });
  }
  var moving = false;
  function moved() {
    if (moving || !said) return;
    moving = true;
    requestAnimationFrame(function () { moving = false; caret(true); });
  }
  addEventListener('scroll', moved, true);
  addEventListener('resize', moved);
  document.addEventListener('focusin', caret, true);
  document.addEventListener('focusout', function () { setTimeout(caret, 0); }, true);
  // Typing puts the list away; a click in the box brings it back.
  document.addEventListener('input', function (e) {
    if (said && e.isTrusted) { said = ''; post({ kind: 'focus', rect: null }); }
  }, true);
  document.addEventListener('mouseup', function () { filled = null; said = ''; setTimeout(caret, 0); }, true);

  window.__seekForms = {
    // Both are asked for one page only: a document that changed since the
    // list was shown gets nothing.
    fill: function (url, user, password) {
      if (new URL(url).origin !== location.origin) return false;
      var both = pair(active());
      if (!both) return false;
      if (both.user && !both.user.value) put(both.user, user);
      touch(both.pass);
      watchSwaps();
      put(both.pass, password);
      filled = active();
      caret();
      return true;
    },
    // A password Seek made, into the box and the one that repeats it.
    strong: function (url, password) {
      if (new URL(url).origin !== location.origin) return false;
      var boxes = fresh(active());
      if (!boxes) return false;
      for (var i = 0; i < boxes.length; i++) {
        if (!boxes[i].pattern) continue;
        var probe = document.createElement('input');  // asked before a box is touched
        probe.pattern = boxes[i].pattern;
        probe.value = password;
        if (probe.validity.patternMismatch) return false;
      }
      watchSwaps();
      boxes.forEach(function (b) { touch(b); put(b, password); });
      touch(boxes[0]);
      filled = active();
      caret();
      return true;
    },
    // A first step's name alone: there is no password box yet.
    name: function (url, user) {
      if (new URL(url).origin !== location.origin) return false;
      var box = named();
      if (!box) return false;
      put(box, user);
      filled = active();
      caret();
      return true;
    },
    hasPassword: present,
    // Put away by hand: nothing more is said until the next click or box.
    away: function () { said = ''; },
    // Say again where the caret is.
    look: function () { said = ''; caret(); },
    // form.submit() fires no event: the window saw the form go out instead.
    sent: function () { if (Date.now() - offered > 2000) offer(); },
    verdict: judge
  };
  caret();
})();
