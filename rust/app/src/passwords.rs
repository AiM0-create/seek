//! Passwords: kept in the desktop's keyring (libsecret), offered under a sign-in's
//! boxes, and saved when a sign-in took (forms.js, from Search).
//!
//! A list never reads a password: one is read when it is picked, shown or copied, and
//! let go. Nothing is filled until you pick it. A password kept from an https page is
//! never offered to a plain http one, which anyone on the way could have written.

use gtk::{gio, glib, glib::clone, prelude::*};
use secret::prelude::*;
use seek_core::passwords::{matching, one_each, place, strong, Found, Kept};
use seek_core::storage::fresh_id;
use serde_json::{json, Value};
use std::cell::{Cell, RefCell};
use std::collections::HashMap;
use std::rc::{Rc, Weak};
use std::time::{Duration, Instant};
use webkit::prelude::WebViewExt;

use crate::app::App;
use crate::engine::{base_domain, WORLD};
use crate::held::Held;
use crate::page::{ask_page, run};
use crate::tab::{now, Tab};
use crate::watchers::Watchers;

const SENT: Duration = Duration::from_secs(45); // a sign-in still counts as just sent
const NAMED: Duration = Duration::from_secs(300); // a name given on the step before the password's
const SETTLE: Duration = Duration::from_millis(1500); // a page that hid its form may put it back: the server said no

/// What a tab's page is up to with a sign-in.
#[derive(Default)]
pub struct Forms {
    /// What its pages' form script signs its messages with.
    token: Held<Option<String>>,
    /// The page that is there, not the address being gone to.
    pub url: Held<String>,
    named: Held<Option<(String, String, Instant)>>,
    sent: Held<Option<Rc<Sent>>>,
    made: Held<Option<Rc<Made>>>,
    /// The box in use: a new number each time.
    caret: Cell<u64>,
    moved_on: Cell<bool>,
}

struct Sent {
    host: String,
    scheme: String,
    user: String,
    password: String,
    when: Instant,
}

/// A password Seek made for the page in a tab, and who it was kept for.
struct Made {
    host: String,
    scheme: String,
    password: String,
    user: Held<Option<String>>,
    /// The names it was saved under by itself.
    kept: Held<Vec<String>>,
}

/// What the keyring holds for Seek. Every call may wait: the keyring may have to ask
/// for its password first.
pub struct Store {
    pub rows: RefCell<Option<Vec<Kept>>>,
    pub locked: Cell<bool>,
    pub watchers: Watchers,
    /// Another profile (SEEK_PROFILE) has passwords of its own.
    pub tag: String,
    schema: secret::Schema,
}

/// What an import did.
#[derive(Default)]
pub struct Count {
    pub new: usize,
    pub updated: usize,
    pub had: usize,
    pub refused: usize,
}

pub fn schema(name: &str, words: &[&'static str]) -> secret::Schema {
    let words = words.iter().map(|w| (*w, secret::SchemaAttributeType::String)).collect();
    secret::Schema::new(name, secret::SchemaFlags::NONE, words)
}

pub fn is_locked(item: &secret::Retrievable) -> bool {
    item.downcast_ref::<secret::Item>().is_some_and(|i| i.is_locked())
}

/// What this Seek's things in the keyring are marked with: another's, a test's, are apart.
pub fn tag() -> String {
    let profile = std::env::var("SEEK_PROFILE").ok().filter(|p| !p.is_empty());
    let mark = profile.and_then(|p| glib::compute_checksum_for_string(glib::ChecksumType::Sha256, &p));
    mark.map_or("seek".into(), |m| format!("seek:{}", &m[..12]))
}

impl Store {
    fn new() -> Self {
        Self {
            rows: RefCell::default(),
            locked: Cell::new(false),
            watchers: Watchers::default(),
            tag: tag(),
            schema: schema("io.github.seek.Password", &["app", "host", "user", "scheme"]),
        }
    }

    fn attributes<'a>(&'a self, host: &'a str, user: &'a str, scheme: &'a str) -> HashMap<&'a str, &'a str> {
        HashMap::from([("app", self.tag.as_str()), ("host", host), ("user", user), ("scheme", scheme)])
    }

    /// Every account, without its password.
    pub async fn list(&self, unlock: bool) -> Vec<Kept> {
        let flags = secret::SearchFlags::ALL | if unlock { secret::SearchFlags::UNLOCK } else { secret::SearchFlags::empty() };
        let items = secret::password_search_future(Some(&self.schema), HashMap::from([("app", self.tag.as_str())]), flags).await;
        let (mut rows, mut locked) = (vec![], false);
        for i in items.unwrap_or_default() {
            if is_locked(&i) {
                locked = true;
                continue;
            }
            let mut a = RetrievableExtManual::attributes(&i);
            let mut take = |k: &str| a.remove(k);
            if let Some(host) = take("host").filter(|h| !h.is_empty()) {
                let (user, scheme) = (take("user").unwrap_or_default(), take("scheme").unwrap_or("https".into()));
                rows.push(Kept { host, user, scheme, when: i.modified() as i64 });
            }
        }
        self.locked.set(locked);
        self.rows.replace(Some(rows.clone()));
        rows
    }

    /// From memory when they were listed before.
    async fn known(&self) -> Vec<Kept> {
        let had = self.rows.borrow().clone().filter(|_| !self.locked.get());
        match had {
            Some(rows) => rows,
            None => self.list(false).await,
        }
    }

    pub async fn secret(&self, kept: &Kept) -> Option<String> {
        let all = self.attributes(&kept.host, &kept.user, &kept.scheme);
        secret::password_lookup_future(Some(&self.schema), all).await.ok()?.map(Into::into)
    }

    /// Keep it, exactly as typed. The same account is written over.
    pub async fn save(&self, host: &str, user: &str, scheme: &str, password: &str, tell: bool) -> bool {
        let label = if user.is_empty() { format!("Seek: {host}") } else { format!("Seek: {user} on {host}") };
        let (all, wallet) = (self.attributes(host, user, scheme), Some(secret::COLLECTION_DEFAULT.as_str()));
        if secret::password_store_future(Some(&self.schema), all, wallet, &label, password).await.is_err() {
            return false;
        }
        // One entry an account: kept from http before and https now, or the other way round.
        let other = if scheme == "https" { "http" } else { "https" };
        let _ = secret::password_clear_future(Some(&self.schema), self.attributes(host, user, other)).await;
        if let Some(rows) = self.rows.borrow_mut().as_mut() {
            rows.retain(|r| r.host != host || r.user != user);
            rows.push(Kept { host: host.into(), user: user.into(), scheme: scheme.into(), when: now() as i64 });
        }
        if tell {
            self.watchers.tell("passwords");
        }
        true
    }

    pub async fn forget(&self, kept: &Kept) -> bool {
        let all = self.attributes(&kept.host, &kept.user, &kept.scheme);
        let ok = secret::password_clear_future(Some(&self.schema), all).await.is_ok();
        if let Some(rows) = self.rows.borrow_mut().as_mut().filter(|_| ok) {
            rows.retain(|r| (&r.host, &r.user, &r.scheme) != (&kept.host, &kept.user, &kept.scheme));
        }
        self.watchers.tell("passwords");
        ok
    }

    /// Bring them in. One changed here since is kept.
    pub async fn save_many(&self, items: Vec<Found>) -> Count {
        let mut count = Count::default();
        self.list(true).await;
        for i in one_each(items) {
            let old = self.rows.borrow().as_ref().and_then(|all| all.iter().find(|r| r.host == i.host && r.user == i.user).cloned());
            let mut scheme = i.scheme;
            if let Some(old) = &old {
                if old.scheme == "https" {
                    scheme = old.scheme.clone(); // never offered to http because of an old entry elsewhere
                }
                let mine = self.secret(old).await;
                if mine.as_ref() == Some(&i.password) || mine.is_some() && i.when.is_some_and(|w| w <= old.when as f64) {
                    count.had += 1;
                    continue;
                }
            }
            let ok = self.save(&i.host, &i.user, &scheme, &i.password, false).await;
            *(if !ok { &mut count.refused } else if old.is_some() { &mut count.updated } else { &mut count.new }) += 1;
        }
        self.watchers.tell("passwords");
        count
    }
}

/// Between the pages, the store and the window.
pub struct Passwords {
    app: Weak<App>,
    pub store: Store,
}

impl Passwords {
    pub fn new(app: &Rc<App>) -> Rc<Self> {
        Rc::new(Self { app: Rc::downgrade(app), store: Store::new() })
    }

    fn is_on(&self, key: &str) -> bool {
        self.app.upgrade().is_some_and(|a| a.is_on(key))
    }

    fn never_for(&self, host: &str) -> bool {
        self.app.upgrade().is_some_and(|a| a.settings.borrow().values["passwords_never"].as_array().is_some_and(|all| all.iter().any(|h| h == host)))
    }

    // -- pages ---------------------------------------------------------------------

    /// A new page is in the tab: the form script goes in.
    pub fn page_came(self: &Rc<Self>, tab: &Rc<Tab>) {
        let forms = &tab.forms;
        let signin = tab.window().map(|w| w.extras.signin.clone());
        if let Some(signin) = &signin {
            signin.close_for(tab, false);
        }
        forms.moved_on.set(true);
        // Gone with no form seen going out.
        if let (Some(made), Some(signin)) = (forms.made.take().filter(|m| m.user.get().is_none()), &signin) {
            signin.offer(&made.host, "", &made.scheme, &made.password, false);
        }
        let Some(view) = tab.view() else { return };
        forms.url.set(view.uri().unwrap_or_default().into());
        if place(&forms.url.get()).is_none() || !(self.is_on("fill_passwords") || self.is_on("save_passwords")) {
            return;
        }
        // The token says which tab speaks: a page's process knows its own only.
        let token = forms.token.get().unwrap_or_else(fresh_id);
        forms.token.set(Some(token.clone()));
        let script = include_str!("../../../seek/forms.js");
        run(&view, &format!(
            "window.__seekToken = {};\n(() => {{ const go = () => {{ {script} }};\
             if (document.documentElement) return go();\
             new MutationObserver((_, o) => {{ if (document.documentElement) {{ o.disconnect(); go(); }} }})\
             .observe(document, {{ childList: true }}); }})()", json!(token)
        ));
    }

    /// Its page has all come.
    pub fn page_done(self: &Rc<Self>, tab: &Rc<Tab>) {
        if tab.forms.moved_on.get() {
            self.settle(tab);
        }
    }

    pub fn heard(self: &Rc<Self>, said: &Value) {
        let Some(token) = said["token"].as_str().filter(|t| !t.is_empty()) else { return };
        let Some(app) = self.app.upgrade() else { return };
        let Some((_, tab)) = app.all_tabs().into_iter().find(|(_, t)| t.forms.token.get().as_deref() == Some(token)) else { return };
        let forms = &tab.forms;
        let Some((host, scheme)) = place(&forms.url.get()) else { return };
        let (user, password) = (said["user"].as_str().unwrap_or(""), said["password"].as_str().unwrap_or(""));
        match said["kind"].as_str().unwrap_or("") {
            "focus" => self.caret(&tab, host, scheme, said),
            "name" if !user.is_empty() && user.chars().count() <= 256 => forms.named.set(Some((base_domain(&host), user.into(), Instant::now()))),
            "submit" if !password.is_empty() => {
                let mut user = user.to_string();
                if let Some(named) = forms.named.get().filter(|n| user.is_empty() && n.0 == base_domain(&host) && n.2.elapsed() < NAMED) {
                    user = named.1;
                }
                let sent = Sent { host, scheme, user: user.clone(), password: password.into(), when: Instant::now() };
                forms.sent.set(Some(Rc::new(sent)));
                forms.moved_on.set(false);
                match forms.made.get() {
                    Some(made) if made.password == password => self.keep_made(&tab, made, user),
                    _ => drop(forms.made.take()), // written over by hand
                }
            }
            "settled" => {
                let Some(sent) = forms.sent.get() else { return };
                let own = self;
                glib::timeout_add_local_once(SETTLE, clone!(#[weak] own, #[weak] tab, move || {
                    if tab.forms.sent.get().is_some_and(|s| Rc::ptr_eq(&s, &sent)) {
                        own.settle(&tab);
                    }
                }));
            }
            _ => {}
        }
    }

    /// A form is on its way out: what its boxes hold is read while they're there.
    pub fn form_sent(&self, tab: &Tab) {
        if let Some(view) = tab.view().filter(|_| tab.forms.token.get().is_some()) {
            run(&view, "window.__seekForms && window.__seekForms.sent()");
        }
    }

    /// The page after a sign-in is here, or its form has gone. With no password box
    /// left, the sign-in took, and only then is it worth keeping; with one, it was
    /// refused.
    fn settle(self: &Rc<Self>, tab: &Rc<Tab>) {
        let Some(sent) = tab.forms.sent.get() else { return };
        if sent.when.elapsed() > SENT {
            return tab.forms.sent.set(None);
        }
        let (own, Some(view)) = (self, tab.view()) else { return };
        // Gone where the page can't say.
        ask_page(&view, "!(window.__seekForms && window.__seekForms.hasPassword())", clone!(#[weak] own, #[weak] tab, move |gone| {
            let Some(sent) = tab.forms.sent.take().filter(|_| gone && tab.view().is_some()) else { return };
            tab.forms.named.set(None);
            glib::spawn_future_local(async move { own.took(&tab, &sent).await });
        }));
    }

    /// A password Seek made is kept as it goes out, before the site has answered:
    /// nobody else knows it. Where the account has one already, that is asked: it is
    /// still the right one if the site says no. Any button may look like the form's:
    /// sent again under another name, it is kept under that one instead.
    fn keep_made(self: &Rc<Self>, tab: &Rc<Tab>, made: Rc<Made>, user: String) {
        if made.user.get().as_ref() == Some(&user) {
            return;
        }
        let before = made.user.get();
        made.user.set(Some(user.clone()));
        let (own, tab) = (self.clone(), tab.clone());
        glib::spawn_future_local(async move {
            let store = &own.store;
            let old = store.known().await.iter().any(|r| r.host == made.host && r.user == user);
            let offer = |changed| if let Some(w) = tab.window() {
                w.extras.signin.offer(&made.host, &user, &made.scheme, &made.password, changed);
            };
            if old || store.locked.get() {
                return offer(old);
            }
            if !store.save(&made.host, &user, &made.scheme, &made.password, true).await {
                return offer(false);
            }
            if let Some(w) = tab.window() {
                w.toast("Password saved in your keyring");
            }
            if let Some(before) = before.filter(|b| made.kept.get().contains(b)) {
                let row = store.rows.borrow().as_ref().and_then(|all| all.iter().find(|r| r.host == made.host && r.user == before).cloned());
                if let Some(row) = row {
                    store.forget(&row).await;
                }
            }
            made.kept.update(|all| all.push(user));
        });
    }

    async fn took(&self, tab: &Rc<Tab>, sent: &Sent) {
        if !self.is_on("save_passwords") || tab.profile.private || self.never_for(&sent.host) {
            return;
        }
        let old = self.store.known().await.into_iter().find(|r| r.host == sent.host && r.user == sent.user);
        let mine = match &old {
            Some(old) => self.store.secret(old).await,
            None => None,
        };
        if mine.as_ref() == Some(&sent.password) {
            self.store.save(&sent.host, &sent.user, &sent.scheme, &sent.password, false).await; // the last used comes first
        } else if let Some(w) = tab.window() {
            w.extras.signin.offer(&sent.host, &sent.user, &sent.scheme, &sent.password, old.is_some());
        }
    }

    pub fn never(&self, host: &str) {
        let Some(app) = self.app.upgrade() else { return };
        let mut all: Vec<String> = serde_json::from_value(app.settings.borrow().values["passwords_never"].clone()).unwrap_or_default();
        all.push(host.into());
        all.sort();
        all.dedup();
        app.set("passwords_never", json!(all));
    }

    // -- filling -------------------------------------------------------------------

    /// It is out of the box it was in, or in another.
    pub fn no_caret(tab: &Tab) {
        tab.forms.caret.set(tab.forms.caret.get() + 1);
    }

    fn caret(self: &Rc<Self>, tab: &Rc<Tab>, host: String, scheme: String, said: &Value) {
        let Some(signin) = tab.window().map(|w| w.extras.signin.clone()) else { return };
        let rect: Vec<f64> = said["rect"].as_array().map_or(vec![], |all| all.iter().filter_map(Value::as_f64).collect());
        let Ok(rect) = <[f64; 4]>::try_from(rect) else { return signin.close_for(tab, true) };
        let fresh = said["fresh"] == true && self.is_on("suggest_passwords") && self.is_on("save_passwords") && !tab.profile.private && !self.never_for(&host);
        let fills = self.is_on("fill_passwords") && said["only"] != true;
        if !fresh && !fills {
            return;
        }
        Self::no_caret(tab);
        let (caret, name_only, wide) = (tab.forms.caret.get(), said["name"] == true, said["wide"] == true);
        let (own, tab) = (self.clone(), tab.clone());
        glib::spawn_future_local(async move {
            let rows = own.store.known().await;
            let there = place(&tab.forms.url.get()).is_some_and(|p| p.0 == host && p.1 == scheme);
            if tab.forms.caret.get() != caret || tab.view().is_none() || !there {
                return;
            }
            let fit = if fills { matching(&rows, &host, &scheme, wide, base_domain) } else { vec![] };
            let locked = fills && own.store.locked.get();
            if !fit.is_empty() || locked || fresh {
                signin.hang(&tab, rect, fit, name_only, locked, fresh);
            } else {
                signin.close_for(&tab, false);
            }
        });
    }

    /// Put an account into the page it was picked for, and no other.
    pub fn fill(self: &Rc<Self>, tab: &Rc<Tab>, url: &str, kept: Kept, name_only: bool) {
        if tab.view().is_none() || tab.forms.url.get() != url {
            return;
        }
        let (own, tab, url) = (self.clone(), tab.clone(), url.to_string());
        glib::spawn_future_local(async move {
            const GONE: &str = "The sign-in's boxes aren't there any more";
            if name_only {
                call(&tab, "name(url, user)", &[("url", &url), ("user", &kept.user)], GONE).await;
                return;
            }
            let Some(password) = own.store.secret(&kept).await else {
                return tab.window().iter().for_each(|w| w.toast("The keyring didn't give it"));
            };
            if tab.view().is_some() && tab.forms.url.get() == url {
                call(&tab, "fill(url, user, password)", &[("url", &url), ("user", &kept.user), ("password", &password)], GONE).await;
                own.store.save(&kept.host, &kept.user, &kept.scheme, &password, false).await;
            }
        });
    }

    /// Put a new strong password into the page's boxes for one.
    pub fn suggest(&self, tab: &Rc<Tab>, url: &str) {
        let Some((host, scheme)) = place(url).filter(|_| tab.view().is_some() && tab.forms.url.get() == url) else { return };
        let (tab, url, password) = (tab.clone(), url.to_string(), strong());
        glib::spawn_future_local(async move {
            let said = "This site doesn't take the password Seek made";
            if call(&tab, "strong(url, password)", &[("url", &url), ("password", &password)], said).await {
                tab.forms.made.set(Some(Rc::new(Made { host, scheme, password, user: Held::default(), kept: Held::default() })));
            }
        });
    }
}

/// Handed over as arguments, never written into the script.
async fn call(tab: &Tab, call: &str, values: &[(&str, &str)], refused: &str) -> bool {
    let Some(view) = tab.view() else { return false };
    let given = glib::VariantDict::new(None);
    values.iter().for_each(|(k, v)| given.insert(k, v));
    let script = format!("return !!(window.__seekForms && window.__seekForms.{call});");
    let worked = view.call_async_javascript_function_future(&script, Some(&given.end()), Some(WORLD), None).await.is_ok_and(|v| v.to_boolean());
    if let Some(w) = tab.window().filter(|_| !worked) {
        w.toast(refused);
    }
    worked
}

/// What another browser keeps in the keyring for its own passwords. It may ask: not
/// for the main thread.
pub fn browser_phrase(browser: &str) -> Option<String> {
    let name = seek_core::importer::keyring_name(browser)?;
    let words = HashMap::from([("application", secret::SchemaAttributeType::String)]);
    let schema = secret::Schema::new("chrome_libsecret_os_crypt_password_v2", secret::SchemaFlags::DONT_MATCH_NAME, words);
    secret::password_lookup_sync(Some(&schema), HashMap::from([("application", name)]), None::<&gio::Cancellable>).ok()?.map(Into::into)
}
