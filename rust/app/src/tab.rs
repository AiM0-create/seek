//! One tab: its page, and its row in the column.

use adw::prelude::*;
use gtk::{glib, pango};
use seek_core::history::bare;
use serde_json::{json, Value};
use std::cell::Cell;
use webkit::prelude::*;

use crate::{engine, held::Held};

pub struct Tab {
    pub url: Held<String>,
    pub title: Held<String>,
    pub pinned: bool,
    pub home: Option<String>,
    /// The back/forward history, while there is no page.
    pub state: Held<Option<String>>,
    pub view: Held<Option<webkit::WebView>>,
    pub page: gtk::Box,
    /// What shows says that the page didn't come; and it is on its way.
    pub failed: Cell<bool>,
    pub failing: Cell<bool>,
    pub icon: gtk::Box,
    pub label: gtk::Label,
    pub sound: gtk::Image,
    pub close: gtk::Button,
    /// The row, or the square of a pin.
    pub row: gtk::Widget,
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
        let row: gtk::Widget = if pinned {
            gtk::Button::builder().child(&icon).css_classes(["pin"]).width_request(30).height_request(30).build().upcast()
        } else {
            let row = gtk::Box::builder().spacing(8).css_classes(["tab-row"]).height_request(crate::column::ROW).build();
            for w in [icon.upcast_ref::<gtk::Widget>(), label.upcast_ref(), sound.upcast_ref(), close.upcast_ref()] {
                row.append(w);
            }
            row.upcast()
        };
        let tab = Self {
            url: Held::new(text("url").unwrap_or_default()),
            title: Held::new(text("title").unwrap_or_default()),
            pinned,
            home: text("home"),
            state: Held::new(text("state")),
            view: Held::default(),
            page: gtk::Box::builder().orientation(gtk::Orientation::Vertical).css_classes(["page"]).build(),
            failed: Cell::new(false),
            failing: Cell::new(false),
            icon,
            label,
            sound,
            close,
            row,
        };
        tab.show();
        tab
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
        if self.pinned {
            self.row.set_tooltip_text(Some(&title));
        }
        if self.view.get().is_none() {
            self.row.add_css_class("asleep");
        } else {
            self.row.remove_css_class("asleep");
        }
        while let Some(old) = self.icon.first_child() {
            self.icon.remove(&old);
        }
        if let Some(picture) = self.view().and_then(|v| v.favicon()) {
            let image = gtk::Image::from_paintable(Some(&picture));
            image.set_pixel_size(16);
            self.icon.append(&image);
        } else if let Some(letter) = engine::letter(&self.url.get(), &self.title.get()) {
            let label = gtk::Label::builder().label(letter).css_classes([if self.pinned { "pin-letter" } else { "letter" }]);
            self.icon.append(&label.width_request(16).height_request(16).build());
        } else {
            let globe = gtk::Image::builder().icon_name("network-workgroup-symbolic").pixel_size(16);
            self.icon.append(&globe.css_classes([if self.pinned { "pin-globe" } else { "letter-globe" }]).build());
        }
    }

    pub fn record(&self) -> Value {
        let now = self.view().and_then(|v| v.session_state()).and_then(|s| s.serialize());
        let state = now.map(|b| glib::base64_encode(&b).to_string()).or_else(|| self.state.get());
        json!({"url": self.url.get(), "title": self.title.get(), "pinned": self.pinned, "home": self.home,
               "state": state, "left": null, "group": null})
    }
}
