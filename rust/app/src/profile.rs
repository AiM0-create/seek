//! Whose sign-ins, history and bookmarks: a network session and what goes with
//! it. One for each profile the spaces use, and one for the private windows.

use gtk::{glib, glib::clone};
use seek_core::bookmarks::Bookmarks;
use seek_core::history::History;
use seek_core::spaces;
use seek_core::storage::Zoom;
use std::cell::{OnceCell, RefCell};
use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use std::rc::{Rc, Weak};

use crate::app::App;
use crate::cookies::Jar;
use crate::held::Held;
use crate::permissions::Permissions;
use crate::settings::zooms_from;
use crate::watchers::Watchers;

/// The bookmarks, kept as they change.
pub struct Marks {
    app: Weak<App>,
    path: PathBuf,
    pub all: RefCell<Bookmarks>,
    pub watchers: Watchers,
}

impl Marks {
    /// Written down, and shown again wherever they are.
    pub fn changed(&self) {
        if let Some(app) = self.app.upgrade() {
            let record = self.all.borrow().record();
            app.store.borrow_mut().write(&self.path, record, true);
        }
        self.watchers.tell("bookmarks");
    }

    /// `act` on them, then changed().
    pub fn change<R>(&self, act: impl FnOnce(&mut Bookmarks) -> R) -> R {
        let said = act(&mut self.all.borrow_mut());
        self.changed();
        said
    }
}

pub struct Profile {
    app: Weak<App>,
    pub key: String, // spaces; "" is the first
    pub private: bool,
    data: PathBuf,
    cache: PathBuf,
    /// Made the first time something asks for it: making it starts WebKit's
    /// networking, which a window need not wait for to be shown.
    session: OnceCell<webkit::NetworkSession>,
    history: OnceCell<Rc<RefCell<History>>>,
    marks: OnceCell<Rc<Marks>>,
    pub jar: Option<Rc<Jar>>,
    pub permissions: Permissions,
    /// Hosts kept awake from a private window: written nowhere.
    pub awake: Held<BTreeSet<String>>,
    /// Hosts found to have no https, until Seek quits.
    pub http_only: Held<BTreeSet<String>>,
    /// A private window's go with it; the others' are kept in zoom.json.
    zooms: RefCell<Zoom>,
}

impl Profile {
    pub fn new(app: &Rc<App>, key: &str, private: bool) -> Rc<Self> {
        let (data, cache) = spaces::folders(&app.folders, key).unwrap_or((app.folders.data.clone(), app.folders.cache.clone()));
        let _ = std::fs::create_dir_all(&data);
        let zooms = if private { zooms_from(None) } else { zooms_from(app.store.borrow().read(&data.join("zoom.json"))) };
        let weak = Rc::downgrade(app);
        Rc::new(Self {
            jar: (!private).then(|| Jar::new(&weak, &data)),
            app: weak,
            key: key.into(),
            private,
            data,
            cache,
            session: OnceCell::new(),
            history: OnceCell::new(),
            marks: OnceCell::new(),
            permissions: Permissions::default(),
            awake: Held::default(),
            http_only: Held::default(),
            zooms: RefCell::new(zooms),
        })
    }

    /// What this profile visited; a private window suggests from the first's.
    pub fn history(&self) -> &RefCell<History> {
        self.history.get_or_init(|| match self.app.upgrade().filter(|_| self.private) {
            Some(app) => app.profile().shared_history(),
            None => {
                let open = |path: &Path| History::open(path);
                let kept = open(&self.data.join("history.sqlite")).or_else(|e| {
                    eprintln!("seek: the history can't be read: {e}");
                    open(Path::new(":memory:"))
                });
                Rc::new(RefCell::new(kept.expect("a database in memory")))
            }
        })
    }

    fn shared_history(&self) -> Rc<RefCell<History>> {
        self.history();
        self.history.get().expect("just made").clone()
    }

    pub fn marks(&self) -> Rc<Marks> {
        let make = || match self.app.upgrade() {
            Some(app) if self.private => app.profile().marks(),
            app => {
                let path = self.data.join("bookmarks.json");
                let stored = app.and_then(|a| a.store.borrow().read(&path));
                Rc::new(Marks { app: self.app.clone(), path, all: RefCell::new(Bookmarks::new(stored.as_ref())), watchers: Watchers::default() })
            }
        };
        self.marks.get_or_init(make).clone()
    }

    pub fn has_session(&self) -> bool {
        self.session.get().is_some()
    }

    pub fn session(self: &Rc<Self>) -> &webkit::NetworkSession {
        self.session.get_or_init(|| self.make_session())
    }

    fn make_session(self: &Rc<Self>) -> webkit::NetworkSession {
        let text = |p: PathBuf| p.to_string_lossy().into_owned();
        let back = self.jar.as_ref().map(|j| j.before()).unwrap_or_default();
        let session = if self.private {
            webkit::NetworkSession::new_ephemeral()
        } else {
            webkit::NetworkSession::new(Some(&text(self.data.join("web"))), Some(&text(self.cache.join("web"))))
        };
        session.set_itp_enabled(true); // Intelligent Tracking Prevention
        if let Some(data) = session.website_data_manager() {
            data.set_favicons_enabled(true);
        }
        if let Some(cookies) = session.cookie_manager() {
            if !self.private {
                cookies.set_persistent_storage(&text(self.data.join("cookies.sqlite")), webkit::CookiePersistentStorage::Sqlite);
            }
            self.accept(&cookies);
            if let Some(jar) = &self.jar {
                jar.open(&cookies, back);
            }
        }
        session.connect_download_started(clone!(#[weak(rename_to = own)] self, move |_, download| {
            if let Some(app) = own.app.upgrade() {
                app.download_started(download, &own);
            }
        }));
        session
    }

    fn accept(&self, cookies: &webkit::CookieManager) {
        use webkit::CookieAcceptPolicy::{Always, NoThirdParty};
        let block = self.app.upgrade().is_some_and(|a| a.is_on("block_third_party_cookies"));
        cookies.set_accept_policy(if block { NoThirdParty } else { Always });
    }

    /// The setting for them has changed.
    pub fn apply_cookies(&self) {
        if let Some(cookies) = self.session.get().and_then(|s| s.cookie_manager()) {
            self.accept(&cookies);
        }
    }

    pub fn zoom_of(&self, host: &str) -> f64 {
        self.zooms.borrow().get(host)
    }

    pub fn keep_zoom(&self, host: &str, zoom: f64) {
        let kept = self.zooms.borrow_mut().set(host, zoom);
        let record = self.zooms.borrow().record();
        if let Some(app) = self.app.upgrade().filter(|_| kept.1 && !self.private) {
            app.store.borrow_mut().write(&self.data.join("zoom.json"), record, false);
        }
    }

    /// The site's icon, if it is known.
    pub fn favicon(self: &Rc<Self>, url: &str, got: impl FnOnce(gtk::gdk::Texture) + 'static) {
        if self.private || !url.starts_with("http") {
            return;
        }
        let Some(icons) = self.session().website_data_manager().and_then(|m| m.favicon_database()) else { return };
        icons.favicon(url, None::<&gtk::gio::Cancellable>, move |found| if let Ok(icon) = found { got(icon) });
    }

    /// Its cookies and site data.
    pub fn clear(self: &Rc<Self>, done: impl FnOnce(Result<(), glib::Error>) + 'static) {
        if let Some(app) = self.app.upgrade() {
            for (_, tab) in app.all_tabs().iter().filter(|(_, t)| Rc::ptr_eq(&t.profile, self)) {
                tab.session.set(None); // a sleeping page's, which would come back with it
            }
        }
        // Opened first, or it would be filled from the file after this.
        let Some(data) = self.session().website_data_manager() else { return };
        let jar = self.jar.clone();
        if let Some(jar) = &jar {
            jar.forget();
        }
        let done = move |said| {
            if let Some(jar) = jar {
                jar.forget(); // and what was read meanwhile
                jar.changed();
            }
            done(said);
        };
        let done = glib::thread_guard::ThreadGuard::new(done); // it is called on this thread, though the binding doesn't know
        let all = webkit::WebsiteDataTypes::all();
        data.clear(all, glib::TimeSpan::from_seconds(0), None::<&gtk::gio::Cancellable>, move |r| (done.into_inner())(r));
    }

    /// Empty it, now. Its folder goes the next time Seek starts.
    pub fn erase(self: &Rc<Self>) {
        self.history().borrow_mut().clear(None);
        self.marks().change(|b| b.tree.clear());
        self.clear(|_| {});
    }
}
