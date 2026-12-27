//! What was downloaded and what is on its way.
//!
//! WebKitGTK can stop a download but not pause one, so there is no pause: a
//! stopped or failed one can be started again from the beginning.

use adw::prelude::*;
use webkit::prelude::WebViewExt;
use gtk::{gio, glib, glib::clone};
use seek_core::downloads::{self as kept, size_text, State};
use seek_core::folders;
use std::cell::{Cell, RefCell};
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::time::{Duration, Instant};

use crate::app::App;
use crate::engine::host_of;
use crate::held::Held;
use crate::tab::now;
use crate::profile::Profile;
use crate::watchers::Watchers;
use crate::window::Window;

const STALLED: Duration = Duration::from_secs(10); // with no bytes for this long

pub struct Item {
    pub is: RefCell<kept::Item>,
    /// Never written down.
    pub private: bool,
    why: Held<String>,
    /// 0 while the server hasn't said.
    total: Cell<f64>,
    last: Cell<Instant>,
    download: Held<Option<webkit::Download>>,
}

impl Item {
    fn new(is: kept::Item, private: bool) -> Rc<Self> {
        let is = RefCell::new(is);
        Rc::new(Self { is, private, why: Held::default(), total: Cell::new(0.0), last: Cell::new(Instant::now()), download: Held::default() })
    }

    pub fn state(&self) -> State {
        self.is.borrow().state
    }

    pub fn fraction(&self) -> Option<f64> {
        (self.total.get() > 0.0).then(|| (self.is.borrow().size / self.total.get()).min(1.0))
    }

    pub fn is_there(&self) -> bool {
        self.state() == State::Done && Path::new(&self.is.borrow().path).exists()
    }

    pub fn status(&self) -> String {
        let size = size_text(self.is.borrow().size);
        match self.state() {
            State::Underway => {
                let amount = if self.total.get() > 0.0 { format!("{size} of {}", size_text(self.total.get())) } else { size };
                if self.last.get().elapsed() >= STALLED { format!("Stalled · {amount}") } else { amount }
            }
            State::Failed if self.why.get().is_empty() => "Failed".into(),
            State::Failed => format!("Failed: {}", self.why.get()),
            State::Stopped => "Stopped".into(),
            State::Done if !self.is_there() => "Moved or deleted".into(),
            State::Done => size,
        }
    }

    pub fn stop(&self) {
        if let Some(download) = self.download.get() {
            download.cancel();
        }
    }
}

#[derive(Default)]
pub struct Downloads {
    pub items: Held<Vec<Rc<Item>>>, // latest first
    pub watchers: Watchers,
    /// address: the site it was first started from
    again: Held<Vec<(String, String)>>,
}

impl App {
    pub fn read_downloads(&self) {
        let stored = self.read("downloads.json");
        self.downloads.items.set(kept::parse(stored.as_ref()).into_iter().map(|i| Item::new(i, false)).collect());
    }

    fn downloads_changed(&self) {
        let items = self.downloads.items.get();
        let records: Vec<_> = items.iter().filter(|i| !i.private).take(kept::KEEP).map(|i| i.is.borrow().record()).collect();
        self.write("downloads.json", records.into(), false);
        self.downloads.watchers.tell("downloads");
    }

    /// Where they go when nothing else is said.
    pub fn downloads_folder(&self) -> PathBuf {
        folders::general(&self.settings.borrow().values, &desktops())
    }

    /// A download WebKit has just begun.
    pub fn download_started(self: &Rc<Self>, download: &webkit::Download, profile: &Rc<Profile>) {
        let request = download.request();
        let url = request.as_ref().and_then(|r| r.uri()).unwrap_or_default().to_string();
        let page = download.web_view().and_then(|v| v.uri()).map(|u| host_of(&u)).unwrap_or_default();
        // A link that opened a tab of its own only says where it was in its Referer.
        let from = request.and_then(|r| r.http_headers()).and_then(|h| h.one("Referer")).map(|r| host_of(&r)).unwrap_or_default();
        let before = self.downloads.again.update(|all| all.iter().position(|a| a.0 == url).map(|i| all.remove(i).1)).unwrap_or_default();
        let hosts: Vec<_> = [before, page, from, host_of(&url)].into_iter().filter(|h| !h.is_empty()).collect();
        let item = Item::new(kept::Item {
            url,
            name: String::new(),
            path: String::new(),
            state: State::Underway,
            size: 0.0,
            when: now(),
            profile: profile.key.clone(),
            site: hosts.first().cloned().unwrap_or_default(),
        }, profile.private);
        item.download.set(Some(download.clone()));
        let app = self;
        download.connect_decide_destination(clone!(#[weak] app, #[strong] item, #[upgrade_or] false, move |d, name| {
            app.save_it(d, &item, name, &hosts);
            true
        }));
        download.connect_received_data(clone!(#[strong] item, move |_, bytes| {
            item.is.borrow_mut().size += bytes as f64;
            item.last.set(Instant::now());
        }));
        download.connect_failed(clone!(#[weak] app, #[strong] item, move |_, error| {
            if item.state() != State::Underway {
                return;
            }
            if error.matches(webkit::DownloadError::CancelledByUser) {
                item.is.borrow_mut().state = State::Stopped;
                return;
            }
            item.is.borrow_mut().state = State::Failed;
            item.why.set(error.message().into());
            let retry = clone!(#[weak] app, #[strong] item, move || app.download_again(&item));
            app.toast_with(&format!("Download failed: {}", error.message()), vec![("Try Again", Box::new(retry))]);
        }));
        download.connect_finished(clone!(#[weak] app, #[strong] item, move |_| {
            item.download.set(None);
            if item.state() == State::Underway {
                item.is.borrow_mut().state = State::Done;
                let path = item.is.borrow().path.clone();
                if let Ok(there) = std::fs::metadata(&path) {
                    item.is.borrow_mut().size = there.len() as f64;
                }
                let folder = Path::new(&path).parent().and_then(|f| f.file_name()).unwrap_or_default().to_string_lossy().into_owned();
                let launch = |whole: bool| clone!(#[weak] app, #[strong] item, move || if let Some(w) = app.front() { launch(&w, &item, whole) });
                app.toast_with(&format!("Downloaded {} to {folder}", item.is.borrow().name), vec![
                    ("Open", Box::new(launch(false))),
                    ("Show in Folder", Box::new(launch(true))),
                ]);
            }
            app.downloads_changed();
        }));
        let view = download.web_view().map(|v| v.downgrade()); // its page shouldn't stay for the download
        download.connect_created_destination(clone!(#[weak] app, move |_, _| {
            let Some(view) = view.as_ref().and_then(|v| v.upgrade()) else { return };
            if let Some((w, tab)) = app.all_tabs().into_iter().find(|(_, t)| t.has(&view)) {
                glib::idle_add_local_once(move || w.only_a_download(&tab));
            }
        }));
    }

    fn save_it(self: &Rc<Self>, download: &webkit::Download, item: &Rc<Item>, name: &str, hosts: &[String]) {
        let response = download.response();
        let kind = kind_of(name, response.as_ref().and_then(|r| r.mime_type()).as_deref().unwrap_or(""));
        let (folder, missing) = folders::place(&self.settings.borrow().values, &desktops(), hosts, kind);
        if !missing.is_empty() {
            let to = folder.file_name().unwrap_or_default().to_string_lossy();
            self.toast(&format!("The folder for {missing} isn't there: saving in {to}"));
        }
        if let Err(e) = std::fs::create_dir_all(&folder) {
            item.is.borrow_mut().state = State::Failed;
            item.why.set(e.to_string());
            self.toast(&format!("Couldn't save the download: {e}"));
            return download.cancel();
        }
        let path = seek_core::storage::download_path(&folder, name);
        download.set_destination(&path.to_string_lossy());
        {
            let mut is = item.is.borrow_mut();
            is.name = path.file_name().unwrap_or_default().to_string_lossy().into_owned();
            is.path = path.to_string_lossy().into_owned();
        }
        item.total.set(response.map_or(0, |r| r.content_length()) as f64);
        self.downloads.items.update(|all| all.insert(0, item.clone()));
        self.toast(&format!("Downloading {}…", item.is.borrow().name));
        self.downloads_changed();
    }

    /// From the beginning, in its place in the list.
    pub fn download_again(self: &Rc<Self>, item: &Rc<Item>) {
        let (url, site) = { (item.is.borrow().url.clone(), item.is.borrow().site.clone()) };
        if url.is_empty() || !self.downloads.items.get().iter().any(|i| Rc::ptr_eq(i, item)) {
            return;
        }
        self.downloads.items.update(|all| all.retain(|i| !Rc::ptr_eq(i, item)));
        self.downloads.again.update(|all| all.push((url.clone(), site)));
        // Signed in as it was; a space that has gone, as the first.
        let private = self.private.get().filter(|_| item.private);
        let profile = private.or_else(|| self.profile_named(&item.is.borrow().profile)).unwrap_or_else(|| self.profile());
        profile.session().download_uri(&url);
        self.downloads_changed();
    }

    /// Out of the list; the file stays where it is.
    pub fn forget_download(&self, item: &Rc<Item>) {
        self.downloads.items.update(|all| all.retain(|i| !Rc::ptr_eq(i, item) || i.state() == State::Underway));
        self.downloads_changed();
    }

    /// The last private window has gone.
    pub fn forget_private(&self) {
        for i in self.downloads.items.get().iter().filter(|i| i.private) {
            i.stop();
        }
        self.downloads.items.update(|all| all.retain(|i| !i.private));
        self.downloads_changed();
    }

    pub fn forget_downloads(&self) {
        self.downloads.items.update(|all| all.retain(|i| i.state() == State::Underway));
        self.downloads_changed();
    }
}

fn desktops() -> PathBuf {
    glib::user_special_dir(glib::UserDirectory::Downloads).unwrap_or_else(|| glib::home_dir().join("Downloads"))
}

/// One of folders::KINDS, or "". The name comes first: it is what the file is
/// opened by, and sites are careless with the other.
fn kind_of(name: &str, mime: &str) -> &'static str {
    if folders::is_app(name) {
        return "Apps";
    }
    let (mut kind, unsure) = gio::content_type_guess(Some(name), None::<&[u8]>);
    if unsure || kind == "application/octet-stream" {
        kind = gio::content_type_from_mime_type(mime).unwrap_or(kind);
    }
    gio::content_type_get_generic_icon_name(&kind).map_or("", |icon| folders::kind_of_icon(&icon))
}

/// The file in the app for it, or the folder it is in.
pub fn launch(w: &Rc<Window>, item: &Rc<Item>, folder: bool) {
    let launcher = gtk::FileLauncher::new(Some(&gio::File::for_path(&item.is.borrow().path)));
    let trouble = if folder { "Couldn't open the folder".into() } else { format!("No app opens {}", item.is.borrow().name) };
    let done = clone!(#[weak] w, move |said: Result<(), glib::Error>| if said.is_err() { w.toast(&trouble) });
    if folder {
        launcher.open_containing_folder(Some(&w.win), None::<&gio::Cancellable>, done);
    } else {
        launcher.launch(Some(&w.win), None::<&gio::Cancellable>, done);
    }
}
