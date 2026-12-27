//! A profile's session cookies, brought back and followed (seek_core::jar).
//! Nothing is kept for a private window, or while Seek starts without last
//! time's tabs; clearing the site data clears the file too.

use gtk::{glib, glib::clone};
use seek_core::jar::{self, Cookie};
use std::cell::{Cell, OnceCell};
use std::path::{Path, PathBuf};
use std::rc::{Rc, Weak};
use std::time::Duration;

use crate::app::App;
use crate::held::Held;
use crate::motion;
use crate::tab::now;

const SAVE: Duration = Duration::from_secs(5); // after a change; sites set cookies in bursts
const STALE_S: f64 = 24.0 * 3600.0; // the file is written again this often, changed or not
const QUIT: Duration = Duration::from_millis(2000); // the longest quitting waits for the last look

pub struct Jar {
    app: Weak<App>,
    file: PathBuf,
    lasting: PathBuf,
    manager: OnceCell<webkit::CookieManager>,
    waiting: Cell<bool>,
    /// What the file holds, and since when.
    kept: Held<Option<(Vec<Cookie>, f64)>>,
    dirty: Cell<bool>,
    /// Raised by forget(): a look begun before it writes nothing.
    age: Cell<u32>,
}

impl Jar {
    pub fn new(app: &Weak<App>, folder: &Path) -> Rc<Self> {
        Rc::new(Self {
            app: app.clone(),
            file: folder.join("session-cookies.json"),
            lasting: folder.join("cookies.sqlite"),
            manager: OnceCell::new(),
            waiting: Cell::new(false),
            kept: Held::default(),
            dirty: Cell::new(false),
            age: Cell::new(0),
        })
    }

    fn wanted(&self) -> bool {
        self.app.upgrade().is_some_and(|a| a.is_on("restore_session"))
    }

    /// What to set back. To be asked before WebKit opens its own file.
    pub fn before(&self) -> Vec<Cookie> {
        if !self.wanted() {
            self.remove();
            return vec![];
        }
        let stored = self.app.upgrade().and_then(|a| a.store.borrow().read(&self.file));
        let back = jar::parse(stored.as_ref(), now());
        if back.is_empty() {
            return back;
        }
        jar::lasting(&self.lasting, now()).map_or(vec![], |there| jar::missing(back, &there))
    }

    /// Fill the jar, and follow it from here on. What is set now is in place for a
    /// page asked for next: WebKit takes them in turn.
    pub fn open(self: &Rc<Self>, manager: &webkit::CookieManager, back: Vec<Cookie>) {
        let _ = self.manager.set(manager.clone());
        for c in back {
            let mut cookie = soup::Cookie::new(&c.name, &c.value, &c.domain, if c.path.is_empty() { "/" } else { &c.path }, -1);
            cookie.set_secure(c.secure);
            cookie.set_http_only(c.http_only);
            cookie.set_same_site_policy(match c.same_site {
                1 => soup::SameSitePolicy::Lax,
                2 => soup::SameSitePolicy::Strict,
                _ => soup::SameSitePolicy::None,
            });
            manager.add_cookie(&mut cookie, None::<&gtk::gio::Cancellable>, |_| {});
        }
        manager.connect_changed(clone!(#[weak(rename_to = jar)] self, move |_| jar.changed()));
        self.changed();
    }

    pub fn changed(self: &Rc<Self>) {
        self.dirty.set(true);
        if self.manager.get().is_some() && !self.waiting.replace(true) {
            glib::timeout_add_local(SAVE, clone!(#[weak(rename_to = jar)] self, #[upgrade_or] glib::ControlFlow::Break, move || {
                if motion::busy() {
                    return glib::ControlFlow::Continue; // in a quiet moment
                }
                jar.waiting.set(false);
                jar.look(|| {});
                glib::ControlFlow::Break
            }));
        }
    }

    /// Read the jar and write the file if it differs. done() after.
    pub fn look(self: &Rc<Self>, done: impl FnOnce() + 'static) {
        self.dirty.set(false);
        let (age, jar) = (self.age.get(), self.clone());
        let Some(manager) = self.manager.get() else { return done() };
        manager.all_cookies(None::<&gtk::gio::Cancellable>, move |all| {
            if let Ok(all) = all {
                if age == jar.age.get() {
                    jar.keep(all);
                }
            }
            done();
        });
    }

    fn keep(self: &Rc<Self>, all: Vec<soup::Cookie>) {
        if !self.wanted() {
            return self.remove();
        }
        let text = |t: Option<glib::GString>| t.unwrap_or_default().to_string();
        let own = |mut c: soup::Cookie| {
            let name = text(c.name());
            if c.expires().is_some() || name.is_empty() {
                return None;
            }
            let path = Some(text(c.path())).filter(|p| !p.is_empty()).unwrap_or("/".into());
            let same_site = match c.same_site_policy() {
                soup::SameSitePolicy::Lax => 1,
                soup::SameSitePolicy::Strict => 2,
                _ => 0,
            };
            Some(Cookie { name, value: text(c.value()), domain: text(c.domain()), path, secure: c.is_secure(), http_only: c.is_http_only(), same_site })
        };
        let mut kept: Vec<_> = all.into_iter().filter_map(own).collect();
        kept.sort_by(|a, b| (&a.domain, &a.path, &a.name).cmp(&(&b.domain, &b.path, &b.name)));
        if self.kept.get().is_some_and(|(was, saved)| was == kept && now() - saved < STALE_S) {
            return;
        }
        if kept.is_empty() {
            self.remove();
        } else if let Err(e) = jar::write(&self.file, &kept, now()) {
            eprintln!("seek: session cookies not kept: {e}");
            return self.changed();
        }
        self.kept.set(Some((kept, now())));
    }

    fn remove(&self) {
        let _ = std::fs::remove_file(&self.file);
        self.kept.set(None);
    }

    /// The site data is being cleared.
    pub fn forget(&self) {
        self.age.set(self.age.get() + 1);
        self.remove();
    }
}

/// Before quitting: what changed since the last save. done() once it's written, or
/// after QUIT.
pub fn last_look(jars: Vec<Rc<Jar>>, done: impl FnOnce() + 'static) {
    let waiting: Vec<_> = jars.into_iter().filter(|j| j.dirty.get() && j.manager.get().is_some()).collect();
    let left = Rc::new(Cell::new(waiting.len()));
    let done = Rc::new(Cell::new(Some(Box::new(done) as Box<dyn FnOnce()>)));
    let finish = move || if let Some(done) = done.take() { done() };
    if waiting.is_empty() {
        return finish();
    }
    for jar in &waiting {
        jar.look(clone!(#[strong] left, #[strong] finish, move || {
            left.set(left.get() - 1);
            if left.get() == 0 {
                finish();
            }
        }));
    }
    glib::timeout_add_local_once(QUIT, finish);
}
