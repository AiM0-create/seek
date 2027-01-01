//! Seek kept up to date by itself: once a day it asks GitHub for the newest release,
//! and gets it in the background if it is signed with Seek's key. It is used from the next start.
//! What is asked says nothing of who asks, nor which Seek they have.
//!
//! seek_core::update decides; release.sh makes and signs the releases.

use adw::prelude::*;
use gtk::{gio, glib, glib::clone, Align, Orientation};
use seek_core::storage::Folders;
use seek_core::update::{self, Package};
use soup::prelude::*;
use std::cell::{Cell, RefCell};
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::rc::{Rc, Weak};
use std::time::{Duration, Instant, SystemTime};

use crate::app::App;
use crate::held::Held;
use crate::plate;
use crate::timer::Timer;
use crate::watchers::Watchers;

/// The public half of the key releases are signed with; empty until there is one.
const KEY: &str = include_str!("../../../data/update-key.txt");
const FROM: &str = "https://github.com/AiM0-create/seek/releases/latest/download";
const SAYS: &str = "seek-update.json";
const ENV: &str = "SEEK_UPDATED"; // the folder of the one that runs, told by the one that started it
const DAY: u64 = 24 * 60 * 60;
const FIRST_MS: u64 = 60_000; // after the start, out of its way
const AGAIN_MS: u64 = 60 * 60 * 1000;
const MOST_SAID: usize = 64 << 10;
const MOST: usize = 200 << 20;
const TRIAL: Duration = Duration::from_secs(15);
const WELL: Duration = Duration::from_secs(3);

/// A test has a key, a place and a version of its own.
fn own(name: &str, usual: &str) -> String {
    let said = if cfg!(feature = "drive") { std::env::var(name).ok() } else { None };
    said.unwrap_or_else(|| usual.trim().into())
}

pub fn version() -> String {
    own("SEEK_VERSION", env!("CARGO_PKG_VERSION"))
}

fn folder(folders: &Folders) -> PathBuf {
    folders.data.join("updates")
}

thread_local!(static RUNS_FROM: RefCell<Option<PathBuf>> = const { RefCell::new(None) });

/// Before anything else: a newer Seek that came takes over. Comes back where there is none.
pub fn hand_over(words: &[String]) {
    if let Some(from) = std::env::var_os(ENV) {
        std::env::remove_var(ENV);
        RUNS_FROM.replace(Some(from.into()));
    }
    let Ok(folders) = Folders::new() else { return };
    while let Some(to) = update::choose(&folder(&folders), &version(), std::process::id()) {
        let trouble = Command::new(to.join("seek")).args(words).env(ENV, &to).exec(); // comes back only if it fails
        eprintln!("seek: the update in {} doesn't start: {trouble}", to.display());
        update::doesnt_start(&to);
    }
}

/// `seen`: its window was there.
pub fn went_well(seen: bool) {
    if let Some(from) = RUNS_FROM.with_borrow(Clone::clone) {
        update::went_well(&from, seen);
    }
}

#[derive(Clone, Default, PartialEq)]
enum Now {
    #[default]
    Nothing,
    Looking,
    Getting(String),
    Ready(String),
    Newest,
    Trouble(&'static str),
}

pub struct Updates {
    app: Weak<App>,
    now: Held<Now>,
    timer: Timer,
    busy: Cell<bool>,
    card: RefCell<Option<(Weak<crate::window::Window>, gtk::Box)>>,
    pub watchers: Watchers,
}

async fn get(web: &soup::Session, name: &str, most: usize) -> Result<Vec<u8>, &'static str> {
    const OFF: &str = "GitHub can't be reached right now";
    let ask = soup::Message::new("GET", &format!("{}/{name}", own("SEEK_UPDATE_FROM", FROM))).map_err(|_| OFF)?;
    let answer = web.send_future(&ask, glib::Priority::LOW).await.map_err(|_| OFF)?;
    if ask.status_code() == 404 {
        return Err(""); // no release yet
    }
    if ask.status_code() != 200 || !cfg!(feature = "drive") && ask.uri().is_none_or(|u| u.scheme() != "https") {
        return Err(OFF);
    }
    let mut data = vec![];
    loop {
        let more = answer.read_bytes_future(1 << 17, glib::Priority::LOW).await.map_err(|_| OFF)?;
        if more.is_empty() {
            return Ok(data);
        }
        data.extend_from_slice(&more);
        if data.len() > most {
            return Err("What GitHub sent is too large to be Seek");
        }
    }
}

/// Unpack it beside the others, once it says its own version: on a system it doesn't
/// fit, it can't.
fn unpack(updates: &Path, version: &str, data: &[u8]) -> Result<(), &'static str> {
    const DISK: &str = "The new version couldn't be written";
    let new = updates.join(".new");
    let _ = std::fs::remove_dir_all(&new);
    std::fs::create_dir_all(&new).map_err(|_| DISK)?;
    let done = (|| {
        let (package, inside) = (new.join("package"), new.join("seek-new"));
        std::fs::create_dir(&inside).map_err(|_| DISK)?;
        std::fs::write(&package, data).map_err(|_| DISK)?;
        let tar = Command::new("tar").arg("-xzf").arg(&package).arg("--no-same-owner").arg("-C").arg(&inside).stderr(Stdio::null()).status();
        if !tar.is_ok_and(|s| s.success()) {
            return Err(DISK);
        }
        if !runs(&inside.join("seek"), version) {
            // Kept as one that doesn't work, so it isn't fetched every day.
            let _ = std::fs::remove_dir_all(&inside);
            std::fs::create_dir(&inside).map_err(|_| DISK)?;
            update::doesnt_start(&inside);
        }
        let to = updates.join(version);
        let _ = std::fs::remove_dir_all(&to);
        std::fs::rename(&inside, &to).map_err(|_| DISK)
    })();
    let _ = std::fs::remove_dir_all(&new);
    done
}

fn runs(seek: &Path, version: &str) -> bool {
    let Ok(mut it) = Command::new(seek).arg("--version").stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn() else { return false };
    let start = Instant::now();
    loop {
        match it.try_wait() {
            Ok(Some(code)) => {
                let mut said = String::new();
                let read = it.stdout.take().is_some_and(|mut out| std::io::Read::read_to_string(&mut out, &mut said).is_ok());
                return code.success() && read && said.trim() == format!("Seek {version}");
            }
            Ok(None) if start.elapsed() < TRIAL => std::thread::sleep(Duration::from_millis(50)),
            _ => {
                let _ = it.kill();
                let _ = it.wait();
                return false;
            }
        }
    }
}

impl Updates {
    pub fn new(app: &Rc<App>) -> Rc<Self> {
        let new = Rc::new(Self { app: Rc::downgrade(app), now: Held::default(), timer: Timer::default(), busy: Cell::new(false), card: RefCell::default(), watchers: Watchers::default() });
        glib::timeout_add_local_once(WELL, clone!(#[weak] app, move || if app.windows.get().iter().any(|w| w.win.is_mapped()) {
            went_well(true);
            let updates = folder(&app.folders);
            gio::spawn_blocking(move || update::clear_old(&updates, &version()));
        }));
        let first = own("SEEK_UPDATE_FIRST", "").parse().unwrap_or(FIRST_MS);
        new.timer.start(first, clone!(#[weak] new, move || new.look_later()));
        new
    }

    fn key() -> String {
        own("SEEK_UPDATE_KEY", KEY)
    }

    fn look_later(self: &Rc<Self>) {
        let Some(app) = self.app.upgrade() else { return };
        let asked = std::fs::metadata(folder(&app.folders).join("asked")).and_then(|m| m.modified()).ok();
        let due = asked.is_none_or(|at| SystemTime::now().duration_since(at).map_or(true, |d| d.as_secs() >= DAY));
        if due && app.is_on("updates") && !matches!(self.now.get(), Now::Ready(_)) {
            self.look();
        }
        let own = self;
        self.timer.start(AGAIN_MS, clone!(#[weak] own, move || own.look_later()));
    }

    fn set(&self, now: Now) {
        self.now.set(now);
        self.watchers.tell("updates");
    }

    /// Ask now.
    pub fn look(self: &Rc<Self>) {
        if Self::key().is_empty() || self.busy.replace(true) {
            return;
        }
        let own = self.clone();
        glib::spawn_future_local(async move {
            own.set(Now::Looking);
            let said = own.find().await;
            own.busy.set(false);
            match said {
                Ok(Some(version)) => {
                    own.set(Now::Ready(version.clone()));
                    own.show(&version);
                }
                Ok(None) | Err("") => own.set(Now::Newest),
                Err(why) => own.set(Now::Trouble(why)),
            }
        });
    }

    /// The newer version that is now here to start.
    async fn find(&self) -> Result<Option<String>, &'static str> {
        let Some(updates) = self.app.upgrade().map(|app| folder(&app.folders)) else { return Ok(None) };
        let _ = std::fs::create_dir_all(&updates);
        let web = soup::Session::builder().timeout(60).user_agent("Seek").build();
        let said = get(&web, SAYS, MOST_SAID).await;
        if said.as_ref().map_or_else(|why| why.is_empty(), |_| true) {
            let _ = std::fs::write(updates.join("asked"), ""); // it answered: enough for a day
        }
        let said = said?;
        let signature = get(&web, &format!("{SAYS}.sig"), MOST_SAID).await?;
        let release = update::signed(&Self::key(), &said, &signature).ok_or("What GitHub sent isn't signed with Seek's key, so it wasn't used")?;
        if !update::newer(&release.version, &version()) {
            return Ok(None);
        }
        const UNFIT: &str = "There is a newer version, but it doesn't run on this system. Building Seek from its source will do";
        let new = release.version;
        match update::came(&updates, &new) {
            Some(true) => return Ok(Some(new)),
            Some(false) => return Err(UNFIT),
            None => {}
        }
        let package: &Package = release.packages.get(std::env::consts::ARCH).ok_or(UNFIT)?;
        self.set(Now::Getting(new.clone()));
        let data = get(&web, &package.name, MOST.min(usize::try_from(package.size).unwrap_or(MOST))).await?;
        let (package, to, v) = (package.clone(), updates.clone(), new.clone());
        let work = move || if update::is_it(&package, &data) { unpack(&to, &v, &data) } else { Err("The new version came damaged. Seek will try again tomorrow") };
        gio::spawn_blocking(work).await.map_err(|_| "The new version couldn't be written")??;
        if update::came(&updates, &new) == Some(true) { Ok(Some(new)) } else { Err(UNFIT) }
    }

    /// For Settings.
    pub fn status(&self) -> String {
        if Self::key().is_empty() {
            return "This copy of Seek was built without a key for updates".into();
        }
        match self.now.get() {
            Now::Nothing => "Not looked yet since Seek was opened".into(),
            Now::Looking => "Looking…".into(),
            Now::Getting(v) => format!("Getting Seek {v}…"),
            Now::Ready(v) => format!("Seek {v} is here, and is used from the next start"),
            Now::Newest => "This is the newest version".into(),
            Now::Trouble(why) => why.into(),
        }
    }

    // -- the card ---------------------------------------------------------------------

    fn show(self: &Rc<Self>, version: &str) {
        let Some(w) = self.app.upgrade().and_then(|app| app.front()) else { return };
        self.put_away();
        plate::load_css();
        let card = gtk::Box::builder().orientation(Orientation::Vertical).spacing(10).halign(Align::End).valign(Align::End);
        let card = card.margin_bottom(14).margin_end(14).css_classes(["find-bar", "save-offer", "update-card"]).build();
        card.append(&plate::label("A new version is ready", "account-name"));
        card.append(&plate::label(&format!("Seek {version}. Your tabs come back."), "dim"));
        let buttons = gtk::Box::builder().spacing(6).build();
        let own = self;
        let update = plate::main_pill("Update", clone!(#[weak] own, move || {
            own.put_away();
            own.start_it();
        }));
        update.set_tooltip_text(Some("Seek closes and opens again"));
        let later = plate::pill("Not Now", clone!(#[weak] own, move || own.put_away()));
        later.set_tooltip_text(Some("It is used the next time Seek starts"));
        for b in [&update, &later] {
            b.set_focus_on_click(false);
            buttons.append(b);
        }
        card.append(&buttons);
        w.card.add_overlay(&card);
        self.card.replace(Some((Rc::downgrade(&w), card)));
    }

    fn put_away(&self) {
        if let Some((w, card)) = self.card.take() {
            crate::actions::later(move || if let (Some(w), true) = (w.upgrade(), card.parent().is_some()) { w.card.remove_overlay(&card) });
        }
    }

    fn start_it(&self) {
        let Some(app) = self.app.upgrade() else { return };
        if app.loses_by_restart() {
            app.ask_restart("Update Seek now?");
        } else {
            app.again.set(true);
            app.quit();
        }
    }
}
