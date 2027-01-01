//! The application: windows, the session, and what every window shares.

use adw::prelude::*;
use gtk::{gdk, gio, glib, glib::clone};
use seek_core::spaces::{self, Spaces};
use seek_core::storage::{Folders, Settings, Store};
use seek_core::{address, loadqueue, memory, session};
use serde_json::{Value};
use std::cell::{Cell, OnceCell, RefCell};
use std::collections::{BTreeMap, BTreeSet};
use std::os::unix::process::CommandExt;
use std::rc::Rc;
use std::time::Duration;

use crate::downloads::Downloads;
use crate::engine::{host_of, Engine};
use crate::field::Mode;
use crate::held::Held;
use crate::boards::Shelf;
use crate::llm::Models;
use crate::news;
use crate::passwords::Passwords;
use crate::cookies::last_look;
use crate::dusk::Dusk;
use crate::float::Floating;
use crate::profile::Profile;
use crate::settings::hidden_from;
use crate::shield::Shield;
use crate::tab::Tab;
use crate::timer::Timer;
use crate::update::{self, Updates};
use crate::sync::{self, Sync};
use crate::watchers::Watchers;
use crate::window::Window;

const SAVE_DELAY: u64 = 1500;

pub struct App {
    pub gtk: adw::Application,
    pub settings: RefCell<Settings>,
    pub engine: Engine,
    pub shield: Rc<Shield>,
    /// Whose turn it is to load (sleeper.rs).
    pub queue: RefCell<loadqueue::LoadQueue>,
    pub looking: Cell<bool>,
    /// Tabs are being put to sleep.
    pub at_it: Cell<bool>,
    pub downloads: Downloads,
    pub spaces: RefCell<Spaces>,
    pub spaces_watchers: Watchers,
    /// By their key; made the first time.
    pub profiles: Held<BTreeMap<String, Rc<Profile>>>,
    /// The private windows', for as long as there is one.
    pub private: Held<Option<Rc<Profile>>>,
    pub floating: Held<Option<Floating>>,
    pub dusk: Dusk,
    pub translator: crate::translate::Translator,
    boards: OnceCell<Rc<Shelf>>,
    passwords: OnceCell<Rc<Passwords>>,
    models: OnceCell<Rc<Models>>,
    sync: OnceCell<Rc<Sync>>,
    updates: OnceCell<Rc<Updates>>,
    /// What you've hidden: site to selectors.
    pub hidden: Held<BTreeMap<String, Vec<String>>>,
    /// The tab in which something to hide is being picked.
    pub picking: Cell<Option<u64>>,
    pub told_camera: Held<BTreeSet<String>>,
    pub store: RefCell<Store>,
    pub folders: Folders,
    pub windows: Held<Vec<Rc<Window>>>,
    /// Start again once it has quit.
    pub again: Cell<bool>,
    saving: Timer,
    quitting: Cell<bool>,
    restoring: Cell<bool>,
    /// An ordinary window has opened: the session is ours to write.
    had_main: Cell<bool>,
    /// Seek has started itself again: the tabs come back whatever Settings says.
    came_again: bool,
}

/// A test's Seek runs beside any other.
const FLAGS: gio::ApplicationFlags =
    if cfg!(feature = "drive") { gio::ApplicationFlags::HANDLES_OPEN.union(gio::ApplicationFlags::NON_UNIQUE) } else { gio::ApplicationFlags::HANDLES_OPEN };

pub fn run() -> glib::ExitCode {
    let gtk = adw::Application::builder().application_id("io.github.seek.Browser").flags(FLAGS).build();
    let app = Rc::new(OnceCell::<Rc<App>>::new());
    gtk.connect_startup(clone!(#[strong] app, move |gtk| match App::new(gtk) {
        Ok(new) => {
            let new = Rc::new(new);
            new.shield.start(new.number("adblock_refresh_days"));
            new.watch_memory();
            new.begin();
            #[cfg(feature = "drive")]
            crate::drive::start(&new);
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
    if app.get().is_none() {
        update::went_well(false); // it only told the Seek that is open
    } else if code == glib::ExitCode::SUCCESS {
        update::went_well(true);
    }
    if app.get().is_some_and(|app| app.again.get()) {
        if let Ok(seek) = std::env::current_exe() {
            let trouble = std::process::Command::new(seek).env("SEEK_AGAIN", "1").exec(); // comes back only if it fails
            eprintln!("seek: couldn't start again: {trouble}");
        }
    }
    code
}

impl App {
    fn new(gtk: &adw::Application) -> Result<Self, Box<dyn std::error::Error>> {
        glib::set_application_name("Seek");
        // GTK would add this to the icon theme, throwing it away and loading it again.
        gtk.set_resource_base_path(None);
        let folders = Folders::new()?;
        let mut store = Store::default();
        store.sync_base = Some(folders.data.join(sync::BASE));
        let settings = Settings::parse(store.read(&folders.config.join("settings.json")));
        let css = gtk::CssProvider::new();
        css.load_from_string(include_str!("../../../seek/style.css"));
        // The icons Seek is drawn for. GTK keeps a list of every icon a theme has: 9 MB for
        // one that dresses all programs.
        if let Some(s) = gtk::Settings::default().filter(|_| std::path::Path::new("/usr/share/icons/Adwaita/index.theme").exists()) {
            s.set_gtk_icon_theme_name(Some("Adwaita"));
        }
        if let Some(display) = gdk::Display::default() {
            gtk::style_context_add_provider_for_display(&display, &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);
        }
        let shield = Shield::new(&folders.data, &store, settings.values["block_ads"] == Value::Bool(true))?;
        Ok(Self {
            gtk: gtk.clone(),
            engine: Engine::new(&settings, shield.clone()),
            shield,
            queue: RefCell::new(loadqueue::LoadQueue::new(loadqueue::turns())),
            looking: Cell::new(false),
            at_it: Cell::new(false),
            settings: RefCell::new(settings),
            downloads: Downloads::default(),
            spaces: RefCell::new(Spaces::parse(store.read(&folders.data.join("spaces.json")).as_ref())),
            spaces_watchers: Watchers::default(),
            profiles: Held::default(),
            private: Held::default(),
            floating: Held::default(),
            dusk: Dusk::default(),
            translator: Default::default(),
            boards: OnceCell::new(),
            passwords: OnceCell::new(),
            models: OnceCell::new(),
            sync: OnceCell::new(),
            updates: OnceCell::new(),
            hidden: Held::new(hidden_from(store.read(&folders.data.join("hidden.json")))),
            picking: Cell::new(None),
            told_camera: Held::default(),
            again: Cell::new(false),
            store: RefCell::new(store),
            folders,
            windows: Held::default(),
            saving: Timer::default(),
            quitting: Cell::new(false),
            restoring: Cell::new(false),
            had_main: Cell::new(false),
            came_again: std::env::var_os("SEEK_AGAIN").is_some(),
        })
    }

    /// What it hears, and the settings that are at work from the start.
    fn begin(self: &Rc<Self>) {
        let app = self;
        std::env::remove_var("SEEK_AGAIN");
        // Logging out and shutting down are quitting, with everything kept.
        for sig in [libc::SIGTERM, libc::SIGHUP, libc::SIGINT] {
            on_signal(sig, clone!(#[weak] app, move || app.quit()));
        }
        self.store.borrow_mut().on_trouble = Some(Box::new(clone!(#[weak] app, move |text: &str| app.cant_save(text))));
        self.empty_covers();
        self.clear_gone();
        self.read_downloads();
        self.engine.content.heard.set(Some(Rc::new(clone!(#[weak] app, move |said: &str| app.heard(said)))));
        let own = Rc::downgrade(self);
        adw::StyleManager::default().connect_dark_notify(move |_| if let Some(app) = own.upgrade() { app.dusk.refresh(&app) });
        for key in ["theme", "colour_help", "strong_contrast", "underline_links", "glass"] {
            self.setting_came(key);
        }
        if self.is_on("less_motion") {
            self.setting_came("less_motion");
        }
        self.updates();
    }

    /// Said once in a while: with a full disk every save fails.
    fn cant_save(self: &Rc<Self>, text: &str) {
        thread_local!(static SAID: Cell<Option<std::time::Instant>> = const { Cell::new(None) });
        if SAID.get().is_none_or(|at| at.elapsed() > Duration::from_secs(60)) {
            SAID.set(Some(std::time::Instant::now()));
            let (app, text) = (self, text.to_string());
            crate::actions::later(clone!(#[weak] app, move || app.toast(&text)));
        }
    }

    pub fn boards(self: &Rc<Self>) -> Rc<Shelf> {
        self.boards.get_or_init(|| Shelf::new(self)).clone()
    }

    pub fn models(self: &Rc<Self>) -> Rc<Models> {
        self.models.get_or_init(|| Models::new(self)).clone()
    }

    pub fn updates(self: &Rc<Self>) -> Rc<Updates> {
        self.updates.get_or_init(|| Updates::new(self)).clone()
    }

    pub fn sync(self: &Rc<Self>) -> Rc<Sync> {
        self.sync.get_or_init(|| Sync::new(self)).clone()
    }

    /// Sync is told, where it is on.
    pub fn tell_sync(&self, key: &str) {
        if let Some(sync) = self.sync.get() {
            sync.setting_changed(key);
        }
    }

    pub fn passwords(self: &Rc<Self>) -> Rc<Passwords> {
        self.passwords.get_or_init(|| Passwords::new(self)).clone()
    }

    pub fn empty_covers(&self) {
        let _ = std::fs::remove_dir_all(self.folders.cache.join("covers"));
    }

    // -- spaces and their profiles ------------------------------------------------------

    /// The folders of profiles deleted last time, which were still in use then.
    fn clear_gone(&self) {
        if self.spaces.borrow().gone.is_empty() {
            return;
        }
        for key in std::mem::take(&mut self.spaces.borrow_mut().gone) {
            if let Some((data, cache)) = spaces::folders(&self.folders, &key).filter(|_| !key.is_empty()) {
                let _ = (std::fs::remove_dir_all(data), std::fs::remove_dir_all(cache));
            }
        }
        self.save_spaces();
    }

    fn save_spaces(&self) {
        let record = self.spaces.borrow().record();
        self.write("spaces.json", record, true);
    }

    /// `act` on them, then keep them and show them again wherever they are.
    pub fn change_spaces<R>(self: &Rc<Self>, act: impl FnOnce(&mut Spaces) -> R) -> R {
        let said = act(&mut self.spaces.borrow_mut());
        self.save_spaces();
        for w in self.windows.get().iter().filter(|w| !w.space.get().is_empty()) {
            w.spaces_changed();
        }
        self.spaces_watchers.tell("spaces");
        said
    }

    /// The profile of that name, made the first time; None if it's gone.
    pub fn profile_named(self: &Rc<Self>, key: &str) -> Option<Rc<Profile>> {
        if let Some(profile) = self.profiles.get().remove(key) {
            return Some(profile);
        }
        if !key.is_empty() && self.spaces.borrow().using(key).is_empty() {
            return None;
        }
        let profile = Profile::new(self, key, false);
        self.profiles.update(|all| all.insert(key.into(), profile.clone()));
        Some(profile)
    }

    /// The first.
    pub fn profile(self: &Rc<Self>) -> Rc<Profile> {
        self.profile_named("").expect("it is always there")
    }

    pub fn profile_of(self: &Rc<Self>, space: &str) -> Option<Rc<Profile>> {
        let key = self.spaces.borrow().get(space)?.profile.clone();
        self.profile_named(&key)
    }

    pub fn profile_of_first(self: &Rc<Self>) -> Rc<Profile> {
        let first = self.spaces.borrow().list[0].id.clone();
        self.profile_of(&first).unwrap_or_else(|| self.profile())
    }

    /// Its tabs close in every window, and what only it used is erased.
    pub fn delete_space(self: &Rc<Self>, space: &str) {
        if !self.spaces.borrow().several() {
            return;
        }
        let Some(profile) = self.profile_of(space) else { return };
        for w in self.windows.get() {
            let shows_it = w.little && self.spaces.borrow().using(&w.profile.get().key).iter().all(|s| s.id == space);
            if shows_it && !w.profile.get().private {
                w.win.close();
            } else {
                w.drop_space(space);
            }
        }
        if self.change_spaces(|all| all.remove(space)) == Some(true) {
            if !profile.key.is_empty() {
                self.profiles.update(|all| all.remove(&profile.key));
            }
            profile.erase();
        }
        self.save_soon();
    }

    // -- windows --------------------------------------------------------------------------

    fn activate(self: &Rc<Self>) {
        if let Some(w) = self.main_windows(false).last() {
            return w.win.present();
        }
        if !self.restore() {
            let w = self.new_window(false);
            if self.settings.borrow().first_run && std::env::var_os("SEEK_NO_WELCOME").is_none() {
                w.open_page("welcome");
            } else {
                w.field.open(Mode::New);
            }
        }
        let app = self;
        glib::timeout_add_local_once(Duration::from_secs(3), crate::early::shown);
        glib::timeout_add_local_once(Duration::from_millis(1500), clone!(#[weak] app, move || app.tell_news()));
        glib::timeout_add_local_once(Duration::from_secs(3), clone!(#[weak] app, move || app.wake_sync()));
    }

    fn open(self: &Rc<Self>, files: &[gio::File]) {
        for (i, file) in files.iter().enumerate() {
            let url = file.uri();
            if self.is_on("little_window") && url.starts_with("http") {
                self.little_window(&url).win.present();
            } else {
                let w = self.main_window(None);
                w.open_tab(&url, i + 1 == files.len()); // the others open behind it, and load in turn
                w.win.present();
            }
        }
    }

    pub fn front(&self) -> Option<Rc<Window>> {
        let windows = self.windows.get();
        windows.iter().find(|w| w.win.is_active()).or(windows.last()).cloned()
    }

    /// These tabs are gone, or are being put off: none of them loads next.
    pub fn leave_queue(&self, tab: &Rc<Tab>) {
        self.queue.borrow_mut().done(tab.id);
    }

    pub fn main_windows(&self, private: bool) -> Vec<Rc<Window>> {
        self.windows.get().into_iter().filter(|w| !w.little && w.profile.get().private == private).collect()
    }

    /// The window for something kept or opened from a little one: the last ordinary
    /// one, last time's, or a new one.
    pub fn main_window(self: &Rc<Self>, profile: Option<&Rc<Profile>>) -> Rc<Window> {
        let private = profile.is_some_and(|p| p.private);
        let last = || self.main_windows(private).pop();
        last().or_else(|| if !private && self.restore() { last() } else { None }).unwrap_or_else(|| self.window(private, None))
    }

    /// One as big as the one it's opened from.
    pub fn new_window(self: &Rc<Self>, private: bool) -> Rc<Window> {
        let front = self.front();
        let w = self.window(private, None);
        if let Some(front) = front.filter(|f| !f.little) {
            let (width, height) = front.win.default_size();
            w.win.set_default_size(width, height);
            if front.win.is_maximized() {
                w.win.maximize();
            }
        }
        w.win.present();
        if private || !self.main_windows(false).is_empty() {
            w.show_nothing();
            w.field.open(Mode::New);
        }
        w
    }

    /// One not shown yet.
    pub fn window(self: &Rc<Self>, private: bool, space: Option<&str>) -> Rc<Window> {
        if private {
            let profile = self.private.get().unwrap_or_else(|| Profile::new(self, "", true));
            self.private.set(Some(profile.clone()));
            return self.add_window(&profile, "", false);
        }
        let front = self.front().map(|w| w.space.get());
        let wanted = space.map(String::from).or(front).unwrap_or_default();
        let id = {
            let spaces = self.spaces.borrow();
            spaces.get(&wanted).unwrap_or(&spaces.list[0]).id.clone()
        };
        let profile = self.profile_of(&id).unwrap_or_else(|| self.profile());
        self.quitting.set(false); // an ordinary window again: keep saving
        self.had_main.set(true);
        self.add_window(&profile, &id, false)
    }

    pub fn add_window(self: &Rc<Self>, profile: &Rc<Profile>, space: &str, little: bool) -> Rc<Window> {
        let w = Window::new(self, profile, space, little);
        w.win.connect_is_active_notify(|win| if !win.is_active() { memory::trim_if_grown() });
        self.windows.update(|all| all.push(w.clone()));
        w
    }

    /// The window is going, its tabs still as they were. The last ordinary one's are
    /// what comes back next time.
    pub fn closing(self: &Rc<Self>, w: &Rc<Window>) {
        w.keep_size();
        let mains = self.main_windows(false);
        if mains.len() == 1 && Rc::ptr_eq(&mains[0], w) {
            self.save();
            self.quitting.set(true);
        }
        if self.floating.get().is_some_and(|f| f.tab.window().is_some_and(|x| Rc::ptr_eq(&x, w))) {
            self.unfloat(false);
        }
        self.windows.update(|all| all.retain(|x| !Rc::ptr_eq(x, w)));
        let private = w.profile.get().private;
        if private && !self.windows.get().iter().any(|x| x.profile.get().private) {
            self.private.set(None); // everything private goes with it
            self.forget_private();
        }
        if !self.quitting.get() && !private && !w.little {
            self.save();
        }
        if self.windows.get().is_empty() {
            // Unless a window has opened since (a link handed over just now).
            self.go(|app| app.windows.get().is_empty());
        }
    }

    pub fn quit(self: &Rc<Self>) {
        self.save();
        self.quitting.set(true);
        self.unfloat(false);
        self.go(|_| true);
    }

    /// Quit once the session cookies set last are written, if `still` says so by then.
    fn go(self: &Rc<Self>, still: fn(&App) -> bool) {
        let hold = self.gtk.hold(); // with its last window gone, GTK would end it here
        let app = self.clone();
        let jars = self.profiles.get().values().filter_map(|p| p.jar.clone()).collect();
        last_look(jars, move || crate::actions::later(move || {
            if still(&app) {
                app.empty_covers(); // no pictures of pages left behind
                app.gtk.quit();
            }
            drop(hold);
        }));
    }

    // -- the session ------------------------------------------------------------------

    fn restore(self: &Rc<Self>) -> bool {
        if !self.is_on("restore_session") && !self.came_again {
            return false;
        }
        let windows = session::parse_session(&self.read("session.json").unwrap_or_default());
        self.restoring.set(true);
        for record in &windows {
            self.window(false, record["space"].as_str()).restore(record);
        }
        self.restoring.set(false);
        !windows.is_empty()
    }

    pub fn save_soon(self: &Rc<Self>) {
        if !self.saving.is_running() && !self.quitting.get() && !self.restoring.get() {
            let app = self;
            self.saving.start(SAVE_DELAY, clone!(#[weak] app, move || app.save_session(false)));
        }
    }

    pub fn save(&self) {
        self.save_session(true);
    }

    /// `now`: on the disk before this is over.
    fn save_session(&self, now: bool) {
        self.saving.stop();
        if !self.had_main.get() || self.quitting.get() {
            return; // only links from other apps so far: last time's session stands
        }
        let windows: Vec<_> = self.main_windows(false).iter().filter(|w| !w.all_tabs().is_empty()).map(|w| w.record()).collect();
        let record = session::session_record(windows);
        if now {
            self.write("session.json", record, true);
        } else {
            self.store.borrow_mut().write_behind(&self.folders.data.join("session.json"), record);
        }
    }

    pub fn number(&self, key: &str) -> f64 {
        self.settings.borrow().values.get(key).and_then(|v| v.as_f64()).unwrap_or(0.0)
    }

    /// Every window's, its other spaces' and its Peek's too.
    pub fn all_tabs(&self) -> Vec<(Rc<Window>, Rc<Tab>)> {
        let all = |w: &Rc<Window>| w.all_tabs().into_iter().chain(w.extras.peek.tab()).map(|t| (w.clone(), t)).collect::<Vec<_>>();
        self.windows.get().iter().flat_map(all).collect()
    }

    /// The tab with this id and its window, unless it was closed.
    pub fn find(&self, id: u64) -> Option<(Rc<Window>, Rc<Tab>)> {
        self.all_tabs().into_iter().find(|(_, t)| t.id == id)
    }

    fn tell_news(self: &Rc<Self>) {
        if let Some(w) = self.main_windows(false).last() {
            if news::due(self) {
                news::show(&w.win);
            }
        }
    }
    fn wake_sync(self: &Rc<Self>) {
        if self.folders.data.join("sync.json").exists() {
            self.sync().wake();
        }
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
/// Why a page isn't there: somebody stopped it.
pub const STOPPED: &str = "Stopped";

pub fn failed(uri: &str, reason: &str) -> String {
    let safe = |t: &str| glib::markup_escape_text(t).to_string();
    let host = safe(&match host_of(uri) {
        h if h.is_empty() => uri.to_string(),
        h => h,
    });
    let offline = !gio::NetworkMonitor::default().is_network_available() && !address::is_local(&host_of(uri));
    let (title, words) = if reason == STOPPED {
        ("Stopped", format!("You stopped <b>{host}</b> before it came."))
    } else if offline {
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

/// Once `sig` comes, from the main loop: a handler of its own could do next to nothing.
fn on_signal(sig: i32, act: impl FnOnce() + 'static) {
    type Act = Option<Box<dyn FnOnce()>>;
    unsafe extern "C" {
        fn g_unix_signal_add(sig: i32, handler: unsafe extern "C" fn(*mut libc::c_void) -> i32, data: *mut libc::c_void) -> u32;
    }
    unsafe extern "C" fn came(data: *mut libc::c_void) -> i32 {
        // SAFETY: `data` is the box made below, never freed.
        if let Some(act) = unsafe { &mut *data.cast::<Act>() }.take() {
            act();
        }
        1 // and any more of them do nothing
    }
    let act: Box<Act> = Box::new(Some(Box::new(act)));
    // SAFETY: the handler runs on this thread, in the main loop, with a box that stays.
    unsafe { g_unix_signal_add(sig, came, Box::into_raw(act).cast()) };
}
