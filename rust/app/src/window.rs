//! A browser window: the tab column, and the page on a rounded card.

use adw::prelude::*;
use gtk::{gdk, glib, glib::clone, pango, Align};
use seek_core::session;
use serde_json::{json, Value};
use std::cell::Cell;
use std::rc::Rc;
use webkit::prelude::*;

use crate::actions::later;
use crate::app::App;
use crate::bar::Bar;
use crate::column::Column;
use crate::ease::Lens;
use crate::field::{Field, Mode};
use crate::findbar::FindBar;
use crate::held::Held;
use crate::menu::Menu;
use crate::sitecard::SiteCard;
use crate::tab::{now, Tab};
use crate::timer::Timer;

const GAP: i32 = 8; // around the card

pub struct Window {
    pub app: Rc<App>,
    pub win: adw::ApplicationWindow,
    pub tabs: Held<Vec<Rc<Tab>>>,
    active: Held<Option<Rc<Tab>>>,
    closed: Held<Vec<(Value, usize)>>, // for Ctrl+Shift+T
    pub folded: Cell<bool>,
    pub column: Column,
    pub bar: Bar,
    pub card: gtk::Overlay,
    stack: gtk::Stack,
    progress: gtk::ProgressBar,
    pub link: gtk::Label,
    pub field: Rc<Field>,
    pub find: Rc<FindBar>,
    pub toast: gtk::Box,
    pub toast_timer: Timer,
    pub site_card: Rc<SiteCard>,
    all: gtk::Box,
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
        let toast = gtk::Box::builder().spacing(8).halign(Align::Center).valign(Align::End).margin_bottom(28).visible(false);
        let toast = toast.css_classes(["toast"]).build();
        card.add_overlay(&toast);
        let find = FindBar::new();
        card.add_overlay(&find.root);
        let field = Field::new();
        card.add_overlay(&field.root);
        let all = gtk::Box::default();
        all.append(&column.root);
        all.append(&card);
        win.set_content(Some(&Lens::new(&all)));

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
            find,
            toast,
            toast_timer: Timer::default(),
            site_card: SiteCard::new(),
            all,
        });
        w.field.belongs_to(&w);
        w.find.belongs_to(&w);
        w.site_card.belongs_to(&w);
        w.listen();
        w.show_bar();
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
        w.bar.back.connect_clicked(clone!(#[weak] w, move |_| w.step_active(true)));
        w.bar.forward.connect_clicked(clone!(#[weak] w, move |_| w.step_active(false)));
        w.bar.reload.connect_clicked(clone!(#[weak] w, move |_| w.with_view(|v| if v.is_loading() { v.stop_loading() } else { v.reload() })));
        w.bar.address.connect_clicked(clone!(#[weak] w, move |_| w.field.open(Mode::Here)));
        let press = gtk::GestureClick::new();
        press.connect_released(clone!(#[weak] w, move |_, _, _, _| w.field.open(Mode::New)));
        w.column.new_tab.add_controller(press);
        let menu = Menu::new();
        menu.popover.add_css_class("menu");
        w.column.menu.set_popover(Some(&menu.popover));
        w.column.menu.set_create_popup_func(clone!(#[weak] w, move |_| w.fill_menu(&menu)));
        for site in [&w.column.site, &w.bar.site] {
            site.connect_clicked(clone!(#[weak] w, move |b| if let Some(tab) = w.active() { w.open_site_card(&tab, Some(b.clone().upcast())) }));
        }
        // A click anywhere else puts the site card away.
        let away = gtk::GestureClick::builder().button(0).propagation_phase(gtk::PropagationPhase::Capture).build();
        away.connect_pressed(clone!(#[weak] w, move |g, _, x, y| {
            let own = g.current_event().and_then(|e| e.surface()) == w.win.surface();
            if own && w.site_card.is_open() && !w.site_card.hangs_from(w.win.pick(x, y, gtk::PickFlags::DEFAULT).as_ref()) {
                w.site_card.close();
            }
        }));
        w.win.add_controller(away);

        let keys = gtk::EventControllerKey::builder().propagation_phase(gtk::PropagationPhase::Capture).build();
        keys.connect_key_pressed(clone!(#[weak] w, #[upgrade_or] glib::Propagation::Proceed, move |_, key, _, held| {
            if w.key(key, held) { glib::Propagation::Stop } else { glib::Propagation::Proceed }
        }));
        w.win.add_controller(keys);
        w.win.connect_default_width_notify(clone!(#[weak] w, move |_| w.field.place(&w)));
        w.win.connect_close_request(clone!(#[weak] w, #[upgrade_or] glib::Propagation::Proceed, move |_| {
            w.site_card.end();
            w.app.closing(&w);
            glib::Propagation::Proceed
        }));
    }

    /// What the window shows, under the lens.
    pub fn all(&self) -> &gtk::Widget {
        self.all.upcast_ref()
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

    fn step_active(self: &Rc<Self>, back: bool) {
        if let Some(tab) = self.active() {
            self.step(&tab, back);
        }
    }

    pub fn open_tab(self: &Rc<Self>, url: &str, select: bool) -> Rc<Tab> {
        self.open_at(url, None, select)
    }

    pub fn open_at(self: &Rc<Self>, url: &str, at: Option<usize>, select: bool) -> Rc<Tab> {
        let tab = self.add(&json!({"url": url, "title": "", "pinned": false}), at);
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
        self.wire(&tab);
        tab.close.connect_clicked(clone!(#[weak] w, #[weak] tab, move |_| {
            // The button goes with its row, so not while GTK is still at it.
            glib::idle_add_local_once(move || w.close_tab(&tab));
        }));
        self.stack.add_child(&tab.page);
        let tabs = self.tabs.get();
        let pins = tabs.iter().filter(|t| t.pinned.get()).count();
        let at = if tab.pinned.get() { pins } else { at.unwrap_or(tabs.len()).clamp(pins, tabs.len()) };
        self.tabs.update(|tabs| tabs.insert(at, tab.clone()));
        self.refresh();
        tab
    }

    /// What a press on its row does.
    pub fn wire(self: &Rc<Self>, tab: &Rc<Tab>) {
        let (w, row) = (self, tab.row.get());
        if let Some(pin) = row.downcast_ref::<gtk::Button>() {
            pin.connect_clicked(clone!(#[weak] w, #[weak] tab, move |_| w.select(&tab)));
        }
        let click = gtk::GestureClick::builder().button(0).build();
        click.connect_pressed(clone!(#[weak] w, #[weak] tab, move |g, _, _, _| match g.current_button() {
            1 => w.select(&tab),
            2 => later(move || w.close_tab(&tab)),
            3 => later(move || w.open_site_card(&tab, None)),
            _ => {}
        }));
        row.add_controller(click);
    }

    pub fn select(self: &Rc<Self>, tab: &Rc<Tab>) {
        if let Some(left) = self.active.get().filter(|a| !Rc::ptr_eq(a, tab)) {
            left.last_active.set(now()); // from here on it's idle
        }
        self.site_card.close();
        self.active.set(Some(tab.clone()));
        tab.last_active.set(now());
        tab.ahead.set(None);
        self.wake(tab);
        self.stack.set_visible_child(&tab.page);
        self.column.select(Some(tab));
        self.show();
        self.link.set_visible(false);
        self.find.again();
        if !self.field.root.is_visible() {
            if let Some(view) = tab.view() {
                view.grab_focus();
            }
        }
        self.app.save_soon();
    }

    pub fn close_tab(self: &Rc<Self>, tab: &Rc<Tab>) {
        self.close(tab, true);
    }

    /// Not to be opened again with Ctrl+Shift+T.
    pub fn close_without_trace(self: &Rc<Self>, tab: &Rc<Tab>) {
        self.close(tab, false);
    }

    fn close(self: &Rc<Self>, tab: &Rc<Tab>, traced: bool) {
        let Some(at) = self.tabs.get().iter().position(|t| Rc::ptr_eq(t, tab)) else { return };
        if tab.pinned.get() {
            // A pin isn't closed: it's put down, and goes home next time.
            self.drop_view(tab);
            self.drop_native(tab);
            tab.url.set(tab.home.get().unwrap_or_else(|| tab.url.get()));
            tab.show();
        } else {
            if traced {
                let record = tab.record(self.on_screen(tab));
                self.closed.update(|closed| {
                    closed.push((record, at));
                    if closed.len() > 30 {
                        closed.remove(0);
                    }
                });
            }
            self.tabs.update(|tabs| tabs.remove(at));
            self.drop_view(tab);
            self.drop_native(tab);
            self.stack.remove(&tab.page);
        }
        if self.on_screen(tab) {
            self.active.take();
            let next = {
                let tabs = self.tabs.get();
                let loose = |t: &&Rc<Tab>| !t.pinned.get();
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

    pub fn can_reopen(&self) -> bool {
        !self.closed.get().is_empty()
    }

    pub fn reopen(self: &Rc<Self>) {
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

    pub fn refresh(&self) {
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

    pub fn fold(&self, on: bool) {
        self.site_card.close();
        self.folded.set(on);
        self.column.root.set_visible(!on);
        self.bar.tabs.set_visible(on);
    }

    pub fn show_bar(&self) {
        self.bar.root.set_visible(self.app.is_on("show_address"));
    }

    fn zoom_active(&self, by: f64) {
        if let Some(tab) = self.active() {
            self.zoom(by, &tab);
        }
    }

    fn with_tab(&self, act: impl FnOnce(&Rc<Tab>)) {
        if let Some(tab) = self.active() {
            act(&tab);
        }
    }

    fn key(self: &Rc<Self>, key: gdk::Key, held: gdk::ModifierType) -> bool {
        use gdk::{Key as K, ModifierType as M};
        if self.win.visible_dialog().is_some() {
            return false; // the dialog has the keys; nothing acts behind it
        }
        let held = held & gtk::accelerator_get_default_mod_mask();
        if key == K::Escape && held.is_empty() && self.site_card.is_open() {
            self.site_card.close(); // first, wherever the caret is
            return true;
        }
        let (ctrl, alt) = (held == M::CONTROL_MASK, held == M::ALT_MASK);
        let both = held == M::CONTROL_MASK | M::SHIFT_MASK;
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
            K::F11 if held.is_empty() => self.toggle_fullscreen(),
            K::F12 if held.is_empty() => self.inspect(),
            K::Escape if held.is_empty() => {
                self.with_view(|v| if v.is_loading() { v.stop_loading() });
                return false;
            }
            K::Left if alt => self.step_active(true),
            K::Right if alt => self.step_active(false),
            K::question if held.contains(M::CONTROL_MASK) => crate::shortcuts::show(&self.win),
            K::c if held == M::CONTROL_MASK | M::ALT_MASK => self.copy_clean(),
            K::t if both => self.reopen(),
            K::r if both => self.with_tab(|t| self.toggle_reader(t)),
            K::h if both => self.with_tab(|t| self.start_hiding(t)),
            K::c if both => self.with_tab(|t| self.copy_url(t)),
            K::g if both => self.find.step(-1),
            K::i if both => self.inspect(),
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
            K::plus | K::equal | K::KP_Add => self.zoom_active(0.1),
            K::minus | K::KP_Subtract => self.zoom_active(-0.1),
            K::_0 => self.zoom_active(0.0),
            K::f => self.open_find(),
            K::g => self.find.step(1),
            K::i => self.with_tab(|t| self.open_site_card(t, None)),
            K::h => self.open_page("history"),
            K::j => self.open_page("downloads"),
            K::comma => self.open_page("settings"),
            K::p => self.with_tab(|t| self.print_page(t)),
            K::d => self.with_tab(|t| self.toggle_pin(t)),
            K::bracketleft => self.step_active(true),
            K::bracketright => self.step_active(false),
            K::slash => crate::shortcuts::show(&self.win),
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
