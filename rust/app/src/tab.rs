//! One tab: what is known of it, and its row in the column. What its page does
//! is in page.rs.

use adw::prelude::*;
use gtk::{glib, pango};
use seek_core::history::bare;
use serde_json::{json, Value};
use std::cell::{Cell, RefCell};
use std::collections::HashMap;
use std::rc::{Rc, Weak};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::Instant;
use webkit::prelude::*;

use crate::{engine, held::Held, pages, pages::Page};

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
    pub icon: gtk::Box,
    pub label: gtk::Label,
    pub sound: gtk::Image,
    pub close: gtk::Button,
    /// The row, or the square of a pin.
    pub row: Held<gtk::Widget>,
}

impl Tab {
    /// From a session's record (session::parse_tab), or one made like it.
    pub fn new(record: &Value) -> Self {
        let text = |key: &str| record[key].as_str().map(String::from);
        let pinned = record["pinned"] == json!(true);
        let icon = gtk::Box::builder().valign(gtk::Align::Center).halign(gtk::Align::Center).width_request(16).height_request(16).build();
        let label = gtk::Label::builder().xalign(0.0).hexpand(true).ellipsize(pango::EllipsizeMode::End).css_classes(["title"]).build();
        let sound = gtk::Image::builder().icon_name("audio-volume-high-symbolic").pixel_size(12).visible(false).css_classes(["audio"]).build();
        let close = gtk::Button::builder().icon_name("window-close-symbolic").valign(gtk::Align::Center).tooltip_text("Close Tab");
        let close = close.css_classes(["tab-close"]).build();
        let tab = Self {
            id: MADE.fetch_add(1, Ordering::Relaxed),
            url: Held::new(text("url").unwrap_or_default()),
            title: Held::new(text("title").unwrap_or_default()),
            pinned: Cell::new(pinned),
            home: Held::new(text("home")),
            state: Held::new(text("state")),
            view: Held::default(),
            page: gtk::Box::builder().orientation(gtk::Orientation::Vertical).css_classes(["page"]).build(),
            failed: Cell::new(false),
            failing: Cell::new(false),
            here: Held::default(),
            asked: Held::default(),
            wanted: Cell::new(false),
            last_active: Cell::new(record["left"].as_f64().unwrap_or_else(now)),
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
            icon,
            label,
            sound,
            close,
            row: Held::new(gtk::Box::default().upcast()),
        };
        tab.dress(pinned);
        tab
    }

    /// A row of its own, or the square of a pin, from the same parts.
    pub fn dress(&self, pinned: bool) {
        self.pinned.set(pinned);
        if let Some(old) = self.icon.parent() {
            match old.downcast_ref::<gtk::Button>() {
                Some(pin) => pin.set_child(None::<&gtk::Widget>),
                None => while let Some(part) = old.first_child() {
                    part.unparent();
                },
            }
        }
        self.row.set(if pinned {
            gtk::Button::builder().child(&self.icon).css_classes(["pin"]).width_request(30).height_request(30).build().upcast()
        } else {
            let row = gtk::Box::builder().spacing(8).css_classes(["tab-row"]).height_request(crate::column::ROW).build();
            for w in [self.icon.upcast_ref::<gtk::Widget>(), self.label.upcast_ref(), self.sound.upcast_ref(), self.close.upcast_ref()] {
                row.append(w);
            }
            row.upcast()
        });
        self.show();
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

    /// Its row, as things are.
    pub fn show(&self) {
        let title = self.shown_title();
        self.label.set_label(&title);
        let (row, pinned) = (self.row.get(), self.pinned.get());
        if pinned {
            row.set_tooltip_text(Some(&title));
        }
        if self.asleep() {
            row.add_css_class("asleep");
        } else {
            row.remove_css_class("asleep");
        }
        while let Some(old) = self.icon.first_child() {
            self.icon.remove(&old);
        }
        if let Some(name) = pages::icon_of(&self.url.get()) {
            self.icon.append(&gtk::Image::builder().icon_name(name).pixel_size(16).build());
        } else if let Some(picture) = self.view().and_then(|v| v.favicon()) {
            let image = gtk::Image::from_paintable(Some(&picture));
            image.set_pixel_size(16);
            self.icon.append(&image);
        } else if let Some(letter) = engine::letter(&self.url.get(), &self.title.get()) {
            let label = gtk::Label::builder().label(letter).css_classes([if pinned { "pin-letter" } else { "letter" }]);
            self.icon.append(&label.width_request(16).height_request(16).build());
        } else {
            let globe = gtk::Image::builder().icon_name("network-workgroup-symbolic").pixel_size(16);
            self.icon.append(&globe.css_classes([if pinned { "pin-globe" } else { "letter-globe" }]).build());
        }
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
               "state": state, "left": left, "group": null})
    }
}
