//! The card beside a pin the pointer rests on: a picture, the title, the site.
//! Nothing is loaded or woken to make one.

use gtk::{glib, glib::clone, pango, prelude::*, Align, Orientation};
use seek_core::history::bare;
use std::rc::{Rc, Weak};

use crate::engine::host_of;
use crate::held::Held;
use crate::pictures;
use crate::tab::Tab;
use crate::timer::Timer;
use crate::window::Window;

const REST_MS: u64 = 600;
const NEXT_MS: u64 = 80; // from one pin to the next, with a card up
const GRACE_MS: u64 = 120;
const WIDTH: i32 = 260;
const HEIGHT: i32 = 161;

pub struct Preview {
    pub root: gtk::Box,
    framed: gtk::Overlay,
    picture: gtk::Picture,
    title: gtk::Label,
    detail: gtk::Label,
    window: Held<Weak<Window>>,
    tab: Held<Option<Rc<Tab>>>,
    timer: Timer,
}

/// "(3) Inbox": 3.
fn unread(title: &str) -> Option<&str> {
    let inside = title.strip_prefix('(')?.split_once(')')?.0;
    let digits = inside.strip_suffix('+').unwrap_or(inside);
    (!digits.is_empty() && digits.chars().all(char::is_numeric)).then_some(digits)
}

/// "mail.example · 3 unread · Asleep".
fn status(tab: &Tab) -> String {
    let url = tab.url.get();
    let host = host_of(&url);
    let mut parts = vec![if host.is_empty() { bare(&url).to_string() } else { host }];
    parts.extend(unread(&tab.title.get()).map(|n| format!("{n} unread")));
    if tab.asleep() {
        parts.push("Asleep".into());
    }
    parts.retain(|p| !p.is_empty());
    parts.join(" · ")
}

impl Preview {
    pub fn new() -> Rc<Self> {
        let root = gtk::Box::builder().orientation(Orientation::Vertical).visible(false).can_target(false).halign(Align::Start).valign(Align::Start);
        let root = root.css_classes(["preview"]).overflow(gtk::Overflow::Hidden).build();
        let (framed, picture) = pictures::frame(WIDTH, HEIGHT);
        root.append(&framed);
        let words = gtk::Box::builder().orientation(Orientation::Vertical).spacing(2).css_classes(["preview-words"]).width_request(WIDTH).build();
        let label = |css: &str| {
            let label = gtk::Label::builder().xalign(0.0).max_width_chars(1).hexpand(true).ellipsize(pango::EllipsizeMode::End);
            let label = label.css_classes([css]).build();
            words.append(&label);
            label
        };
        let (title, detail) = (label("preview-title"), label("preview-detail"));
        root.append(&words);
        Rc::new(Self { root, framed, picture, title, detail, window: Held::default(), tab: Held::default(), timer: Timer::default() })
    }

    pub fn belongs_to(&self, w: &Rc<Window>) {
        self.window.set(Rc::downgrade(w));
    }

    /// The pointer is on this tab's pin; None: it left.
    pub fn over(self: &Rc<Self>, tab: Option<&Rc<Tab>>) {
        self.timer.stop();
        let own = self;
        match tab {
            None if self.root.is_visible() => self.timer.start(GRACE_MS, clone!(#[weak] own, move || own.hide())),
            None => {}
            Some(tab) => {
                let wait = if self.root.is_visible() { NEXT_MS } else { REST_MS };
                self.timer.start(wait, clone!(#[weak] own, #[weak] tab, move || own.show(&tab)));
            }
        }
    }

    pub fn hide(&self) {
        self.timer.stop();
        self.root.set_visible(false);
        self.tab.set(None);
    }

    fn show(self: &Rc<Self>, tab: &Rc<Tab>) {
        let Some(w) = self.window.get().upgrade().filter(|w| !w.site_card.is_open()) else { return };
        let Some(b) = w.column.anchor_for(tab).filter(|a| a.is_mapped()).and_then(|a| a.compute_bounds(&w.root)) else { return };
        self.tab.set(Some(tab.clone()));
        self.fill();
        let side = w.column.side.get();
        let (mut x, mut y) = (b.x() as i32, b.y() as i32);
        match side.as_str() {
            "top" => y += b.height() as i32 + 8,
            "bottom" => y -= self.root.measure(Orientation::Vertical, -1).1 + 10,
            "left" => x += b.width() as i32 + 8,
            _ => x -= WIDTH + 10,
        }
        self.root.set_margin_start(x.max(0));
        self.root.set_margin_top(y.max(0));
        self.root.set_visible(true);
        let own = self;
        pictures::take(tab, clone!(#[weak] own, #[weak] tab, move || {
            if own.tab.get().is_some_and(|t| Rc::ptr_eq(&t, &tab)) {
                own.fill();
            }
        }));
    }

    fn fill(&self) {
        let Some(tab) = self.tab.get() else { return };
        let picture = tab.picture.get();
        self.framed.set_visible(picture.is_some());
        self.picture.set_paintable(picture.as_ref());
        self.title.set_label(&tab.shown_title());
        self.detail.set_label(&status(&tab));
    }
}
