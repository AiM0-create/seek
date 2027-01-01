//! One tab: what is known of it. Its row is the column's, and what its page does
//! is in page.rs.

use adw::prelude::*;
use gtk::{gdk, glib};
use seek_core::history::bare;
use serde_json::{json, Value};
use std::cell::{Cell, RefCell};
use std::collections::HashMap;
use std::rc::{Rc, Weak};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::Instant;
use webkit::prelude::*;

use crate::group::Group;
use crate::held::Held;
use crate::dusk::Shade;
use crate::pages::Page;
use crate::passwords::Forms;
use crate::profile::Profile;
use crate::split::Pair;
use crate::window::Window;

/// What a page is asking for now, and since when, if it sends something.
pub type Going = Rc<RefCell<HashMap<u64, Option<Instant>>>>;

pub fn now() -> f64 {
    glib::real_time() as f64 / 1e6
}

static MADE: AtomicU64 = AtomicU64::new(0);

pub struct Tab {
    pub id: u64,
    pub url: Held<String>,
    pub title: Held<String>,
    pub pinned: Cell<bool>,
    pub home: Held<Option<String>>,
    /// The back/forward history, while there is no page.
    pub state: Held<Option<String>>,
    pub view: Held<Option<webkit::WebView>>,
    pub page: gtk::Box,
    /// What shows says that the page didn't come; and it is on its way.
    pub failed: Cell<bool>,
    pub failing: Cell<bool>,
    /// The address of the page that is there; url may be one on its way.
    pub here: Held<String>,
    /// The address somebody chose, until its page comes.
    pub asked: Held<Option<String>>,
    /// Its view is there, and is to load url.
    pub wanted: Cell<bool>,
    pub last_active: Cell<f64>,
    /// When its page began to load with nobody there yet; None once seen.
    pub ahead: Cell<Option<Instant>>,
    /// Since when it has been playing, and when it last stopped.
    pub began: Cell<Option<f64>>,
    pub heard: Cell<f64>,
    /// When its page last changed its title with nobody looking.
    pub stirred: Cell<f64>,
    pub going: Held<Going>,
    pub crashes: Held<Vec<Instant>>,
    /// The page's sessionStorage and where it was scrolled, while asleep.
    pub session: Held<Option<String>>,
    pub scroll: Cell<Option<(i64, i64)>>,
    pub panels: Held<Option<Value>>,
    /// The tabs whose pages share this one's process (opener and pop-ups).
    pub kin: Held<Vec<Weak<Tab>>>,
    /// The tab that opened this one, while its page can still reach it.
    pub tied: Held<Option<Weak<Tab>>>,
    /// One of Seek's own pages, instead of a view.
    pub native: Held<Option<Rc<Page>>>,
    /// Seek's pages come from, and gone back from; and where each was scrolled.
    pub trail: Held<Vec<String>>,
    pub onward: Held<Vec<String>>,
    pub depths: Held<HashMap<String, f64>>,
    pub reading: Cell<bool>,
    /// The http address being tried over https.
    pub upgraded: Held<Option<String>>,
    /// What its page is asking.
    pub dialogs: Held<Vec<(usize, adw::AlertDialog)>>,
    /// Its window: another one, once it has been dragged there.
    pub inside: Held<Weak<Window>>,
    /// Its sign-ins, for good: the window may show another space.
    pub profile: Rc<Profile>,
    pub favicon: Held<Option<gdk::Texture>>,
    /// The group or folder it's in.
    pub group: Held<Option<Rc<Group>>>,
    /// The split it's in.
    pub pair: Held<Option<Pair>>,
    /// The tab it lines up after.
    pub opener: Held<Weak<Tab>>,
    /// The tab whose link opened it: if that brought only a file, it closes.
    pub brought_by: Held<Option<Weak<Tab>>>,
    /// When it was last left, for Ctrl+Tab; 0 if never looked at.
    pub left: Cell<f64>,
    /// A small picture of its page (pictures.rs).
    pub picture: Held<Option<gdk::Texture>>,
    /// Since when it has been playing, as the column has it; 0: it isn't.
    pub sounding: Cell<f64>,
    /// Paused from the column's player; muted by it, its sound out of reach.
    pub halted: Cell<bool>,
    pub hushed: Cell<bool>,
    /// What plays in it is muted; a video in it can be floated.
    pub quiet: Cell<bool>,
    pub film: Cell<bool>,
    /// The language its page is in, once known; its translation; and the one to go on
    /// with on the site's next page (translate.rs).
    pub tongue: Held<Option<&'static str>>,
    pub turned: Held<Option<crate::translate::Turned>>,
    pub carries: crate::translate::Carried,
    pub floating: Cell<bool>,
    /// Another app being asked about: None, not yet; false, refused for this page.
    pub apps: Cell<Option<bool>>,
    /// The question about a page that doesn't answer.
    pub stuck: Held<Option<adw::AlertDialog>>,
    /// A form is on its way: not to be asked for again.
    pub posting: Cell<bool>,
    /// How its page is darkened.
    pub shade: Shade,
    /// Its page's sign-in.
    pub forms: Forms,
    placeholder: gtk::Label,
}

impl Tab {
    /// From a session's record (session::parse_tab), or one made like it.
    pub fn new(record: &Value, profile: &Rc<Profile>) -> Rc<Self> {
        let text = |key: &str| record[key].as_str().map(String::from);
        let pinned = record["pinned"] == json!(true);
        let placeholder = gtk::Label::builder().css_classes(["placeholder"]).vexpand(true).build();
        placeholder.connect_activate_link(|label, _| {
            if let Some(app) = label.root().and_downcast::<gtk::Window>().and_then(|w| w.application()) {
                app.activate_action("bring-back", None);
            }
            glib::Propagation::Stop
        });
        let left = record["left"].as_f64();
        let tab = Rc::new(Self {
            id: MADE.fetch_add(1, Ordering::Relaxed),
            url: Held::new(text("url").unwrap_or_default()),
            title: Held::new(text("title").unwrap_or_default()),
            pinned: Cell::new(pinned),
            home: Held::new(text("home").or_else(|| text("url").filter(|_| pinned))),
            state: Held::new(text("state")),
            view: Held::default(),
            page: gtk::Box::builder().orientation(gtk::Orientation::Vertical).css_classes(["page"]).build(),
            failed: Cell::new(false),
            failing: Cell::new(false),
            here: Held::default(),
            asked: Held::default(),
            wanted: Cell::new(false),
            last_active: Cell::new(left.unwrap_or_else(now)),
            ahead: Cell::new(None),
            began: Cell::new(None),
            heard: Cell::new(0.0),
            stirred: Cell::new(0.0),
            going: Held::default(),
            crashes: Held::default(),
            session: Held::default(),
            scroll: Cell::new(None),
            panels: Held::default(),
            kin: Held::default(),
            tied: Held::default(),
            native: Held::default(),
            trail: Held::default(),
            onward: Held::default(),
            depths: Held::default(),
            reading: Cell::new(false),
            upgraded: Held::default(),
            dialogs: Held::default(),
            inside: Held::default(),
            profile: profile.clone(),
            favicon: Held::default(),
            group: Held::default(),
            pair: Held::default(),
            opener: Held::default(),
            brought_by: Held::default(),
            left: Cell::new(left.unwrap_or(0.0)),
            picture: Held::default(),
            sounding: Cell::new(0.0),
            halted: Cell::new(false),
            hushed: Cell::new(false),
            quiet: Cell::new(false),
            film: Cell::new(false),
            tongue: Held::default(),
            turned: Held::default(),
            carries: Held::default(),
            floating: Cell::new(false),
            apps: Cell::new(None),
            stuck: Held::default(),
            posting: Cell::new(false),
            shade: Shade::default(),
            forms: Forms::default(),
            placeholder,
        });
        tab.page.append(&tab.placeholder);
        tab
    }

    pub fn window(&self) -> Option<Rc<Window>> {
        self.inside.get().upgrade()
    }

    /// The two of its split, in their order; or just itself.
    pub fn both(self: &Rc<Self>) -> Vec<Rc<Tab>> {
        self.pair.get().map_or_else(|| vec![self.clone()], |p| p.tabs())
    }

    /// Muted from its row; not one kept quiet because it was paused there.
    pub fn muted(&self) -> bool {
        !self.hushed.get() && self.view().is_some_and(|v| v.is_muted())
    }

    /// Playing something that can be heard.
    pub fn audible(&self) -> bool {
        !self.quiet.get() && self.view().is_some_and(|v| v.is_playing_audio())
    }

    /// In place of its page, while there is none here; None: there is.
    pub fn say(&self, markup: Option<&str>) {
        self.placeholder.set_markup(markup.unwrap_or(""));
        self.placeholder.set_visible(markup.is_some());
    }

    /// Whether its page was put away, or has not come yet.
    pub fn asleep(&self) -> bool {
        self.view.get().is_none() && self.native.get().is_none()
    }

    pub fn can_step(&self, back: bool) -> bool {
        let view = self.view();
        if back {
            view.is_some_and(|v| v.can_go_back()) || !self.trail.get().is_empty()
        } else {
            view.is_some_and(|v| v.can_go_forward()) || self.native.get().is_some() && !self.onward.get().is_empty()
        }
    }

    pub fn view(&self) -> Option<webkit::WebView> {
        self.view.get()
    }

    pub fn shown_title(&self) -> String {
        let (title, url) = (self.title.get(), self.url.get());
        match (title.is_empty(), bare(&url)) {
            (false, _) => title,
            (true, "") => "New Tab".into(),
            (true, a) if a.matches('/').count() == 1 => a.trim_end_matches('/').into(), // google.com, not google.com/
            (true, a) => a.into(),
        }
    }

    /// Whether its page came over a connection nobody else can read.
    pub fn safe(&self) -> bool {
        let bad = |v: webkit::WebView| v.tls_info().is_some_and(|(_, errors)| !errors.is_empty());
        self.url.get().starts_with("https://") && !self.failed.get() && !self.view().is_some_and(bad)
    }

    /// Its back/forward history, as it is written down.
    pub fn state_now(&self) -> Option<String> {
        let state = self.view().and_then(|v| v.session_state()).and_then(|s| s.serialize());
        state.map(|b| glib::base64_encode(&b).to_string())
    }

    pub fn record(&self, on_screen: bool) -> Value {
        let state = self.state_now().or_else(|| self.state.get());
        let left = if on_screen { now() } else { self.last_active.get() } as i64;
        json!({"url": self.url.get(), "title": self.title.get(), "pinned": self.pinned.get(), "home": self.home.get(),
               "state": state, "left": left, "group": self.group.get().map(|g| g.id.clone())})
    }
}
