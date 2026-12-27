//! Seek's own pages, at seek:// addresses, each in a file of its own. Widgets in
//! a tab, with no web view behind them. No website can open one.

use adw::prelude::*;
use gtk::{glib, glib::clone};
use std::any::Any;
use std::rc::{Rc, Weak};

use crate::app::App;
use crate::tab::Tab;
use crate::window::Window;
use crate::{boards_page, bookmarks_page, downloads_page, history_page, import_page, memory_page, models_page, passwords_page, plate, settings_page, spaces_page, sync_page, welcome};

pub const SCHEME: &str = "seek://";

type Make = fn(Here) -> Page;

/// name, title, icon, whether it is opened from Settings (so has the way there
/// at its top), and what makes it.
const PAGES: [(&str, &str, &str, bool, Make); 13] = [
    ("settings", "Settings", "preferences-system-symbolic", false, settings_page::make),
    ("history", "History", "document-open-recent-symbolic", false, history_page::make),
    ("downloads", "Downloads", "folder-download-symbolic", false, downloads_page::make),
    ("bookmarks", "Bookmarks", "user-bookmarks-symbolic", false, bookmarks_page::make),
    ("boards", "Boards", "view-paged-symbolic", false, boards_page::make),
    ("passwords", "Passwords", "dialog-password-symbolic", true, passwords_page::make),
    ("import", "Bring Things Over", "document-send-symbolic", true, import_page::make),
    ("sync", "Sync", "emblem-synchronizing-symbolic", true, sync_page::make),
    ("models", "Models", "chat-message-new-symbolic", true, models_page::make),
    ("welcome", "Welcome", "starred-symbolic", false, welcome::make),
    ("spaces", "Spaces", "view-grid-symbolic", true, spaces_page::make),
    ("memory", "Tab Memory", "power-profile-performance-symbolic", true, memory_page::make),
    ("closed", "Closed Tabs", "user-trash-symbolic", true, history_page::make_closed),
];

/// settings, history, downloads and so on; "" for a seek:// address that is none
/// of them; None for any other address.
pub fn kind_of(url: &str) -> Option<&'static str> {
    if !url.get(..SCHEME.len())?.eq_ignore_ascii_case(SCHEME) {
        return None;
    }
    let name = url[SCHEME.len()..].trim_matches('/').split(['/', '?']).next().unwrap_or("").to_lowercase();
    Some(PAGES.iter().find(|p| p.0 == name).map_or("", |p| p.0))
}

pub fn title_of(url: &str) -> &'static str {
    let kind = kind_of(url);
    PAGES.iter().find(|p| Some(p.0) == kind).map_or("Nothing here", |p| p.1)
}

pub fn icon_of(url: &str) -> Option<&'static str> {
    let kind = kind_of(url)?;
    Some(PAGES.iter().find(|p| p.0 == kind).map_or("dialog-question-symbolic", |p| p.2))
}

/// The tab a page is in, for what its buttons do: never held, only looked up.
#[derive(Clone)]
pub struct Here {
    app: Weak<App>,
    id: u64,
    pub url: String,
}

impl Here {
    pub fn app(&self) -> Option<Rc<App>> {
        self.app.upgrade()
    }

    pub fn both(&self) -> Option<(Rc<Window>, Rc<Tab>)> {
        self.app()?.find(self.id)
    }

    pub fn with(&self, act: impl FnOnce(&Rc<Window>, &Rc<Tab>)) {
        if let Some((w, tab)) = self.both() {
            act(&w, &tab);
        }
    }

    /// Once the press is over: its button goes with this page.
    pub fn soon(&self, act: impl FnOnce(&Rc<Window>, &Rc<Tab>) + 'static) {
        let here = self.clone();
        glib::idle_add_local_once(move || here.with(act));
    }

    /// An address in a card: a click opens it, a middle click behind this page.
    pub fn link(&self, line: &plate::Line, url: &str) -> gtk::Button {
        let open = |select: bool| {
            let (here, url) = (self.clone(), url.to_string());
            move || here.with(|w, tab| drop(w.open_after(&url, Some(tab), select)))
        };
        let b = plate::pressed(line, open(true));
        let (aside, behind) = (gtk::GestureClick::builder().button(2).build(), open(false));
        aside.connect_released(move |_, _, _, _| behind());
        b.add_controller(aside);
        b
    }
}

pub struct Page {
    pub root: gtk::Box,
    scroller: Option<gtk::ScrolledWindow>,
    pub find: Option<gtk::SearchEntry>,
    /// The address that brings one back to where this page is now.
    spot: Box<dyn Fn() -> String>,
    /// What its widgets' handlers only point at.
    _own: Option<Rc<dyn Any>>,
}

impl Page {
    pub fn new(here: &Here, own: Rc<dyn Any>, content: &impl IsA<gtk::Widget>, scroller: &gtk::ScrolledWindow, find: &gtk::SearchEntry) -> Self {
        let url = here.url.clone();
        let root = plate::vbox("plate", 0);
        root.append(content);
        Self { root, scroller: Some(scroller.clone()), find: Some(find.clone()), spot: Box::new(move || url.clone()), _own: Some(own) }
    }

    /// One with nothing to look for in it.
    pub fn plain(here: &Here, own: Rc<dyn Any>, scroller: &gtk::ScrolledWindow) -> Self {
        let url = here.url.clone();
        let root = plate::vbox("plate", 0);
        root.append(scroller);
        Self { root, scroller: Some(scroller.clone()), find: None, spot: Box::new(move || url.clone()), _own: Some(own) }
    }

    /// One that doesn't scroll as a whole.
    pub fn whole(here: &Here, own: Rc<dyn Any>, content: &impl IsA<gtk::Widget>) -> Self {
        let url = here.url.clone();
        let root = plate::vbox("plate", 0);
        root.append(content);
        Self { root, scroller: None, find: None, spot: Box::new(move || url.clone()), _own: Some(own) }
    }

    pub fn at(mut self, spot: impl Fn() -> String + 'static) -> Self {
        self.spot = Box::new(spot);
        self
    }

    pub fn spot(&self) -> String {
        (self.spot)()
    }

    pub fn depth(&self) -> f64 {
        self.scroller.as_ref().map_or(0.0, |s| s.vadjustment().value())
    }

    /// Where it was scrolled to before, as soon as it is long enough again.
    pub fn scroll_down(&self, to: f64) {
        let Some(scroller) = self.scroller.as_ref().filter(|_| to > 0.0) else { return };
        let left = std::cell::Cell::new(60); // frames
        scroller.add_tick_callback(move |s, _| {
            left.set(left.get() - 1);
            let at = s.vadjustment();
            let there = at.upper() - at.page_size() >= to - 1.0;
            if there {
                at.set_value(to);
            }
            if there || left.get() == 0 { glib::ControlFlow::Break } else { glib::ControlFlow::Continue }
        });
    }

    pub fn focus_find(&self) {
        if let Some(find) = &self.find {
            find.grab_focus();
            find.select_region(0, -1);
        }
    }
}

pub fn make(w: &Rc<Window>, tab: &Rc<Tab>) -> Rc<Page> {
    plate::load_css();
    let here = Here { app: Rc::downgrade(&w.app), id: tab.id, url: tab.url.get() };
    let kind = kind_of(&here.url);
    let page = match PAGES.iter().find(|p| Some(p.0) == kind) {
        Some((.., of_settings, make)) => {
            let page = make(here.clone());
            if *of_settings {
                page.root.prepend(&way(&here));
            }
            page
        }
        None => {
            let names: Vec<_> = PAGES.iter().filter(|p| p.0 != "welcome").map(|p| format!("{SCHEME}{}", p.0)).collect();
            let root = plate::vbox("plate", 0);
            let said = plate::words(&format!("Seek has no page here. It has {}.", names.join(", ")), "plate-nothing");
            said.set_halign(gtk::Align::Center);
            root.append(&said);
            let url = here.url.clone();
            Page { root, scroller: None, find: None, spot: Box::new(move || url.clone()), _own: None }
        }
    };
    page.root.set_hexpand(true);
    page.root.set_vexpand(true);
    // A mouse's own Back and Forward.
    let mouse = gtk::GestureClick::builder().button(0).propagation_phase(gtk::PropagationPhase::Capture).build();
    mouse.connect_pressed(clone!(#[strong] here, move |g, _, _, _| {
        let back = match g.current_button() {
            8 => true,
            9 => false,
            _ => return,
        };
        g.set_state(gtk::EventSequenceState::Claimed);
        here.soon(move |w, tab| w.step(tab, back));
    }));
    page.root.add_controller(mouse);
    Rc::new(page)
}

/// The way back to Settings.
fn way(here: &Here) -> gtk::Button {
    let inside = gtk::Box::new(gtk::Orientation::Horizontal, 5);
    inside.append(&gtk::Image::from_icon_name("go-previous-symbolic"));
    inside.append(&gtk::Label::new(Some("Settings")));
    let way = gtk::Button::builder().child(&inside).halign(gtk::Align::Start).tooltip_text("Back to Settings").css_classes(["plate-way"]).build();
    way.connect_clicked(clone!(#[strong] here, move |_| here.soon(|w, tab| w.visit(tab, "seek://settings"))));
    way
}
