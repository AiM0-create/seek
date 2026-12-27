//! Peek: Shift+click a link and its page opens in a panel over the one you are
//! reading. Esc, a click outside, or × puts it away; "Open as Tab" moves the very
//! same page into the column, already loaded.

use gtk::{glib, glib::clone, graphene, pango, prelude::*, Orientation};
use seek_core::names::display;
use serde_json::json;
use std::rc::{Rc, Weak};

use crate::engine::host_of;
use crate::held::Held;
use crate::motion::ScaleBin;
use crate::tab::Tab;
use crate::window::Window;

const INSET: i32 = 24;

/// Over the card: a dimmed backdrop and a panel inset 24 px. Its tab is a real one
/// that is in no row, so the column never shows it.
pub struct Peek {
    pub root: gtk::Box,
    panel: gtk::Box,
    host: gtk::Label,
    lock: gtk::Image,
    bin: ScaleBin,
    window: Held<Weak<Window>>,
    tab: Held<Option<Rc<Tab>>>,
    pub origin: Held<Option<Rc<Tab>>>,
}

impl Peek {
    pub fn new() -> Rc<Self> {
        let root = gtk::Box::builder().orientation(Orientation::Vertical).css_classes(["peek-backdrop"]).hexpand(true).vexpand(true);
        let root = root.visible(false).build();
        let panel = gtk::Box::builder().orientation(Orientation::Vertical).css_classes(["peek"]).overflow(gtk::Overflow::Hidden);
        let panel = panel.hexpand(true).vexpand(true).build();
        let bar = gtk::Box::builder().spacing(6).css_classes(["peek-bar"]).build();
        // The end of a host says whose it is.
        let host = gtk::Label::builder().xalign(0.0).hexpand(true).css_classes(["peek-host"]).ellipsize(pango::EllipsizeMode::Start).build();
        let lock = gtk::Image::builder().icon_name("channel-insecure-symbolic").pixel_size(12).css_classes(["unsafe"]).build();
        let keep = gtk::Button::builder().label("Open as Tab").css_classes(["peek-keep"]).build();
        let x = gtk::Button::builder().icon_name("window-close-symbolic").tooltip_text("Close").css_classes(["peek-close"]).build();
        bar.append(&lock);
        bar.append(&host);
        bar.append(&keep);
        bar.append(&x);
        panel.append(&bar);
        let bin = ScaleBin::new(&panel);
        bin.set_margin_top(INSET);
        bin.set_margin_bottom(INSET);
        bin.set_margin_start(INSET);
        bin.set_margin_end(INSET);
        bin.set_hexpand(true);
        bin.set_vexpand(true);
        root.append(&bin);
        let peek = Rc::new(Self { root, panel, host, lock, bin, window: Held::default(), tab: Held::default(), origin: Held::default() });
        keep.connect_clicked(clone!(#[weak] peek, move |_| peek.keep()));
        x.connect_clicked(clone!(#[weak] peek, move |_| peek.close(true)));
        let click = gtk::GestureClick::builder().button(0).propagation_phase(gtk::PropagationPhase::Capture).build();
        click.connect_pressed(clone!(#[weak] peek, move |g, _, x, y| {
            let inside = peek.panel.compute_bounds(&peek.root).is_some_and(|b| b.contains_point(&graphene::Point::new(x as f32, y as f32)));
            if !inside {
                peek.close(true);
                g.set_state(gtk::EventSequenceState::Claimed);
            }
        }));
        peek.root.add_controller(click);
        peek
    }

    pub fn belongs_to(&self, w: &Rc<Window>) {
        self.window.set(Rc::downgrade(w));
    }

    pub fn tab(&self) -> Option<Rc<Tab>> {
        self.tab.get()
    }

    pub fn open(self: &Rc<Self>, uri: &str, from: &Rc<Tab>) {
        let Some(w) = self.window.get().upgrade() else { return };
        let again = self.tab.get().is_some_and(|t| Rc::ptr_eq(&t, from));
        let origin = if again { self.origin.get() } else { Some(from.clone()) };
        self.discard(&w); // a second peek replaces the first
        self.origin.set(origin);
        let tab = Tab::new(&json!({"url": uri, "title": "", "pinned": false}), &from.profile);
        tab.inside.set(Rc::downgrade(&w));
        tab.page.set_vexpand(true);
        self.tab.set(Some(tab.clone()));
        self.panel.append(&tab.page);
        self.update();
        let top = w.stack.compute_bounds(&w.card).map_or(0, |b| b.y() as i32); // under the address bar, not across it
        self.bin.set_margin_top(INSET + top);
        self.root.set_visible(true);
        self.bin.come_in();
        w.wake(&tab); // it is in sight: it loads now
        glib::idle_add_local_once(clone!(#[weak] tab, #[weak(rename_to = peek)] self, move || {
            if let Some(view) = tab.view().filter(|_| peek.tab.get().is_some_and(|t| Rc::ptr_eq(&t, &tab))) {
                view.grab_focus();
            }
        }));
    }

    pub fn update(&self) {
        let Some(tab) = self.tab.get() else { return };
        let url = tab.url.get();
        let host = display(&host_of(&url));
        self.host.set_label(if host.is_empty() { &url } else { &host });
        self.lock.set_visible(url.starts_with("http") && !tab.safe());
    }

    /// Let go of the tab and its page.
    fn discard(&self, w: &Rc<Window>) {
        self.origin.set(None);
        let Some(tab) = self.tab.take() else { return };
        w.let_go(&tab);
        if tab.page.parent().as_ref() == Some(self.panel.upcast_ref()) {
            self.panel.remove(&tab.page);
        }
    }

    pub fn close(&self, focus: bool) {
        let Some(w) = self.window.get().upgrade().filter(|_| self.tab.get().is_some()) else { return };
        self.discard(&w);
        self.bin.settle();
        self.root.set_visible(false);
        w.find.again(); // it goes on with the page under it
        if let Some(view) = w.active().and_then(|t| t.view()).filter(|_| focus && !w.field.root.is_visible()) {
            view.grab_focus();
        }
    }

    /// The same tab, with its loaded page, into the column after the page it was
    /// peeked from.
    pub fn keep(&self) {
        let (Some(w), Some(tab), origin) = (self.window.get().upgrade(), self.tab.take(), self.origin.take()) else { return };
        self.panel.remove(&tab.page);
        self.bin.settle();
        self.root.set_visible(false);
        w.adopt_tab(&tab, origin.as_ref());
    }
}
