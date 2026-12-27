//! The application: windows, the session, and what every window shares.

use adw::prelude::*;
use gtk::{gdk, gio, glib, glib::clone};
use seek_core::history::History;
use seek_core::storage::{Folders, Settings, Store, Zoom};
use seek_core::{address, loadqueue, memory, session};
use serde_json::Value;
use std::cell::{Cell, OnceCell, RefCell};
use std::collections::{BTreeMap, BTreeSet};
use std::os::unix::process::CommandExt;
use std::rc::Rc;
use std::time::Duration;

use crate::downloads::Downloads;
use crate::engine::{host_of, Engine};
use crate::field::Mode;
use crate::held::Held;
use crate::permissions::Permissions;
use crate::settings::{hidden_from, zooms_from};
use crate::shield::Shield;
use crate::tab::Tab;
use crate::window::Window;

const SAVE_DELAY: Duration = Duration::from_millis(1500);

pub struct App {
    pub gtk: adw::Application,
    pub settings: RefCell<Settings>,
    pub history: RefCell<History>,
    pub engine: Engine,
    pub shield: Rc<Shield>,
    /// Whose turn it is to load (sleeper.rs).
    pub queue: RefCell<loadqueue::LoadQueue>,
    pub looking: Cell<bool>,
    /// Tabs are being put to sleep.
    pub at_it: Cell<bool>,
    pub downloads: Downloads,
    pub permissions: Permissions,
    /// What you've hidden: site to selectors.
    pub hidden: Held<BTreeMap<String, Vec<String>>>,
    pub zooms: RefCell<Zoom>,
    /// The tab in which something to hide is being picked.
    pub picking: Cell<Option<u64>>,
    pub told_camera: Held<BTreeSet<String>>,
    /// Hosts found to have no https, until Seek quits.
    pub http_only: Held<BTreeSet<String>>,
    pub store: RefCell<Store>,
    pub folders: Folders,
    pub windows: Held<Vec<Rc<Window>>>,
    /// Start again once it has quit.
    pub again: Cell<bool>,
    saving: Cell<bool>,
    quitting: Cell<bool>,
}

pub fn run() -> glib::ExitCode {
    let gtk = adw::Application::builder().application_id("io.github.seek.Rust").flags(gio::ApplicationFlags::HANDLES_OPEN).build();
    let app = Rc::new(OnceCell::<Rc<App>>::new());
    gtk.connect_startup(clone!(#[strong] app, move |gtk| match App::new(gtk) {
        Ok(new) => {
            let new = Rc::new(new);
            new.shield.start(new.number("adblock_refresh_days"));
            new.watch_memory();
            new.begin();
            let _ = app.set(new);
        }
        Err(e) => {
            eprintln!("seek: can't start: {e}");
            gtk.quit();
        }
    }));
    gtk.connect_activate(clone!(#[strong] app, move |_| if let Some(app) = app.get() { app.activate() }));
    gtk.connect_open(clone!(#[strong] app, move |_, files, _| if let Some(app) = app.get() { app.open(files) }));
    let code = gtk.run();
    if app.get().is_some_and(|app| app.again.get()) {
        if let Ok(seek) = std::env::current_exe() {
            let trouble = std::process::Command::new(seek).exec(); // comes back only if it fails
            eprintln!("seek: couldn't start again: {trouble}");
        }
    }
    code
}

impl App {
    fn new(gtk: &adw::Application) -> Result<Self, Box<dyn std::error::Error>> {
        glib::set_application_name("Seek");
        let folders = Folders::new()?;
        let store = Store::default();
        let settings = Settings::parse(store.read(&folders.config.join("settings.json")));
        let css = gtk::CssProvider::new();
        css.load_from_string(include_str!("../../../seek/style.css"));
        if let Some(display) = gdk::Display::default() {
            gtk::style_context_add_provider_for_display(&display, &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);
        }
        let shield = Shield::new(&folders.data, &store, settings.values["block_ads"] == Value::Bool(true))?;
        Ok(Self {
            gtk: gtk.clone(),
            history: RefCell::new(History::open(&folders.data.join("history.sqlite"))?),
            engine: Engine::new(&folders, &settings, shield.clone()),
            shield,
            queue: RefCell::new(loadqueue::LoadQueue::new(loadqueue::turns())),
            looking: Cell::new(false),
            at_it: Cell::new(false),
            settings: RefCell::new(settings),
            downloads: Downloads::default(),
            permissions: Permissions::default(),
            hidden: Held::new(hidden_from(store.read(&folders.data.join("hidden.json")))),
            zooms: RefCell::new(zooms_from(store.read(&folders.data.join("zoom.json")))),
            picking: Cell::new(None),
            told_camera: Held::default(),
            http_only: Held::default(),
            again: Cell::new(false),
            store: RefCell::new(store),
            folders,
            windows: Held::default(),
            saving: Cell::new(false),
            quitting: Cell::new(false),
        })
    }

    /// What it hears, and the settings that are at work from the start.
    fn begin(self: &Rc<Self>) {
        let app = self;
        self.read_downloads();
        self.engine.session.connect_download_started(clone!(#[weak] app, move |_, download| app.download_started(download, false)));
        self.engine.content.heard.set(Some(Rc::new(clone!(#[weak] app, move |said: &str| app.heard(said)))));
        for key in ["theme", "colour_help", "strong_contrast", "underline_links"] {
            self.setting_came(key);
        }
        if self.is_on("less_motion") {
            self.setting_came("less_motion");
        }
    }

    fn activate(self: &Rc<Self>) {
        if let Some(w) = self.front() {
            return w.win.present();
        }
        if !self.restore() {
            self.fresh_window();
        }
    }

    fn open(self: &Rc<Self>, files: &[gio::File]) {
        let w = self.front().or_else(|| self.restore().then(|| self.front()).flatten()).unwrap_or_else(|| self.new_window());
        for (i, file) in files.iter().enumerate() {
            w.open_tab(&file.uri(), i + 1 == files.len());
        }
        w.win.present();
    }

    pub fn front(&self) -> Option<Rc<Window>> {
        let windows = self.windows.get();
        windows.iter().find(|w| w.win.is_active()).or(windows.last()).cloned()
    }

    pub fn new_window(self: &Rc<Self>) -> Rc<Window> {
        let w = Window::new(self);
        self.quitting.set(false);
        w.win.connect_is_active_notify(|win| if !win.is_active() { memory::trim_if_grown() });
        self.windows.update(|all| all.push(w.clone()));
        w
    }

    /// An empty one, ready to type in.
    pub fn fresh_window(self: &Rc<Self>) {
        let w = self.new_window();
        w.win.present();
        w.field.open(Mode::New);
    }

    /// The window is going. The last one's tabs are what comes back next time.
    pub fn closing(self: &Rc<Self>, w: &Rc<Window>) {
        if self.windows.get().len() == 1 && !self.quitting.get() {
            self.save();
            self.quitting.set(true);
        }
        self.windows.update(|all| all.retain(|x| !Rc::ptr_eq(x, w)));
        for tab in w.tabs.take() {
            w.drop_view(&tab);
        }
        self.save_soon();
    }

    pub fn quit(self: &Rc<Self>) {
        if !self.quitting.get() {
            self.save();
            self.quitting.set(true);
        }
        self.gtk.quit();
    }

    // -- the session ------------------------------------------------------------------

    fn restore(self: &Rc<Self>) -> bool {
        if self.settings.borrow().values["restore_session"] != Value::Bool(true) {
            return false;
        }
        let stored = self.store.borrow().read(&self.folders.data.join("session.json"));
        let windows = session::parse_session(&stored.unwrap_or_default());
        for record in &windows {
            let w = self.new_window();
            w.restore(record);
            w.win.present();
        }
        !windows.is_empty()
    }

    pub fn save_soon(self: &Rc<Self>) {
        if !self.saving.replace(true) {
            glib::timeout_add_local_once(SAVE_DELAY, clone!(#[weak(rename_to = app)] self, move || {
                app.saving.set(false);
                app.save();
            }));
        }
    }

    fn save(&self) {
        if self.quitting.get() {
            return;
        }
        let windows: Vec<_> = self.windows.get().iter().map(|w| w.record()).collect();
        self.store.borrow_mut().write(&self.folders.data.join("session.json"), session::session_record(windows), true);
    }

    pub fn number(&self, key: &str) -> f64 {
        self.settings.borrow().values.get(key).and_then(|v| v.as_f64()).unwrap_or(0.0)
    }

    pub fn all_tabs(&self) -> Vec<(Rc<Window>, Rc<Tab>)> {
        self.windows.get().iter().flat_map(|w| w.tabs.get().into_iter().map(|t| (w.clone(), t))).collect()
    }

    /// The tab with this id and its window, unless it was closed.
    pub fn find(&self, id: u64) -> Option<(Rc<Window>, Rc<Tab>)> {
        self.all_tabs().into_iter().find(|(_, t)| t.id == id)
    }

    pub fn search_name(&self) -> String {
        let settings = self.settings.borrow();
        let engine = settings.values["search_engine"].as_str().unwrap_or("brave");
        match engine {
            "duckduckgo" => "DuckDuckGo".into(),
            e if e.contains("://") => host_of(e),
            e => e.chars().take(1).flat_map(char::to_uppercase).chain(e.chars().skip(1)).collect(),
        }
    }
}

/// What to say when a page didn't come: the reason in plain words, and a way on.
pub fn failed(uri: &str, reason: &str) -> String {
    let safe = |t: &str| glib::markup_escape_text(t).to_string();
    let host = safe(&match host_of(uri) {
        h if h.is_empty() => uri.to_string(),
        h => h,
    });
    let offline = !gio::NetworkMonitor::default().is_network_available() && !address::is_local(&host_of(uri));
    let (title, words) = if offline {
        ("You're offline", "Check your Wi-Fi or cable, then try again.".into())
    } else if reason.contains("resolving") {
        ("Can't find this site", format!("There's nothing at <b>{host}</b>. Check the address for a typing mistake."))
    } else {
        ("This site didn't answer", format!("<b>{host}</b> may be down, or busy. Try again in a moment."))
    };
    format!(
        r#"<!doctype html><meta name="color-scheme" content="light dark"><title>{title}</title>
<body style="background:light-dark(#fff,#1c1c1c);font:16px system-ui;display:grid;place-content:center;height:90vh;text-align:center">
<h1 style="font-size:22px;margin:0 0 .4em">{title}</h1><p style="margin:0;opacity:.7">{words}</p>
<p style="margin:0"><a href="{}" style="display:inline-block;margin-top:1.4em;padding:.5em 1.2em;border-radius:99px;text-decoration:none;background:light-dark(#1c1c1c,#f0f0f0);color:light-dark(#fff,#1c1c1c)">Try Again</a></p>
<p style="margin:2em 0 0;opacity:.45;font-size:12px">{}</p>"#,
        safe(uri),
        safe(reason)
    )
}
