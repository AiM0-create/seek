//! What a window does for its pages and tabs: Seek's own pages, back and
//! forward, zoom, print, reading mode, the site card, pins, the line at the foot.

use adw::prelude::*;
use gtk::{glib, glib::clone, PositionType};
use seek_core::storage::Zoom;
use std::rc::Rc;
use webkit::prelude::*;

use crate::app::App;
use crate::engine::{host_of, WORLD};
use crate::field::Mode;
use crate::menu::Menu;
use crate::page::run;
use crate::pages;
use crate::tab::Tab;
use crate::window::Window;

const TOAST_MS: u64 = 2600;
const OFFER_MS: u64 = 8000;

/// Something to press in a toast.
pub type Offer = (&'static str, Box<dyn Fn()>);

impl Window {
    /// A line at the bottom for a moment; longer with something to press.
    pub fn toast(&self, text: &str) {
        self.toast_with(text, vec![]);
    }

    pub fn toast_with(&self, text: &str, offers: Vec<Offer>) {
        let toast = &self.toast;
        while let Some(old) = toast.first_child() {
            toast.remove(&old);
        }
        toast.append(&gtk::Label::builder().label(text).ellipsize(gtk::pango::EllipsizeMode::Middle).build());
        toast.set_can_target(!offers.is_empty());
        let ms = if offers.is_empty() { TOAST_MS } else { OFFER_MS };
        for (label, act) in offers {
            let b = gtk::Button::with_label(label);
            b.connect_clicked(clone!(#[weak] toast, move |_| {
                toast.set_visible(false);
                act();
            }));
            toast.append(&b);
        }
        toast.set_visible(true);
        self.toast_timer.start(ms, clone!(#[weak] toast, move || toast.set_visible(false)));
    }

    // -- Seek's own pages, and the way back from them ----------------------------------

    /// One of Seek's own pages ("history", or its address). From another of them it
    /// opens in the same tab, and Back returns; else in the tab that has it, or a
    /// new one.
    pub fn open_page(self: &Rc<Self>, page: &str) {
        let url = if page.starts_with(pages::SCHEME) { page.into() } else { format!("{}{page}", pages::SCHEME) };
        let kind = pages::kind_of(&url);
        let here = self.active();
        if let Some(here) = here.as_ref().filter(|t| t.native.get().is_some() && !t.pinned.get() && pages::kind_of(&t.url.get()) != kind) {
            return self.visit(here, &url);
        }
        let same = |t: &Rc<Tab>| pages::kind_of(&t.url.get()) == kind;
        match here.into_iter().chain(self.tabs.get()).find(same) {
            Some(tab) => self.select(&tab),
            None => drop(self.open_tab(&url, true)),
        }
    }

    /// From a page of Seek's own: beside its tab.
    pub fn open_beside(self: &Rc<Self>, url: &str, tab: &Rc<Tab>, select: bool) -> Rc<Tab> {
        let at = self.tabs.get().iter().position(|t| Rc::ptr_eq(t, tab)).map(|i| i + 1);
        self.open_at(url, at, select)
    }

    /// An address somebody chose, in this tab.
    pub fn load(self: &Rc<Self>, tab: &Rc<Tab>, url: &str) {
        if let Some(page) = tab.native.get().filter(|_| url != tab.url.get()) {
            tab.trail.update(|all| all.push(page.spot()));
            tab.onward.set(vec![]);
        }
        self.go(tab, url);
    }

    /// One of Seek's own pages, in this tab. To the one it was come to from, that
    /// is a step back.
    pub fn visit(self: &Rc<Self>, tab: &Rc<Tab>, url: &str) {
        let settings = |was: &String| url == "seek://settings" && pages::kind_of(was) == Some("settings"); // in the section it was in
        if tab.trail.get().last().is_some_and(|was| was == url || settings(was)) {
            self.step(tab, true);
        } else {
            self.load(tab, url);
        }
    }

    pub fn step(self: &Rc<Self>, tab: &Rc<Tab>, back: bool) {
        if let Some(view) = tab.view() {
            if back && view.can_go_back() {
                return view.go_back();
            } else if !back && view.can_go_forward() {
                return view.go_forward();
            }
        }
        let (there, here) = if back { (&tab.trail, &tab.onward) } else { (&tab.onward, &tab.trail) };
        if !back && tab.native.get().is_none() {
            return;
        }
        let Some(url) = there.update(|all| all.pop()) else { return };
        here.update(|all| all.push(tab.native.get().map_or_else(|| tab.url.get(), |p| p.spot())));
        self.go(tab, &url);
        if let Some(page) = tab.native.get() {
            page.scroll_down(tab.depths.get().get(&url).copied().unwrap_or(0.0));
        }
    }

    pub fn show_native(self: &Rc<Self>, tab: &Rc<Tab>) {
        self.drop_view(tab);
        self.drop_native(tab);
        tab.state.set(None);
        tab.failed.set(false);
        tab.title.set(pages::title_of(&tab.url.get()).into());
        let page = pages::make(self, tab);
        tab.page.append(&page.root);
        tab.native.set(Some(page));
        self.changed(tab);
    }

    pub fn drop_native(&self, tab: &Rc<Tab>) {
        if let Some(page) = tab.native.take() {
            tab.depths.update(|all| all.insert(page.spot(), page.depth()));
            tab.page.remove(&page.root);
            tab.title.set(String::new());
        }
    }

    // -- the page in front -----------------------------------------------------------------

    pub fn copy_url(&self, tab: &Rc<Tab>) {
        if !tab.url.get().is_empty() {
            self.win.clipboard().set_text(&tab.url.get());
            self.toast("Address copied");
        }
    }

    pub fn copy_clean(&self) {
        let url = self.active().map(|t| t.url.get()).unwrap_or_default();
        if !url.is_empty() {
            self.win.clipboard().set_text(&seek_core::address::clean(&url));
            self.toast("Clean link copied");
        }
    }

    /// In or out by `by`, or back to 100% for 0. The site keeps it (zoom.json).
    pub fn zoom(&self, by: f64, tab: &Rc<Tab>) {
        let Some(view) = tab.view() else { return };
        let zoom = if by == 0.0 { 1.0 } else { Zoom::clamp(view.zoom_level() + by) };
        view.set_zoom_level(zoom);
        self.app.keep_zoom(&host_of(&tab.url.get()), zoom);
        self.toast(&format!("{:.0}%", zoom * 100.0));
    }

    /// The page's print dialog (WebKit's, over this window).
    pub fn print_page(&self, tab: &Rc<Tab>) {
        if let Some(view) = tab.view() {
            webkit::PrintOperation::new(&view).run_dialog(Some(&self.win));
        }
    }

    pub fn toggle_reader(self: &Rc<Self>, tab: &Rc<Tab>) {
        let Some(view) = tab.view() else { return };
        if tab.reading.take() {
            return view.reload();
        }
        let none = None::<&gtk::gio::Cancellable>;
        view.evaluate_javascript(include_str!("../../../seek/reader.js"), Some(WORLD), None, none, clone!(#[weak(rename_to = w)] self, #[weak] tab, move |said| {
            if said.is_ok_and(|v| v.to_boolean()) {
                tab.reading.set(true);
            } else {
                w.toast("Couldn't find an article on this page");
            }
        }));
    }

    /// A click on the page hides what it was on, there and from then on.
    pub fn start_hiding(&self, tab: &Rc<Tab>) {
        if let Some(view) = tab.view() {
            self.app.picking.set(Some(tab.id));
            run(&view, "__seek.picker()");
            view.grab_focus();
        }
    }

    pub fn open_find(&self) {
        match self.active().and_then(|t| t.native.get()) {
            Some(page) => page.focus_find(),
            None => self.find.open(),
        }
    }

    pub fn inspect(&self) {
        if let Some(inspector) = self.active().and_then(|t| t.view()).and_then(|v| v.inspector()) {
            inspector.show();
        }
    }

    // -- the site ----------------------------------------------------------------------------

    /// The site card for `tab`, hanging from what was pressed, or from where the tab
    /// is. Again for the same tab, it goes.
    pub fn open_site_card(self: &Rc<Self>, tab: &Rc<Tab>, anchor: Option<gtk::Widget>) {
        if tab.url.get().is_empty() || tab.native.get().is_some() {
            return;
        }
        let card = &self.site_card;
        if card.is_open() {
            let again = card.tab.get().is_some_and(|t| Rc::ptr_eq(&t, tab));
            card.close();
            if again {
                return;
            }
        }
        let foot: gtk::Widget = self.column.site.clone().upcast();
        let row = || Some(tab.row.get()).filter(|r| r.is_mapped()).or(Some(foot.clone()));
        let anchor = anchor.or_else(row);
        let side = match &anchor {
            Some(a) if *a == foot => PositionType::Top,
            Some(a) if a.is_ancestor(&self.bar.root) => PositionType::Bottom,
            _ => PositionType::Right,
        };
        card.open(tab, anchor.as_ref(), side);
    }

    pub fn set_blocking(self: &Rc<Self>, host: &str, on: bool) {
        self.app.shield.set_allowed(host, !on, self.app.engine.content.block_ads.get());
        for (w, tab) in self.app.tabs_on(host) {
            if let Some(view) = tab.view() {
                w.rebuild(&tab, &view, &tab.url.get());
            }
        }
        self.show();
        self.toast(&format!("Blocking {} for {host}", if on { "on" } else { "off" }));
    }

    pub fn toggle_pin(self: &Rc<Self>, tab: &Rc<Tab>) {
        let pin = !tab.pinned.get();
        self.tabs.update(|all| all.retain(|t| !Rc::ptr_eq(t, tab)));
        self.refresh(); // its row goes
        tab.dress(pin);
        tab.home.set(pin.then(|| tab.url.get()));
        self.wire(tab);
        self.tabs.update(|all| {
            let pins = all.iter().filter(|t| t.pinned.get()).count();
            all.insert(pins, tab.clone());
        });
        self.refresh();
        self.app.save_soon();
        self.toast(if pin { "Pinned" } else { "Unpinned" });
    }

    // -- the main menu --------------------------------------------------------------------------

    pub fn fill_menu(self: &Rc<Self>, menu: &Menu) {
        menu.empty();
        let item = |label: &str, key: &str, act: fn(&Rc<Window>)| {
            let w = self;
            menu.item(label, key, clone!(#[weak] w, move || act(&w)));
        };
        item("New Tab", "Ctrl+T", |w| w.field.open(Mode::New));
        item("New Window", "Ctrl+N", |w| w.app.fresh_window());
        if self.can_reopen() {
            item("Reopen Closed Tab", "Ctrl+Shift+T", |w| w.reopen());
        }
        item("Find an Open Tab…", "Ctrl+K", |w| w.field.open(Mode::Tabs));
        menu.line();
        item(if self.folded.get() { "Show Tabs" } else { "Hide Tabs" }, "Ctrl+S", |w| w.fold(!w.folded.get()));
        if !self.app.is_on("show_address") {
            item("Show the Address Bar", "", |w| w.app.set("show_address", true.into()));
        }
        menu.line();
        item("History", "Ctrl+H", |w| w.open_page("history"));
        item("Downloads", "Ctrl+J", |w| w.open_page("downloads"));
        item("Tab Memory", "", |w| w.open_page("memory"));
        menu.line();
        item("Settings", "Ctrl+,", |w| w.open_page("settings"));
        item(if self.win.is_fullscreen() { "Leave Full Screen" } else { "Full Screen" }, "F11", |w| w.toggle_fullscreen());
        item("Keyboard Shortcuts", "Ctrl+?", |w| crate::shortcuts::show(&w.win));
        item("Quit", "Ctrl+Q", |w| w.app.quit());
    }

    pub fn toggle_fullscreen(&self) {
        if self.win.is_fullscreen() { self.win.unfullscreen() } else { self.win.fullscreen() }
    }
}

impl App {
    /// Said in the window in front.
    pub fn toast(&self, text: &str) {
        self.toast_with(text, vec![]);
    }

    pub fn toast_with(&self, text: &str, offers: Vec<Offer>) {
        if let Some(w) = self.front() {
            w.toast_with(text, offers);
        }
    }

    /// Every open page on `host` or under it.
    pub fn tabs_on(&self, host: &str) -> Vec<(Rc<Window>, Rc<Tab>)> {
        let on = |t: &Tab| {
            let h = host_of(&t.url.get());
            t.view().is_some() && !host.is_empty() && (h == host || h.strip_suffix(host).is_some_and(|rest| rest.ends_with('.')))
        };
        self.all_tabs().into_iter().filter(|(_, t)| on(t)).collect()
    }
}

/// `idle`, for what may take away the widget that asked for it.
pub fn later(act: impl FnOnce() + 'static) {
    glib::idle_add_local_once(act);
}
