//! Bringing things over from another browser: the panel, in its own page
//! (seek://import) and in the welcome. It counts first; nothing is taken until the
//! button is pressed, and the other browser's files are only read.

use adw::prelude::*;
use gtk::{gio, glib, glib::clone};
use seek_core::importer::{self, count_bookmarks, Profile, Survey};
use serde_json::{json, Map, Value};
use std::cell::{Cell, RefCell};
use std::rc::Rc;

use crate::bookmarks_page::choose_file;
use crate::held::Held;
use crate::pages::{Here, Page};
use crate::passwords::browser_phrase;
use crate::passwords_page::told;
use crate::plate::{self, came, grouped, Line};
use crate::tab::now;

const RECORD: &str = "imports.json";
const KINDS: [(&str, &str); 4] = [("Bookmarks", "bookmark"), ("History", "page"), ("Passwords", "password"), ("Open tabs", "tab")];
const BOOKMARKS: usize = 0;
const HISTORY: usize = 1;
const PASSWORDS: usize = 2;
const TABS: usize = 3;

pub struct Panel {
    here: Here,
    pub root: gtk::Box,
    card: gtk::Box,
    said: gtk::Label,
    go: gtk::Button,
    profiles: Vec<Profile>,
    chosen: Cell<usize>,
    found: RefCell<Option<Rc<Survey>>>,
    want: Cell<[bool; 4]>,
    replace: Cell<bool>,
    /// Told once things were brought.
    pub when_brought: Held<Option<Rc<dyn Fn()>>>,
}

pub fn make(here: Here) -> Page {
    let body = plate::vbox("plate-column", 18);
    body.append(&plate::label("Bring Things Over", "plate-heading"));
    let panel = Panel::new(&here);
    body.append(&panel.root);
    body.append(&plate::words("Passwords go into the desktop's keyring, and are listed at seek://passwords.", "plate-detail"));
    let scroller = plate::column(&body, 600);
    Page::plain(&here, panel, &scroller)
}

impl Panel {
    pub fn new(here: &Here) -> Rc<Self> {
        let panel = Rc::new_cyclic(|panel: &std::rc::Weak<Self>| {
            let root = plate::vbox("", 12);
            let card = plate::vbox("plate-card", 0);
            root.append(&card);
            let foot = gtk::Box::builder().spacing(8).build();
            let said = plate::words("", "plate-detail");
            said.set_hexpand(true);
            foot.append(&said);
            foot.append(&plate::pill("From a File…", clone!(#[strong] here, #[weak] said, move || {
                here.with(|w, tab| choose_file(w, tab, move |text| said.set_label(text)));
            })));
            let go = plate::main_pill("Bring Them In", clone!(#[strong] panel, move || if let Some(panel) = panel.upgrade() { panel.bring() }));
            foot.append(&go);
            root.append(&foot);
            Self {
                here: here.clone(),
                root,
                card,
                said,
                go,
                profiles: importer::profiles(&glib::home_dir()),
                chosen: Cell::new(0),
                found: RefCell::default(),
                want: Cell::new([true, true, true, false]),
                replace: Cell::new(false),
                when_brought: Held::default(),
            }
        });
        if panel.profiles.is_empty() {
            let text = "Brave, Chrome, Edge and Chromium are looked for. Any other can export its bookmarks to a file";
            panel.card.append(&Line::new("No other browser found", text).row);
            panel.go.set_visible(false);
        } else {
            panel.choose(0);
        }
        panel
    }

    fn choose(self: &Rc<Self>, i: usize) {
        self.chosen.set(i);
        self.found.replace(None);
        self.draw();
        let (panel, profile) = (Rc::downgrade(self), self.profiles[i].clone());
        glib::spawn_future_local(async move {
            let found = gio::spawn_blocking(move || importer::survey(&profile)).await;
            if let (Some(panel), Ok(found)) = (panel.upgrade().filter(|p| p.chosen.get() == i), found) {
                panel.found.replace(Some(Rc::new(found)));
                panel.draw();
            }
        });
    }

    /// What was brought before is remembered for each of Seek's own profiles.
    fn record_key(&self) -> String {
        let mine = self.here.both().map(|(_, tab)| tab.profile.key.clone()).filter(|k| !k.is_empty());
        let key = &self.profiles[self.chosen.get()].key;
        mine.map_or(key.clone(), |m| format!("{key} → {m}"))
    }

    fn records(&self) -> Map<String, Value> {
        match self.here.app().and_then(|a| a.read(RECORD)) {
            Some(Value::Object(all)) => all,
            _ => Map::new(),
        }
    }

    /// Whether there is another browser.
    pub fn any(&self) -> bool {
        !self.profiles.is_empty()
    }

    /// Whether anything has come from a browser yet.
    pub fn brought(&self) -> bool {
        !self.records().is_empty()
    }

    fn counts(&self) -> Option<[usize; 4]> {
        self.found.borrow().as_ref().map(|f| [count_bookmarks(&f.bookmarks), f.history.len(), f.passwords, f.tabs.len()])
    }

    fn draw(self: &Rc<Self>) {
        plate::empty(&self.card);
        let panel = self;
        let names: Vec<_> = self.profiles.iter().map(|p| match p.name.as_str() {
            "Default" => p.browser.to_string(),
            name if name == p.browser => p.browser.to_string(),
            name => format!("{} · {name}", p.browser),
        }).collect();
        let before = self.records().remove(&self.record_key()).filter(Value::is_object);
        let counts = self.counts();
        let when = before.as_ref().and_then(|b| b["when"].as_f64()).and_then(|w| glib::DateTime::from_unix_local(w as i64).ok()?.format("%-d %B").ok());
        let detail = match (when, counts) {
            (Some(day), _) => format!("Brought before, on {day}"),
            (None, None) => "Counting…".into(),
            _ => "Its files are only read, never changed".into(),
        };
        let from = plate::dropdown(&names.iter().map(String::as_str).collect::<Vec<_>>(), self.chosen.get(), clone!(#[weak] panel, move |i| {
            crate::actions::later(move || panel.choose(i));
        }));
        self.card.append(&Line::new("From", &detail).end(&from).row);
        for (i, (name, what)) in KINDS.iter().enumerate() {
            let n = counts.map_or(0, |c| c[i]);
            let s = plate::switch(self.want.get()[i] && n > 0, clone!(#[weak] panel, move |on| {
                let mut want = panel.want.get();
                want[i] = on;
                panel.want.set(want);
                panel.ready();
            }));
            s.set_sensitive(n > 0);
            let detail = match (counts, n) {
                (None, _) => String::new(),
                (_, 0) => "None".into(),
                (_, n) => format!("{} {what}{}", grouped(n), if n == 1 { "" } else { "s" }),
            };
            self.card.append(&Line::new(name, &detail).end(&s).row);
        }
        if before.is_some() && self.want.get()[BOOKMARKS] {
            let s = plate::switch(self.replace.get(), clone!(#[weak] panel, move |on| panel.replace.set(on)));
            self.card.append(&Line::new("Replace the bookmarks brought before", "Yours, and those from elsewhere, stay").end(&s).row);
        }
        self.ready();
    }

    fn ready(&self) {
        let any = self.counts().is_some_and(|c| (0..4).any(|i| self.want.get()[i] && c[i] > 0));
        self.go.set_sensitive(any);
    }

    fn bring(self: &Rc<Self>) {
        let (Some((w, tab)), Some(found)) = (self.here.both(), self.found.borrow().clone()) else { return };
        let (app, want, profile) = (&w.app, self.want.get(), self.profiles[self.chosen.get()].clone());
        let mut said = vec![];
        if want[BOOKMARKS] && !found.bookmarks.is_empty() {
            let (new, had) = tab.profile.marks().change(|all| {
                if self.replace.get() {
                    all.drop_from(&profile.key);
                }
                all.merge(found.bookmarks.clone(), Some(&profile.key))
            });
            said.push(came(new, had, "bookmark"));
        }
        if want[HISTORY] && !found.history.is_empty() {
            let new = tab.profile.history().borrow_mut().merge(&found.history);
            said.push(came(new, found.history.len() - new, "page") + " in your history");
        }
        if want[TABS] && !found.tabs.is_empty() {
            for (url, title, pinned) in &found.tabs {
                // Asleep until they're looked at.
                w.add(&json!({"url": url, "title": title, "pinned": pinned, "home": pinned.then_some(url)}), None);
            }
            w.refresh_rows(false);
            app.save_soon();
            let n = found.tabs.len();
            said.push(format!("{n} tab{}, asleep", if n == 1 { "" } else { "s" }));
        }
        let mut records = self.records();
        records.insert(self.record_key(), json!({"when": now()}));
        app.write(RECORD, Value::Object(records), false);
        self.replace.set(false);
        self.draw();
        self.said.set_label(&said.join(" · "));
        if let Some(told) = self.when_brought.get() {
            told();
        }
        if !want[PASSWORDS] || found.passwords == 0 {
            return;
        }
        self.go.set_sensitive(false);
        self.said.set_label(&[said.clone(), vec!["Reading passwords…".into()]].concat().join(" · "));
        let (panel, passwords) = (self.clone(), app.passwords());
        glib::spawn_future_local(async move {
            let read = gio::spawn_blocking(move || importer::read_passwords(&profile, || browser_phrase(profile.browser))).await;
            let (items, missed) = read.unwrap_or_default();
            let mut text = told(&passwords.store.save_many(items).await, "refused by the keyring");
            if missed > 0 {
                text += &format!(", {} couldn't be read", grouped(missed));
            }
            said.push(text);
            panel.said.set_label(&said.join(" · "));
            panel.go.set_sensitive(true);
        });
    }
}
