//! Sync at work: when a pass over the shared folder is made, and what it changes here.
//! The files and the phrase's key are in seek_core::sync, and what wins in
//! seek_core::syncing. Files are read and written on a thread, as the folder may be on
//! a slow network; what they say is applied on the main one.

use gtk::{gio, glib, glib::clone, prelude::*};
use secret::prelude::*;
use seek_core::passwords::Kept;
use seek_core::sync::{self, account, fits, unseal, Agreed, Here, Key, Signature, HISTORY_S, SHARED};
use seek_core::syncing::{self, flat, Items, Of};
use serde_json::{json, Map, Value};
use std::cell::{Cell, RefCell};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::rc::{Rc, Weak};

use crate::app::App;
use crate::held::Held;
use crate::passwords::{is_locked, schema, Passwords};
use crate::tab::now;
use crate::timer::Timer;
use crate::watchers::Watchers;

const SOON_MS: u64 = 5000; // after a change here
const CAME_MS: u64 = 2000; // after one in the folder
const LOOK_S: u32 = 60; // for folders that tell of no changes
const FILE: &str = "sync.json"; // where the folder is, and what goes in it; no secret
pub const BASE: &str = "sync.base"; // what the computers last agreed on, encrypted as the folder's files are

#[derive(Clone)]
pub struct Place {
    pub folder: String,
    device: String,
    history: bool,
    passwords: bool,
}

/// Pages deleted, and stretches of time cleared.
type Forgot = (Vec<(String, f64)>, Vec<Value>);

pub struct Sync {
    app: Weak<App>,
    pub watchers: Watchers,
    place: Held<Option<Place>>,
    key: Cell<Option<Key>>,
    pub phrase: Held<Option<String>>,
    /// What the last pass left for the next.
    state: RefCell<Map<String, Value>>,
    pub status: Held<String>,
    /// When a pass last went well.
    pub last: Cell<Option<f64>>,
    /// A pass is on its way, and something changed since it began.
    busy: Cell<bool>,
    again: Cell<bool>,
    /// What changes now came from the folder.
    applying: Cell<bool>,
    /// The keyring, as it was last read.
    locked: Cell<bool>,
    seen: Held<Signature>,
    /// History deleted here, not written down yet.
    forgot: RefCell<Vec<Forgot>>,
    timer: Timer,
    monitor: Held<Option<gio::FileMonitor>>,
    hooked: Cell<bool>,
}

/// `work` on a thread; what went wrong in words.
async fn blocking<T: Send + 'static>(work: impl FnOnce() -> Result<T, String> + Send + 'static) -> Result<T, String> {
    let failed = |_| Err("Sync failed. It tries again when something changes".into());
    gio::spawn_blocking(work).await.unwrap_or_else(failed)
}

impl Sync {
    pub fn new(app: &Rc<App>) -> Rc<Self> {
        let stored = app.read(FILE).unwrap_or_default();
        let text = |k: &str| stored[k].as_str().map(String::from);
        let device = text("device").filter(|d| d.len() == 16 && d.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)));
        let place = text("folder").zip(device).map(|(folder, device)| Place {
            folder, device, history: stored["history"] == true, passwords: stored["passwords"] == true,
        });
        Rc::new(Self {
            app: Rc::downgrade(app),
            watchers: Watchers::default(),
            place: Held::new(place),
            key: Cell::new(None),
            phrase: Held::default(),
            state: RefCell::default(),
            status: Held::default(),
            last: Cell::new(None),
            busy: Cell::new(false),
            again: Cell::new(false),
            applying: Cell::new(false),
            locked: Cell::new(false),
            seen: Held::default(),
            forgot: RefCell::default(),
            timer: Timer::default(),
            monitor: Held::default(),
            hooked: Cell::new(false),
        })
    }

    pub fn place(&self) -> Option<Place> {
        self.place.get()
    }

    #[cfg(feature = "drive")]
    pub fn at_work(&self) -> bool {
        self.busy.get() || self.timer.is_running()
    }

    pub fn includes(&self, what: &str) -> bool {
        self.place.get().is_some_and(|p| if what == "history" { p.history } else { p.passwords })
    }

    pub fn include(self: &Rc<Self>, what: &str, on: bool) {
        self.place.update(|p| if let Some(p) = p {
            *(if what == "history" { &mut p.history } else { &mut p.passwords }) = on;
        });
        self.write_place();
        self.soon(1);
    }

    fn write_place(&self) {
        if let (Some(app), Some(p)) = (self.app.upgrade(), self.place.get()) {
            app.write(FILE, json!({"folder": p.folder, "device": p.device, "history": p.history, "passwords": p.passwords}), false);
        }
    }

    /// (the name, when it last wrote) of each other computer.
    pub fn computers(&self) -> Vec<(String, Option<f64>)> {
        let state = self.state.borrow();
        let all = state.get("computers").and_then(Value::as_array).into_iter().flatten();
        all.map(|c| (c[0].as_str().unwrap_or("").into(), c[1].as_f64())).collect()
    }

    fn say(&self, status: &str) {
        self.status.set(status.into());
        self.watchers.tell("sync");
    }

    fn base(&self) -> PathBuf {
        self.app.upgrade().map(|a| a.folders.data.join(BASE)).unwrap_or_default()
    }

    // -- on and off ------------------------------------------------------------------

    /// Start in the folder, or join with its phrase.
    pub async fn begin(self: &Rc<Self>, parent: String, phrase: Option<String>) -> Result<(), String> {
        let new = phrase.is_none();
        let begun = blocking(move || sync::set_up(Path::new(&parent), phrase.as_deref())).await?;
        let app = self.app.upgrade().ok_or("Seek is closing")?;
        if !keep_phrase(&app.passwords(), &begun.phrase).await {
            if new {
                let _ = std::fs::remove_file(begun.folder.join(sync::KEY_FILE)); // nobody has its phrase
            }
            return Err("The keyring refused the phrase".into());
        }
        let _ = std::fs::remove_file(self.base());
        let folder = begun.folder.to_string_lossy().into_owned();
        self.place.set(Some(Place { folder, device: sync::new_device(), history: true, passwords: false }));
        self.write_place();
        self.key.set(Some(begun.key));
        self.phrase.set(Some(begun.phrase));
        self.state.take();
        self.start();
        Ok(())
    }

    /// Seek has started: go on from last time.
    pub fn wake(self: &Rc<Self>) {
        let Some(place) = self.place.get() else { return };
        self.hook();
        let own = self.clone();
        glib::spawn_future_local(async move {
            let Some(app) = own.app.upgrade() else { return };
            let phrase = kept_phrase(&app.passwords()).await;
            let waiting = || own.place.get().is_some_and(|p| p.device == place.device) && own.key.get().is_none();
            if !waiting() {
                return;
            }
            let Some(phrase) = phrase else { return own.say("The keyring is locked, or no longer has the phrase") };
            own.phrase.set(Some(phrase.clone()));
            let (folder, base) = (PathBuf::from(&place.folder), own.base());
            let opened = blocking(move || {
                let (salt, _) = sync::key_file(&folder)?.ok_or("The folder isn't there")?;
                let key = sync::derive(&phrase, &salt);
                let state = sync::read(&base).and_then(|data| unseal(&key, &data, BASE));
                Ok((key, state.and_then(|s| s.as_object().cloned()).unwrap_or_default()))
            }).await;
            if !waiting() {
                return;
            }
            match opened {
                Ok((key, state)) => {
                    own.key.set(Some(key));
                    own.state.replace(state);
                    own.start();
                }
                Err(e) => own.say(&e),
            }
        });
    }

    /// Told of every change here, from now on.
    fn hook(self: &Rc<Self>) {
        let Some(app) = self.app.upgrade().filter(|_| !self.hooked.replace(true)) else { return };
        let own = self;
        let told = || clone!(#[weak] own, #[upgrade_or] false, move |_: &str| {
            own.changed();
            true
        });
        app.profile().marks().watchers.add(told());
        app.passwords().store.watchers.add(told());
        app.profile().history().borrow_mut().on_forget = Some(Box::new(clone!(#[weak] own, move |urls, since| own.forget(urls, since))));
        glib::timeout_add_seconds_local(LOOK_S, clone!(#[weak] own, #[upgrade_or] glib::ControlFlow::Break, move || {
            own.every();
            glib::ControlFlow::Continue
        }));
    }

    fn start(self: &Rc<Self>) {
        self.hook();
        let folder = self.place.get().map(|p| gio::File::for_path(p.folder));
        let monitor = folder.and_then(|f| f.monitor_directory(gio::FileMonitorFlags::NONE, None::<&gio::Cancellable>).ok());
        if let Some(monitor) = &monitor {
            let own = self;
            monitor.connect_changed(clone!(#[weak] own, move |_, _, _, _| own.soon(CAME_MS)));
        }
        self.monitor.set(monitor); // without one, it is looked at every minute anyway
        self.soon(1);
    }

    /// Out of the folder. What is on this computer stays, and so does what the others have.
    pub fn stop(self: &Rc<Self>) {
        let (Some(place), Some(app)) = (self.place.take(), self.app.upgrade()) else { return };
        self.key.set(None);
        self.phrase.take();
        self.state.take();
        self.forgot.take();
        self.seen.take();
        self.timer.stop();
        if let Some(monitor) = self.monitor.take() {
            monitor.cancel();
        }
        let _ = std::fs::remove_file(app.folders.data.join(FILE));
        let _ = std::fs::remove_file(self.base());
        let own = self.clone();
        glib::spawn_future_local(async move {
            forget_phrase(&app.passwords()).await;
            let _ = blocking(move || {
                sync::leave(Path::new(&place.folder), &place.device);
                Ok(())
            }).await;
            own.say("");
        });
    }

    // -- when --------------------------------------------------------------------------

    fn changed(self: &Rc<Self>) {
        if self.place.get().is_some() && !self.applying.get() {
            self.soon(SOON_MS);
        }
    }

    pub fn setting_changed(self: &Rc<Self>, key: &str) {
        if SHARED.contains(&key) {
            self.changed();
        }
    }

    /// These pages were deleted here, or all of them since then.
    fn forget(self: &Rc<Self>, urls: Option<&[String]>, since: f64) {
        if self.includes("history") {
            let now = now();
            self.forgot.borrow_mut().push(match urls {
                Some(urls) => (urls.iter().map(|u| (u.clone(), now)).collect(), vec![]),
                None => (vec![], vec![json!([since, now])]),
            });
            self.soon(1);
        }
    }

    fn every(self: &Rc<Self>) {
        let Some(place) = self.place.get() else { return };
        if self.key.get().is_none() {
            return self.wake(); // the keyring was locked, or the folder away
        }
        if self.busy.get() {
            return;
        }
        let wrote = self.state.borrow().get("history_written").and_then(Value::as_f64).unwrap_or(0.0);
        let (due, own) = (now() - wrote >= HISTORY_S && place.history, self.clone());
        glib::spawn_future_local(async move {
            let seen = blocking(move || Ok(sync::signature(Path::new(&place.folder)))).await;
            if due || seen.is_ok_and(|s| s != own.seen.get()) {
                own.soon(1);
            }
        });
    }

    pub fn soon(self: &Rc<Self>, wait: u64) {
        if self.busy.get() {
            self.again.set(true);
        } else if self.place.get().is_some() && self.key.get().is_some() {
            let own = self;
            self.timer.start(wait, clone!(#[weak] own, move || drop(glib::spawn_future_local(async move { own.go().await }))));
        }
    }

    // -- a pass ---------------------------------------------------------------------------

    async fn go(self: Rc<Self>) {
        let (Some(app), false) = (self.app.upgrade(), self.busy.get()) else { return };
        self.busy.set(true);
        self.again.set(false);
        let passwords = if self.includes("passwords") { self.read_passwords(&app).await } else { None };
        let (Some(place), Some(key)) = (self.place.get(), self.key.get()) else { return self.busy.set(false) };
        let tree = app.profile().marks().all.borrow().tree.clone();
        let (was, settings) = (flat(&tree), shared(&app));
        let mut current = vec![(Of::Settings, settings.clone())];
        current.extend(passwords.clone().map(|all| (Of::Passwords, all)));
        let forgot = self.forgot.take();
        self.remember(&forgot);
        let visits: Option<Map<String, Value>> = place.history.then(|| {
            let table = app.profile().history().borrow().table();
            table.into_iter().map(|(url, title, count, last)| (url, json!([title, count, last]))).collect()
        });
        let here = Here { name: glib::host_name().into(), tree, current, history: visits.clone() };
        let (state, me, folder, due) = (self.state.borrow().clone(), place.device.clone(), PathBuf::from(&place.folder), !forgot.is_empty());
        let out = blocking(move || Ok((sync::exchange(&folder, &key, &me, here, &state, now(), due)?, sync::signature(&folder)))).await;
        self.busy.set(false);
        if self.place.get().is_none_or(|p| p.device != place.device) {
            return; // stopped meanwhile
        }
        let (new, seen) = match out {
            Ok(out) => out,
            Err(e) => return self.say(&e),
        };
        if flat(&app.profile().marks().all.borrow().tree) != was || shared(&app) != settings {
            return self.soon(1); // changed under its hands: over again, with that
        }
        self.seen.set(seen);
        self.apply(&app, new, passwords, visits).await;
    }

    /// What was deleted here since, among what is kept for the next pass.
    fn remember(&self, forgot: &[Forgot]) {
        if forgot.is_empty() {
            return;
        }
        let mut state = self.state.borrow_mut();
        let mut known = state.get("history").and_then(Value::as_object).cloned().unwrap_or_default();
        let mut gone = known.get("gone").and_then(Value::as_object).cloned().unwrap_or_default();
        let mut cleared = known.get("cleared").and_then(Value::as_array).cloned().unwrap_or_default();
        for (urls, times) in forgot {
            gone.extend(urls.iter().map(|(u, t)| (u.clone(), json!(t))));
            cleared.extend(times.iter().cloned());
        }
        known.insert("gone".into(), gone.into());
        known.insert("cleared".into(), cleared.into());
        state.insert("history".into(), known.into());
    }

    fn part(&self, name: &str) -> Items {
        self.state.borrow().get(name).and_then(Value::as_object).cloned().unwrap_or_default()
    }

    /// {name: [scheme, password]}; None before the first time, if the keyring is
    /// locked. Only what changed is read from it.
    async fn read_passwords(&self, app: &Rc<App>) -> Option<Items> {
        let (base, seen) = (syncing::live(&self.part("items"), Of::Passwords), self.part("read"));
        let joined = self.state.borrow().get("joined").and_then(Value::as_array).is_some_and(|j| j.contains(&json!("passwords")));
        let passwords = app.passwords();
        let rows = passwords.store.list(false).await;
        self.locked.set(passwords.store.locked.get());
        if self.locked.get() {
            return joined.then_some(base);
        }
        let (mut out, mut read) = (Items::new(), Map::new());
        for r in rows {
            let (key, when) = (account(&r.host, &r.user), json!(r.when));
            let known = base.get(&key).filter(|v| v[0] == r.scheme.as_str() && seen.get(&key) == Some(&when));
            let value = match known {
                Some(value) => value.clone(),
                None => match passwords.store.secret(&r).await {
                    Some(password) => json!([r.scheme, password]),
                    None => {
                        if let Some(value) = base.get(&key) {
                            out.insert(key, value.clone()); // not given: that isn't deleted
                        }
                        continue;
                    }
                },
            };
            out.insert(key.clone(), value);
            read.insert(key, when);
        }
        self.state.borrow_mut().insert("read".into(), read.into());
        Some(out)
    }

    /// What the others changed, here.
    async fn apply(self: &Rc<Self>, app: &Rc<App>, mut new: Agreed, before: Option<Items>, visits: Option<Map<String, Value>>) {
        self.applying.set(true);
        let marks = app.profile().marks();
        let tree = syncing::grown(&syncing::live(&new.items, Of::Bookmarks));
        if tree != marks.all.borrow().tree {
            marks.change(|all| all.tree = tree);
        }
        for (key, value) in syncing::live(&new.items, Of::Settings) {
            let name = key.trim_start_matches("set:");
            let had = app.settings.borrow().values.get(name).cloned();
            if SHARED.contains(&name) && had.as_ref() != Some(&value) && fits(name, &value) {
                app.set(name, value);
            }
        }
        if let Some(visits) = visits {
            let last = |v: &Value| v[2].as_f64().unwrap_or(0.0);
            let newer = |(u, v): &(&String, &Value)| visits.get(*u).is_none_or(|had| last(v) > last(had));
            let row = |(u, v): (&String, &Value)| (u.clone(), v[0].as_str().unwrap_or("").to_string(), v[1].as_f64().unwrap_or(0.0) as i64, last(v));
            let rows: Vec<_> = new.visits.iter().filter(newer).map(row).collect();
            let profile = app.profile();
            let mut history = profile.history().borrow_mut();
            if !new.drop.is_empty() {
                history.delete(&new.drop, false);
            }
            if !rows.is_empty() {
                history.merge(&rows);
            }
        }
        self.applying.set(false);
        new.state.insert("read".into(), self.part("read").into());
        match before {
            None => {}
            Some(before) if !self.locked.get() => {
                self.busy.set(true);
                self.apply_passwords(app, &mut new, &before).await;
                self.busy.set(false);
            }
            Some(_) => {
                // Not kept here yet, so not agreed on: missing here, they would be taken for deleted.
                new.items.retain(|k, _| !k.starts_with("pw:"));
                new.items.extend(self.part("items").into_iter().filter(|(k, _)| k.starts_with("pw:")));
            }
        }
        if self.place.get().is_some() {
            self.agreed(new);
        }
    }

    async fn apply_passwords(&self, app: &Rc<App>, new: &mut Agreed, before: &Items) {
        let passwords = app.passwords();
        let after = syncing::live(&new.items, Of::Passwords);
        let rows: HashMap<String, Kept> = passwords.store.rows.borrow().iter().flatten().map(|r| (account(&r.host, &r.user), r.clone())).collect();
        for key in before.keys().filter(|k| !after.contains_key(*k)) {
            if let Some(row) = rows.get(key) {
                passwords.store.forget(row).await;
            }
        }
        for (key, value) in after.iter().filter(|(k, v)| before.get(*k) != Some(v)) {
            let whose: Option<(String, String)> = serde_json::from_str(&key[3..]).ok().filter(|w: &(String, String)| !w.0.is_empty());
            let kept: Option<(String, String)> = serde_json::from_value(value.clone()).ok();
            let ok = match whose.zip(kept) {
                Some(((host, user), (scheme, password))) if scheme == "http" || scheme == "https" => {
                    passwords.store.save(&host, &user, &scheme, &password, false).await
                }
                _ => false,
            };
            if !ok {
                new.items.shift_remove(key); // as if never seen: missing here, it would be taken for deleted
            }
        }
    }

    fn agreed(self: &Rc<Self>, mut new: Agreed) {
        let Some(key) = self.key.get() else { return };
        new.state.insert("items".into(), new.items.into());
        // The one before still does, if it can't be written: what came since is only agreed on again.
        let _ = sync::write(&self.base(), &sync::seal(&key, &Value::Object(new.state.clone()), BASE));
        self.state.replace(new.state);
        self.last.set(Some(now()));
        self.say("");
        if self.again.get() || !self.forgot.borrow().is_empty() {
            self.soon(SOON_MS);
        }
    }
}

/// The settings that go, as they are now.
fn shared(app: &App) -> Items {
    let settings = app.settings.borrow();
    SHARED.iter().map(|k| (format!("set:{k}"), settings.values.get(*k).cloned().unwrap_or_default())).collect()
}

// -- the phrase in the keyring ----------------------------------------------------------

fn phrases() -> secret::Schema {
    schema("io.github.seek.Sync", &["app"])
}

/// A keyring kept in a file goes by the words alone, not by the schema: a phrase marked
/// as the passwords are would take them along when it is forgotten.
fn mark(tag: &str) -> String {
    format!("{tag} sync")
}

async fn keep_phrase(passwords: &Passwords, phrase: &str) -> bool {
    let mark = mark(&passwords.store.tag);
    let (all, wallet) = (HashMap::from([("app", mark.as_str())]), Some(secret::COLLECTION_DEFAULT.as_str()));
    secret::password_store_future(Some(&phrases()), all, wallet, "Seek: the sync phrase", phrase).await.is_ok()
}

/// It is looked for every minute while it isn't given, so a locked keyring is never
/// made to ask.
async fn kept_phrase(passwords: &Passwords) -> Option<String> {
    let tag = &passwords.store.tag;
    for app in [mark(tag), tag.clone()] {
        let all = || HashMap::from([("app", app.as_str())]);
        let items = secret::password_search_future(Some(&phrases()), all(), secret::SearchFlags::NONE).await.ok()?;
        if items.iter().any(is_locked) {
            return None;
        }
        if alone(&items) {
            return secret::password_lookup_future(Some(&phrases()), all()).await.ok()?.map(Into::into);
        }
    }
    None
}

async fn forget_phrase(passwords: &Passwords) {
    let tag = &passwords.store.tag;
    for app in [mark(tag), tag.clone()] {
        let all = || HashMap::from([("app", app.as_str())]);
        let found = secret::password_search_future(Some(&phrases()), all(), secret::SearchFlags::NONE).await;
        if found.is_ok_and(|items| alone(&items)) {
            let _ = secret::password_clear_future(Some(&phrases()), all()).await;
        }
    }
}

/// Only the phrase answers to that mark (it was the passwords' own, until 0.3).
fn alone(items: &[secret::Retrievable]) -> bool {
    items.len() == 1 && !items[0].attributes().keys().any(|k| k == "host" || k == "service")
}
