//! A browser window: the tab column, and the page on a rounded card.

use adw::prelude::*;
use gtk::{gdk, glib, glib::clone, pango, Align};
use seek_core::session;
use serde_json::{json, Value};
use std::cell::Cell;
use std::rc::Rc;
use webkit::prelude::*;

use crate::app::App;
use crate::bar::Bar;
use crate::column::Column;
use crate::field::{Field, Mode};
use crate::held::Held;
use crate::tab::{now, Tab};

const GAP: i32 = 8; // around the card

pub struct Window {
    pub app: Rc<App>,
    pub win: adw::ApplicationWindow,
    pub tabs: Held<Vec<Rc<Tab>>>,
    active: Held<Option<Rc<Tab>>>,
    closed: Held<Vec<(Value, usize)>>, // for Ctrl+Shift+T
    folded: Cell<bool>,
    column: Column,
    pub bar: Bar,
    pub card: gtk::Overlay,
    stack: gtk::Stack,
    progress: gtk::ProgressBar,
    pub link: gtk::Label,
    pub field: Rc<Field>,
}

impl Window {
    pub fn new(app: &Rc<App>) -> Rc<Self> {
        let win = adw::ApplicationWindow::builder().application(&app.gtk).title("Seek").default_width(1280).default_height(820);
        let win = win.css_classes(["seek-window"]).build();
        let width = app.settings.borrow().values["sidebar_width"].as_i64().unwrap_or(232) as i32;
        let column = Column::new(width);
        let bar = Bar::new();
        let stack = gtk::Stack::builder().vexpand(true).build();
        stack.add_named(&gtk::Box::default(), Some("empty"));
        let page = gtk::Box::builder().orientation(gtk::Orientation::Vertical).build();
        page.append(&bar.root);
        page.append(&stack);
        let card = gtk::Overlay::builder().child(&page).css_classes(["card"]).overflow(gtk::Overflow::Hidden).hexpand(true).vexpand(true);
        let card = card.margin_top(GAP).margin_bottom(GAP).margin_start(GAP).margin_end(GAP).build();
        let progress = gtk::ProgressBar::builder().valign(Align::Start).can_target(false).visible(false).css_classes(["loading-line"]).build();
        card.add_overlay(&progress);
        let link = gtk::Label::builder().halign(Align::Start).valign(Align::End).can_target(false).visible(false).max_width_chars(90);
        let link = link.ellipsize(pango::EllipsizeMode::Middle).css_classes(["status-line"]).build();
        card.add_overlay(&link);
        let field = Field::new();
        card.add_overlay(&field.root);
        let all = gtk::Box::default();
        all.append(&column.root);
        all.append(&card);
        win.set_content(Some(&all));

        let w = Rc::new(Self {
            app: app.clone(),
            win,
            tabs: Held::default(),
            active: Held::default(),
            closed: Held::default(),
            folded: Cell::new(false),
            column,
            bar,
            card,
            stack,
            progress,
            link,
            field,
        });
        w.field.belongs_to(&w);
        w.listen();
        w.refresh();
        w
    }

    fn listen(self: &Rc<Self>) {
        let w = self;
        let style = adw::StyleManager::default();
        let follow = clone!(#[weak] w, move |s: &adw::StyleManager| {
            if s.is_dark() { w.win.add_css_class("dark") } else { w.win.remove_css_class("dark") }
        });
        follow(&style);
        style.connect_dark_notify(follow);
        w.column.fold.connect_clicked(clone!(#[weak] w, move |_| w.fold(true)));
        w.bar.tabs.connect_clicked(clone!(#[weak] w, move |_| w.fold(false)));
        w.bar.back.connect_clicked(clone!(#[weak] w, move |_| w.with_view(|v| v.go_back())));
        w.bar.forward.connect_clicked(clone!(#[weak] w, move |_| w.with_view(|v| v.go_forward())));
        w.bar.reload.connect_clicked(clone!(#[weak] w, move |_| w.with_view(|v| if v.is_loading() { v.stop_loading() } else { v.reload() })));
        w.bar.address.connect_clicked(clone!(#[weak] w, move |_| w.field.open(Mode::Here)));
        let press = gtk::GestureClick::new();
        press.connect_released(clone!(#[weak] w, move |_, _, _, _| w.field.open(Mode::New)));
        w.column.new_tab.add_controller(press);
        w.column.menu.set_popover(Some(&w.menu()));

        let keys = gtk::EventControllerKey::builder().propagation_phase(gtk::PropagationPhase::Capture).build();
        keys.connect_key_pressed(clone!(#[weak] w, #[upgrade_or] glib::Propagation::Proceed, move |_, key, _, held| {
            if w.key(key, held) { glib::Propagation::Stop } else { glib::Propagation::Proceed }
        }));
        w.win.add_controller(keys);
        w.win.connect_default_width_notify(clone!(#[weak] w, move |_| w.field.place(&w)));
        w.win.connect_close_request(clone!(#[weak] w, #[upgrade_or] glib::Propagation::Proceed, move |_| {
            w.app.closing(&w);
            glib::Propagation::Proceed
        }));
    }

    fn menu(self: &Rc<Self>) -> gtk::Popover {
        let w = self;
        let all = gtk::Box::builder().orientation(gtk::Orientation::Vertical).css_classes(["menu-box"]).build();
        let popover = gtk::Popover::builder().child(&all).css_classes(["menu"]).has_arrow(false).build();
        let item = |label: &str, key: &str, act: fn(&Rc<Window>)| {
            let line = gtk::Box::builder().spacing(12).build();
            line.append(&gtk::Label::builder().label(label).xalign(0.0).hexpand(true).build());
            line.append(&gtk::Label::builder().label(key).css_classes(["dim"]).build());
            let b = gtk::Button::builder().child(&line).css_classes(["flat", "menu-item"]).build();
            b.connect_clicked(clone!(#[weak] w, #[weak] popover, move |_| {
                popover.popdown();
                act(&w);
            }));
            all.append(&b);
        };
        item("New Tab", "Ctrl+T", |w| w.field.open(Mode::New));
        item("New Window", "Ctrl+N", |w| w.app.fresh_window());
        item("Reopen Closed Tab", "Ctrl+Shift+T", |w| w.reopen());
        item("Find a Tab", "Ctrl+K", |w| w.field.open(Mode::Tabs));
        item("Quit", "Ctrl+Q", |w| w.app.quit());
        popover
    }

    // -- tabs ------------------------------------------------------------------------

    pub fn active(&self) -> Option<Rc<Tab>> {
        self.active.get()
    }

    pub fn on_screen(&self, tab: &Rc<Tab>) -> bool {
        self.active().is_some_and(|a| Rc::ptr_eq(&a, tab))
    }

    fn with_view(&self, act: impl Fn(&webkit::WebView)) {
        if let Some(view) = self.active().and_then(|t| t.view()) {
            act(&view);
        }
    }

    pub fn open_tab(self: &Rc<Self>, url: &str, select: bool) -> Rc<Tab> {
        let tab = self.add(&json!({"url": url, "title": "", "pinned": false}), None);
        if select {
            self.select(&tab);
        } else {
            self.wake(&tab);
        }
        tab
    }

    /// A tab from a record, asleep, at a place or the end.
    pub fn add(self: &Rc<Self>, record: &Value, at: Option<usize>) -> Rc<Tab> {
        let (w, tab) = (self, Rc::new(Tab::new(record)));
        if tab.pinned {
            if let Some(pin) = tab.row.downcast_ref::<gtk::Button>() {
                pin.connect_clicked(clone!(#[weak] w, #[weak] tab, move |_| w.select(&tab)));
            }
        }
        let click = gtk::GestureClick::builder().button(0).build();
        click.connect_pressed(clone!(#[weak] w, #[weak] tab, move |g, _, _, _| match g.current_button() {
            1 => w.select(&tab),
            2 => w.close_tab(&tab),
            _ => {}
        }));
        tab.row.add_controller(click);
        tab.close.connect_clicked(clone!(#[weak] w, #[weak] tab, move |_| {
            // The button goes with its row, so not while GTK is still at it.
            glib::idle_add_local_once(move || w.close_tab(&tab));
        }));
        self.stack.add_child(&tab.page);
        let tabs = self.tabs.get();
        let pins = tabs.iter().filter(|t| t.pinned).count();
        let at = if tab.pinned { pins } else { at.unwrap_or(tabs.len()).clamp(pins, tabs.len()) };
        self.tabs.update(|tabs| tabs.insert(at, tab.clone()));
        self.refresh();
        tab
    }

    pub fn select(self: &Rc<Self>, tab: &Rc<Tab>) {
        if let Some(left) = self.active.get().filter(|a| !Rc::ptr_eq(a, tab)) {
            left.last_active.set(now()); // from here on it's idle
        }
        self.active.set(Some(tab.clone()));
        tab.last_active.set(now());
        tab.ahead.set(None);
        self.wake(tab);
        self.stack.set_visible_child(&tab.page);
        self.column.select(Some(tab));
        self.show();
        self.link.set_visible(false);
        if !self.field.root.is_visible() {
            if let Some(view) = tab.view() {
                view.grab_focus();
            }
        }
        self.app.save_soon();
    }

    pub fn close_tab(self: &Rc<Self>, tab: &Rc<Tab>) {
        let Some(at) = self.tabs.get().iter().position(|t| Rc::ptr_eq(t, tab)) else { return };
        if tab.pinned {
            // A pin isn't closed: it's put down, and goes home next time.
            self.drop_view(tab);
            tab.url.set(tab.home.clone().unwrap_or_else(|| tab.url.get()));
            tab.show();
        } else {
            let record = tab.record(self.on_screen(tab));
            self.closed.update(|closed| {
                closed.push((record, at));
                if closed.len() > 30 {
                    closed.remove(0);
                }
            });
            self.tabs.update(|tabs| tabs.remove(at));
            self.drop_view(tab);
            self.stack.remove(&tab.page);
        }
        if self.on_screen(tab) {
            self.active.take();
            let next = {
                let tabs = self.tabs.get();
                let loose = |t: &&Rc<Tab>| !t.pinned;
                tabs.get(at).filter(loose).or_else(|| tabs.iter().rfind(loose)).cloned()
            };
            match next {
                Some(next) => self.select(&next),
                None => self.stack.set_visible_child_name("empty"),
            }
        }
        self.refresh();
        self.app.save_soon();
    }

    fn reopen(self: &Rc<Self>) {
        let last = self.closed.update(|closed| closed.pop());
        if let Some((record, at)) = last {
            let tab = self.add(&record, Some(at));
            self.select(&tab);
        }
    }

    fn cycle(self: &Rc<Self>, step: i32) {
        let tabs = self.tabs.get();
        let at = tabs.iter().position(|t| self.active().is_some_and(|a| Rc::ptr_eq(&a, t)));
        if let Some(at) = at {
            self.select(&tabs[(at as i32 + step).rem_euclid(tabs.len() as i32) as usize]);
        }
    }

    // -- what shows --------------------------------------------------------------------

    fn refresh(&self) {
        self.column.set_tabs(&self.tabs.get(), self.active.get().as_ref());
        self.show();
    }

    pub fn changed(&self, tab: &Rc<Tab>) {
        tab.show();
        if self.on_screen(tab) {
            self.show();
        }
    }

    pub fn show_progress(&self) {
        let view = self.active().and_then(|t| t.view());
        self.progress.set_visible(view.as_ref().is_some_and(|v| v.is_loading()));
        self.progress.set_fraction(view.map_or(0.0, |v| v.estimated_load_progress()));
    }

    pub fn show(&self) {
        let tab = self.active();
        self.bar.show(tab.as_ref());
        self.show_progress();
        self.column.set_site(tab.as_ref());
        let title = tab.map_or("Seek".into(), |t| format!("{} — Seek", t.shown_title()));
        self.win.set_title(Some(&title));
    }

    fn fold(&self, on: bool) {
        self.folded.set(on);
        self.column.root.set_visible(!on);
        self.bar.tabs.set_visible(on);
    }

    fn zoom(&self, by: f64) {
        self.with_view(|v| v.set_zoom_level(if by == 0.0 { 1.0 } else { seek_core::storage::Zoom::clamp(v.zoom_level() + by) }));
    }

    fn key(self: &Rc<Self>, key: gdk::Key, held: gdk::ModifierType) -> bool {
        use gdk::{Key as K, ModifierType as M};
        let held = held & gtk::accelerator_get_default_mod_mask();
        let (ctrl, alt) = (held == M::CONTROL_MASK, held == M::ALT_MASK);
        let low = key.to_lower();
        if let Some(n) = low.to_unicode().and_then(|c| c.to_digit(10)).filter(|n| *n > 0 && (ctrl || alt)) {
            let tab = {
                let tabs = self.tabs.get();
                if n == 9 { tabs.last().cloned() } else { tabs.get((n as usize).min(tabs.len()).wrapping_sub(1)).cloned() }
            };
            if let Some(tab) = tab {
                self.select(&tab);
            }
            return true;
        }
        match low {
            K::F5 if held.is_empty() => self.with_view(|v| v.reload()),
            K::F6 if held.is_empty() => self.field.open(Mode::Here),
            K::F11 if held.is_empty() => if self.win.is_fullscreen() { self.win.unfullscreen() } else { self.win.fullscreen() },
            K::Escape if held.is_empty() => {
                self.with_view(|v| if v.is_loading() { v.stop_loading() });
                return false;
            }
            K::Left if alt => self.with_view(|v| v.go_back()),
            K::Right if alt => self.with_view(|v| v.go_forward()),
            K::t if held == M::CONTROL_MASK | M::SHIFT_MASK => self.reopen(),
            K::ISO_Left_Tab if held.contains(M::CONTROL_MASK) => self.cycle(-1),
            _ if !ctrl => return false,
            K::t => self.field.open(Mode::New),
            K::l => self.field.open(Mode::Here),
            K::k => self.field.open(Mode::Tabs),
            K::w => if let Some(tab) = self.active() { self.close_tab(&tab) },
            K::n => self.app.fresh_window(),
            K::r => self.with_view(|v| v.reload()),
            K::s => self.fold(!self.folded.get()),
            K::q => self.app.quit(),
            K::Tab | K::Page_Down => self.cycle(1),
            K::Page_Up => self.cycle(-1),
            K::plus | K::equal | K::KP_Add => self.zoom(0.1),
            K::minus | K::KP_Subtract => self.zoom(-0.1),
            K::_0 => self.zoom(0.0),
            _ => return false,
        }
        true
    }

    // -- the session ----------------------------------------------------------------------

    pub fn record(&self) -> Value {
        let tabs = self.tabs.get();
        let active = tabs.iter().position(|t| self.active().is_some_and(|a| Rc::ptr_eq(&a, t))).unwrap_or(0);
        let (width, height) = self.win.default_size();
        json!({"tabs": tabs.iter().map(|t| t.record(self.on_screen(t))).collect::<Vec<_>>(), "active": active, "sidebar": !self.folded.get(),
               "size": [width, height], "folded": self.folded.get(), "splits": [], "space": "home", "parked": [], "groups": []})
    }

    /// As it was, from session::parse_window. Only the tab in front loads.
    pub fn restore(self: &Rc<Self>, record: &Value) {
        let size = |i: usize| record["size"][i].as_i64().unwrap_or(session::DEFAULT_SIZE[i]) as i32;
        self.win.set_default_size(size(0), size(1));
        let tabs: Vec<_> = record["tabs"].as_array().into_iter().flatten().map(|t| self.add(t, None)).collect();
        if let Some(tab) = tabs.get(record["active"].as_u64().unwrap_or(0) as usize) {
            self.select(tab);
        }
        self.fold(record["folded"] == json!(true));
    }
}
