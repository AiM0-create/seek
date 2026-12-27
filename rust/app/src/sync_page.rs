//! seek://sync: starting it, joining it from another computer, and what goes.

use adw::prelude::*;
use gtk::{gio, glib, glib::clone, Align};
use seek_core::sync::{inside, KEY_FILE};
use std::cell::Cell;
use std::path::Path;
use std::rc::{Rc, Weak};

use crate::actions::later;
use crate::ask::sure;
use crate::held::Held;
use crate::pages::{Here, Page};
use crate::plate::{self, Line};
use crate::sync::{Place, Sync};
use crate::tab::now;

const HIDDEN: &str = "•••••• •••••• •••••• ••••••";

fn ago(when: Option<f64>) -> String {
    let Some(when) = when else { return "Never seen".into() };
    let s = now() - when;
    if s < 90.0 {
        return "Just now".into();
    }
    if s < 5400.0 {
        return format!("{} minutes ago", (s / 60.0).round_ties_even());
    }
    let day = glib::DateTime::from_unix_local(when as i64).and_then(|d| d.format("%-d %B, %H:%M"));
    day.map(Into::into).unwrap_or_default()
}

struct List {
    here: Here,
    sync: Rc<Sync>,
    body: gtk::Box,
    /// Chosen, and in use already: its phrase is asked for.
    folder: Held<Option<String>>,
    /// The phrase.
    shown: Cell<bool>,
    said: Held<String>,
    entry: Held<Option<gtk::Entry>>,
}

pub fn make(here: Here) -> Page {
    let body = plate::vbox("plate-column", 18);
    let scroller = plate::column(&body, 640);
    let page = Rc::new(List {
        here: here.clone(),
        sync: here.app().expect("a page is in a window").sync(),
        body,
        folder: Held::default(),
        shown: Cell::new(false),
        said: Held::default(),
        entry: Held::default(),
    });
    scroller.connect_map(clone!(#[weak] page, move |_| page.fill()));
    page.sync.watchers.add(clone!(#[weak] page, #[upgrade_or] false, move |_| {
        page.soon();
        true
    }));
    #[cfg(feature = "drive")]
    LAST.set(Rc::downgrade(&page));
    Page::plain(&here, page, &scroller)
}

#[cfg(feature = "drive")]
thread_local!(static LAST: std::cell::RefCell<Weak<List>> = const { std::cell::RefCell::new(Weak::new()) });

/// The folder a test chose: there is no window to choose one in.
#[cfg(feature = "drive")]
pub fn choose_for_test(path: &Path) {
    if let Some(page) = LAST.with_borrow(Weak::upgrade) {
        page.take(path);
    }
}

impl List {
    /// Once the press is over: its button goes with what is here now.
    fn soon(self: &Rc<Self>) {
        let page = self;
        later(clone!(#[weak] page, move || if page.body.is_mapped() { page.fill() }));
    }

    fn act(self: &Rc<Self>, act: impl Fn(&Rc<Self>) + 'static) -> impl Fn() + 'static {
        let page = Rc::downgrade(self);
        move || if let Some(page) = Weak::upgrade(&page) { act(&page) }
    }

    fn fill(self: &Rc<Self>) {
        plate::empty(&self.body);
        self.body.append(&plate::label("Sync", "plate-heading"));
        match self.sync.place() {
            Some(place) => self.on(&place),
            None if self.folder.get().is_some() => self.asked(),
            None => self.off(),
        }
        let said = self.said.get();
        if !said.is_empty() {
            self.body.append(&plate::words(&said, "plate-detail"));
        }
    }

    fn card(&self, name: &str, rows: &[gtk::Box]) {
        self.body.append(&plate::label(name, "plate-group"));
        let card = plate::vbox("plate-card", 0);
        rows.iter().for_each(|r| card.append(r));
        self.body.append(&card);
    }

    // -- off -----------------------------------------------------------------------

    fn off(self: &Rc<Self>) {
        let line = Line::new("Use a folder you share already", "One that Google Drive, Dropbox, Nextcloud or Syncthing keeps the same on each \
                                                                computer. Seek writes only encrypted files there");
        let start = plate::main_pill("Choose a Folder…", self.act(|p| p.choose()));
        self.card("Your bookmarks, history and settings on all your computers", &[line.end(&start).row]);
        self.body.append(&plate::words("Choose the same folder on every computer. The first one gives you a phrase, and the others ask for it.",
                                       "plate-detail"));
    }

    fn choose(self: &Rc<Self>) {
        let home = gio::File::for_path(glib::home_dir());
        let (page, dialog) = (self, gtk::FileDialog::builder().title("The folder your computers share").initial_folder(&home).build());
        self.here.with(|w, _| dialog.select_folder(Some(&w.win), None::<&gio::Cancellable>, clone!(#[weak] page, move |folder| {
            if let Some(path) = folder.ok().and_then(|f| f.path()) {
                page.take(&path);
            }
        })));
    }

    fn take(self: &Rc<Self>, path: &Path) {
        self.said.take();
        let named = path.to_string_lossy().into_owned();
        if inside(path).join(KEY_FILE).exists() {
            self.folder.set(Some(named));
            self.fill();
            if let Some(entry) = self.entry.get() {
                entry.grab_focus();
            }
        } else {
            self.begin(named, None);
        }
    }

    fn asked(self: &Rc<Self>) {
        let entry = gtk::Entry::builder().placeholder_text("The phrase from your other computer").width_chars(32).valign(Align::Center).build();
        let join = self.act(|p| p.join());
        entry.connect_activate(move |_| join());
        let line = Line::new("Its phrase", "On your other computer: Settings, Sync, Show").end(&entry);
        self.card("This folder syncs already", &[line.end(&plate::main_pill("Join", self.act(|p| p.join()))).row]);
        self.entry.set(Some(entry));
    }

    fn join(self: &Rc<Self>) {
        let typed = self.entry.get().map(|e| e.text().trim().to_string()).filter(|t| !t.is_empty());
        if let (Some(folder), Some(phrase)) = (self.folder.get(), typed) {
            self.begin(folder, Some(phrase));
        }
    }

    fn begin(self: &Rc<Self>, path: String, phrase: Option<String>) {
        self.said.set("Starting…".into());
        self.soon();
        let (page, sync, new) = (Rc::downgrade(self), self.sync.clone(), phrase.is_none());
        glib::spawn_future_local(async move {
            let done = sync.begin(path, phrase).await;
            let Some(page) = page.upgrade() else { return };
            if done.is_ok() {
                page.folder.take();
                page.shown.set(new); // to be written down, where it is new
            }
            page.said.set(done.err().unwrap_or_default());
            page.soon();
        });
    }

    // -- on --------------------------------------------------------------------------

    fn on(self: &Rc<Self>, place: &Place) {
        let (s, status) = (&self.sync, self.sync.status.get());
        let state = match s.last.get() {
            _ if !status.is_empty() => status,
            Some(last) => format!("Up to date · {}", ago(Some(last))),
            None => "Reading the folder…".into(),
        };
        self.card("Folder", &[Line::new(&place.folder, &state).end(&plate::pill("Sync Now", self.act(|p| p.sync.soon(1)))).row]);
        let (phrase, shown) = (s.phrase.get().unwrap_or_default(), self.shown.get());
        let mut line = Line::new(if shown && !phrase.is_empty() { &phrase } else { HIDDEN },
                                 "Write it down and keep it safe. Whoever has it and the folder can read what is synced");
        if shown {
            line = line.end(&plate::pill("Copy", self.act(|p| p.copy())));
        }
        let show = plate::pill(if shown { "Hide" } else { "Show" }, self.act(|p| {
            p.shown.set(!p.shown.get());
            p.soon();
        }));
        self.card("To join from another computer", &[line.end(&show).row]);
        let switch = |what: &'static str| plate::switch(s.includes(what), clone!(#[weak] s, move |on| s.include(what, on)));
        self.card("What goes", &[
            Line::new("Bookmarks and settings", "How much memory tabs may use, and folders, stay each computer's own").row,
            Line::new("History", "Clearing it here clears it on all of them").end(&switch("history")).row,
            Line::new("Passwords", "From this computer's keyring to the others'. Turn it on for each").end(&switch("passwords")).row,
        ]);
        let mut others: Vec<_> = s.computers().iter().map(|(name, when)| Line::new(name, &ago(*when)).row).collect();
        if others.is_empty() {
            others.push(Line::new("None yet", "Choose the same folder in Seek on another one").row);
        }
        self.card("Your other computers", &others);
        let end = plate::pill("Stop on This Computer…", self.act(|p| p.stop()));
        end.set_halign(Align::Start);
        self.body.append(&end);
    }

    fn copy(&self) {
        self.here.with(|w, _| {
            w.win.clipboard().set_text(&self.sync.phrase.get().unwrap_or_default());
            w.toast("Phrase copied");
        });
    }

    fn stop(self: &Rc<Self>) {
        let page = self;
        let stop = clone!(#[weak] page, move || {
            page.shown.set(false);
            page.sync.stop();
        });
        let text = "What is on this computer stays. Your other computers go on without it.";
        self.here.with(|w, _| sure(&w.win, "Stop syncing here?", text, "Stop", stop));
    }
}
