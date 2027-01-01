//! A browser window: the tab column, and the page on a rounded card.
//!
//! No title bar. The window's own buttons sit in the column's top corner; the
//! column folds away (Ctrl+S) and slides back out over the page from the edge
//! (folding.rs). What becomes of its tabs is in tabs.rs and rows.rs.

use adw::prelude::*;
use gtk::{gdk, glib, glib::clone, pango, Align};
use seek_core::history::bare;
use seek_core::names;
use std::cell::{Cell, OnceCell, RefCell};
use std::rc::Rc;
use std::time::Instant;

use crate::app::App;
use crate::bar::Bar;
use crate::column::Column;
use crate::covers::Cover;
use crate::dock::Lift;
use crate::ease::Lens;
use crate::field::{Field, Mode};
use crate::findbar::FindBar;
use crate::folding::Folding;
use crate::held::Held;
use crate::menu::Menu;
use crate::profile::Profile;
use crate::rows::Parked;
use crate::sitecard::SiteCard;
use crate::tab::Tab;
use crate::tabs::Closed;
use crate::timer::Timer;
use crate::{dots, keys};

pub const GAP: i32 = 8; // around the card
const LINK_MS: u64 = 120; // a link's address goes this long after the pointer has left it

pub struct Window {
    pub app: Rc<App>,
    pub win: adw::ApplicationWindow,
    /// One link from another app (little.rs).
    pub little: bool,
    /// Of the space on screen.
    pub profile: Held<Rc<Profile>>,
    /// The one on screen; "" in a private or little window.
    pub space: Held<String>,
    /// The other spaces' rows, by id.
    pub parked: Parked,
    pub tabs: Held<Vec<Rc<Tab>>>,
    front: Held<Option<Rc<Tab>>>,
    pub closed: RefCell<Vec<Closed>>, // for Ctrl+Shift+T
    /// It is on its way out: nothing new for its tabs.
    pub closing: Cell<bool>,
    pub folded: Cell<bool>,
    pub folding: Folding,
    /// When the pointer was last pressed or a key was, here.
    pub touched: Cell<Option<Instant>>,
    pub column: Rc<Column>,
    pub bar: Bar,
    pub root: gtk::Overlay,
    pub grid: gtk::Grid,
    pub card: gtk::Overlay,
    pub stack: gtk::Stack,
    empty: gtk::Box,
    empty_go: gtk::Button,
    /// The row above the page, what is under it, and the page with what is beside it.
    pub over_page: gtk::Box,
    pub beside: gtk::Box,
    pub cover: Rc<Cover>,
    progress: gtk::ProgressBar,
    pub link: gtk::Label,
    link_timer: Timer,
    pub picture_timer: Timer,
    pub drop_hint: gtk::Box,
    pub drag_left: Cell<Option<Instant>>,
    pub field: Rc<Field>,
    pub find: Rc<FindBar>,
    pub toast: gtk::Box,
    pub toast_timer: Timer,
    pub site_card: Rc<SiteCard>,
    pub extras: crate::extras::Extras,
    dark: OnceCell<glib::SignalHandlerId>,
}

impl Window {
    pub fn new(app: &Rc<App>, profile: &Rc<Profile>, space: &str, little: bool) -> Rc<Self> {
        let win = adw::ApplicationWindow::builder().application(&app.gtk).title("Seek").default_width(1280).default_height(820);
        let win = win.css_classes(["seek-window"]).build();
        if profile.private {
            win.add_css_class("private");
        }
        let column = Column::new(app.number("sidebar_width") as i32, &app.text("sidebar_side"));
        let bar = Bar::new();
        let stack = gtk::Stack::builder().vhomogeneous(false).vexpand(true).build();
        let empty = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(12).valign(Align::Center).build();
        if profile.private {
            empty.append(&gtk::Label::builder().label("Private window").css_classes(["empty-title"]).build());
            let text = "History, cookies and sign-ins from here are gone once you close it.\n\
                        Downloads and bookmarks stay, and sites can still see you.";
            empty.append(&gtk::Label::builder().label(text).css_classes(["empty-words"]).justify(gtk::Justification::Center).wrap(true).build());
        }
        let empty_go = gtk::Button::builder().label("Search or enter address").halign(Align::Center).tooltip_text("New Tab (Ctrl+T)");
        let empty_go = empty_go.css_classes(["empty-go"]).build();
        empty.append(&empty_go);
        stack.add_named(&empty, Some("empty"));
        // Over a tab that is waking: its page as it was.
        let cover = Cover::new();
        let pages = gtk::Overlay::builder().child(&stack).hexpand(true).build();
        pages.add_overlay(&cover.root);
        let beside = gtk::Box::default(); // the page, and the panel for questions
        beside.append(&pages);
        let over_page = gtk::Box::builder().orientation(gtk::Orientation::Vertical).build();
        over_page.append(&bar.root);
        over_page.append(&beside);
        let card = gtk::Overlay::builder().child(&over_page).css_classes(["card"]).overflow(gtk::Overflow::Hidden).hexpand(true).vexpand(true);
        let card = card.build();
        let progress = gtk::ProgressBar::builder().valign(Align::Start).can_target(false).visible(false).css_classes(["loading-line"]).build();
        card.add_overlay(&progress);
        // A Peek covers the page; what Seek itself shows (the hovered link, a toast,
        // the find bar, the field) stacks above it.
        let extras = crate::extras::Extras::new(&card);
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
        let drop_hint = gtk::Box::builder().visible(false).can_target(false).css_classes(["drop-hint"]).build();
        card.add_overlay(&drop_hint);
        // An overlay over everything, where a folded column slides out.
        let grid = gtk::Grid::new();
        let root = gtk::Overlay::builder().child(&grid).build();
        win.set_content(Some(&Lens::new(&root)));

        let w = Rc::new(Self {
            app: app.clone(),
            win,
            little,
            profile: Held::new(profile.clone()),
            space: Held::new(space.into()),
            parked: Held::default(),
            tabs: Held::default(),
            front: Held::default(),
            closed: RefCell::default(),
            closing: Cell::new(false),
            folded: Cell::new(false),
            folding: Folding::new(Lift::new(&column.root)),
            touched: Cell::new(None),
            column,
            bar,
            root,
            grid,
            card,
            stack,
            empty,
            empty_go,
            over_page,
            beside,
            cover,
            progress,
            link,
            link_timer: Timer::default(),
            picture_timer: Timer::default(),
            drop_hint,
            drag_left: Cell::new(None),
            field,
            find,
            toast,
            toast_timer: Timer::default(),
            site_card: SiteCard::new(),
            extras,
            dark: OnceCell::new(),
        });
        w.column.belongs_to(&w);
        w.field.belongs_to(&w);
        w.find.belongs_to(&w);
        w.site_card.belongs_to(&w);
        w.extras.belong_to(&w);
        w.set_card_gap(GAP);
        w.place_column();
        w.listen();
        w.watch_drops();
        w.watch_edges();
        dots::watch(&w.column.controls, &w.root);
        w.show_bar();
        w.show_marks(app.is_on("bookmarks_bar"));
        if !space.is_empty() {
            w.spaces_changed();
        }
        w.show();
        w
    }

    fn listen(self: &Rc<Self>) {
        let w = self;
        let style = adw::StyleManager::default();
        let follow = clone!(#[weak] w, move |s: &adw::StyleManager| {
            if s.is_dark() { w.win.add_css_class("dark") } else { w.win.remove_css_class("dark") }
        });
        follow(&style);
        let _ = w.dark.set(style.connect_dark_notify(follow));
        w.empty_go.connect_clicked(clone!(#[weak] w, move |_| w.field.open(Mode::New)));
        w.bar.tabs.connect_clicked(clone!(#[weak] w, move |_| w.fold(false)));
        w.bar.back.connect_clicked(clone!(#[weak] w, move |_| w.step_active(true)));
        w.bar.forward.connect_clicked(clone!(#[weak] w, move |_| w.step_active(false)));
        w.bar.reload.connect_clicked(clone!(#[weak] w, move |_| if let Some((tab, v)) = w.active().and_then(|t| Some((t.clone(), t.view()?))) {
            use webkit::prelude::WebViewExt;
            if v.is_loading() { w.stop(&tab) } else { v.reload() }
        }));
        w.bar.address.connect_clicked(clone!(#[weak] w, move |_| w.field.open(Mode::Here)));
        w.bar.tongue.connect_clicked(clone!(#[weak] w, move |_| if let Some(t) = w.active() { w.app.toggle_translation(&t) }));
        let second = gtk::GestureClick::builder().button(3).build();
        second.connect_pressed(clone!(#[weak] w, move |_, _, _, _| if let Some(t) = w.active() {
            let menu = crate::menu::Menu::new();
            w.translation_items(&t, &menu);
            menu.popover.set_parent(&w.bar.tongue);
            menu.popover.connect_closed(|p| crate::actions::later(clone!(#[weak] p, move || p.unparent())));
            menu.popover.popup();
        }));
        w.bar.tongue.add_controller(second);
        w.bar.film.connect_clicked(clone!(#[weak] w, move |_| w.app.toggle_float(w.active().as_ref())));
        for (button, fill) in [(&w.column.menu, Self::fill_menu as fn(&Rc<Self>, &Menu)), (&w.bar.more, Self::fill_page_menu)] {
            let menu = Menu::new();
            menu.popover.add_css_class("menu");
            button.set_popover(Some(&menu.popover));
            button.set_create_popup_func(clone!(#[weak] w, move |_| fill(&w, &menu)));
        }
        for site in [&w.column.site, &w.bar.site] {
            site.connect_clicked(clone!(#[weak] w, move |b| if let Some(tab) = w.active() { w.open_site_card(&tab, Some(b.clone().upcast())) }));
        }
        // A click anywhere else puts the site card away. Only watched: the press goes on
        // to whatever it was for.
        let away = gtk::GestureClick::builder().button(0).propagation_phase(gtk::PropagationPhase::Capture).build();
        away.connect_pressed(clone!(#[weak] w, move |g, _, x, y| {
            w.touched.set(Some(Instant::now()));
            if w.own_event(g) && w.site_card.is_open() && !w.site_card.hangs_from(w.win.pick(x, y, gtk::PickFlags::DEFAULT).as_ref()) {
                w.site_card.close();
            }
        }));
        w.win.add_controller(away);
        let pointer = gtk::EventControllerMotion::builder().propagation_phase(gtk::PropagationPhase::Capture).build();
        pointer.connect_motion(clone!(#[weak] w, move |_, x, y| w.mind_the_link(x, y)));
        w.card.add_controller(pointer);

        let typed = gtk::EventControllerKey::builder().propagation_phase(gtk::PropagationPhase::Capture).build();
        typed.connect_key_pressed(clone!(#[weak] w, #[upgrade_or] glib::Propagation::Proceed, move |_, key, _, held| {
            w.touched.set(Some(Instant::now()));
            if keys::pressed(&w, key, held) { glib::Propagation::Stop } else { glib::Propagation::Proceed }
        }));
        typed.connect_key_released(clone!(#[weak] w, move |_, key, _, _| {
            if matches!(key, gdk::Key::Control_L | gdk::Key::Control_R) {
                w.extras.switcher.take();
            }
        }));
        w.win.add_controller(typed);
        w.win.connect_default_width_notify(clone!(#[weak] w, move |_| w.field.place(&w)));
        w.win.connect_maximized_notify(clone!(#[weak] w, move |_| w.field.place(&w)));
        w.win.connect_is_active_notify(clone!(#[weak] w, move |win| if !win.is_active() {
            w.left();
            w.lower();
        }));
        w.win.connect_close_request(clone!(#[weak] w, #[upgrade_or] glib::Propagation::Proceed, move |_| {
            w.close_up();
            glib::Propagation::Proceed
        }));
    }

    fn close_up(self: &Rc<Self>) {
        if self.closing.replace(true) {
            return;
        }
        self.left();
        self.site_card.end();
        self.extras.gone(self);
        gtk::prelude::GtkWindowExt::set_focus(&self.win, None::<&gtk::Widget>);
        self.cover.lift(0);
        self.folding.stop();
        for timer in [&self.link_timer, &self.picture_timer, &self.toast_timer] {
            timer.stop();
        }
        if let Some(told) = self.dark.get() {
            // A window closed twice would ask for a handler that is gone.
            let told = unsafe { glib::translate::FromGlib::from_glib(told.as_raw()) };
            adw::StyleManager::default().disconnect(told);
        }
        // The session is saved first, while every tab still has its view and history;
        // then the tabs give back their turns to load for good.
        self.app.closing(self);
        let all = self.all_tabs();
        all.iter().for_each(|t| self.separate(t, false));
        all.iter().for_each(|t| self.app.leave_queue(t));
        all.iter().for_each(|t| self.let_go(t));
    }

    /// The window isn't the one in use any more.
    pub fn left(&self) {
        self.site_card.close();
        self.extras.left();
    }

    /// Whether the event happened on this window itself, not in a popover over it.
    pub fn own_event(&self, controller: &impl IsA<gtk::EventController>) -> bool {
        controller.as_ref().current_event().is_none_or(|e| e.surface() == self.win.surface())
    }

    /// What the window shows, under the lens.
    pub fn all(&self) -> &gtk::Widget {
        self.root.upcast_ref()
    }

    // -- which tab is in front --------------------------------------------------------

    pub fn active(&self) -> Option<Rc<Tab>> {
        self.front.get()
    }

    pub fn set_active(&self, tab: Option<Rc<Tab>>) {
        self.front.set(tab);
    }

    /// Whether it is one of the row on screen.
    pub fn has(&self, tab: &Rc<Tab>) -> bool {
        self.tabs.get().iter().any(|t| Rc::ptr_eq(t, tab))
    }

    pub fn on_screen(&self, tab: &Rc<Tab>) -> bool {
        let front = self.active().is_some_and(|a| a.both().iter().any(|t| Rc::ptr_eq(t, tab)));
        front || self.extras.peek.tab().is_some_and(|t| Rc::ptr_eq(&t, tab))
    }

    /// The tab the page's shortcuts act on: the Peek's while one is open.
    pub fn page_tab(&self) -> Option<Rc<Tab>> {
        self.extras.peek.tab().or_else(|| self.active())
    }

    // -- what shows --------------------------------------------------------------------

    pub fn update_row(self: &Rc<Self>, tab: &Rc<Tab>) {
        if self.has(tab) {
            self.column.update(tab);
        } else if self.space_of(tab).is_none() {
            return; // a peek's tab is not in the column
        }
        self.show_players();
    }

    pub fn changed(self: &Rc<Self>, tab: &Rc<Tab>) {
        if self.closing.get() {
            return;
        }
        if !self.has(tab) {
            if self.extras.peek.tab().is_some_and(|t| Rc::ptr_eq(&t, tab)) {
                self.extras.peek.update();
            } else if self.space_of(tab).is_some() {
                self.app.save_soon();
            }
            return;
        }
        self.update_row(tab);
        if self.active().is_some_and(|a| Rc::ptr_eq(&a, tab)) {
            self.show();
            self.app.save_soon();
        }
    }

    pub fn update_progress(self: &Rc<Self>, tab: &Rc<Tab>) {
        if self.extras.peek.tab().is_some_and(|t| Rc::ptr_eq(&t, tab)) {
            self.extras.peek.update();
        } else if self.active().is_some_and(|a| Rc::ptr_eq(&a, tab)) {
            self.bar.show(Some(tab));
            self.show_progress();
        }
    }

    /// A little more of it is there.
    pub fn step_progress(&self, tab: &Rc<Tab>) {
        if self.extras.peek.tab().is_some_and(|t| Rc::ptr_eq(&t, tab)) {
            self.extras.peek.update();
        } else if self.active().is_some_and(|a| Rc::ptr_eq(&a, tab)) {
            self.show_progress();
        }
    }

    pub fn show_progress(&self) {
        use webkit::prelude::WebViewExt;
        let view = self.active().and_then(|t| t.view());
        let done = view.filter(|v| v.is_loading()).map_or(1.0, |v| v.estimated_load_progress());
        self.progress.set_visible(done < 1.0);
        self.progress.set_fraction(done.max(0.08));
    }

    /// What the bar, the foot and the title say of the tab in front.
    pub fn show(self: &Rc<Self>) {
        let tab = self.active();
        self.bar.show(tab.as_ref());
        if self.field.root.is_visible() {
            self.field.place(self); // the bar has other buttons for another page
        }
        self.show_progress();
        self.column.set_site(tab.as_ref());
        self.win.set_title(Some(&tab.map_or("Seek".into(), |t| t.shown_title())));
    }

    pub fn show_nothing(self: &Rc<Self>) {
        self.stack.set_visible_child(&self.empty);
        self.show();
    }

    /// The row above the page, unless it's switched off (Settings, Appearance). With
    /// the tabs at the bottom it is there for the window's own buttons.
    pub fn fit_bar(&self) {
        self.bar.fit(self.column.slim.get() && !self.column.bar_says.get());
        self.bar.show(self.active().as_ref());
    }

    pub fn show_bar(self: &Rc<Self>) {
        let on = self.app.is_on("show_address") || self.column.side.get() == "bottom";
        self.bar.root.set_visible(on);
        self.empty_go.set_visible(!on); // the row has the same
        self.column.bar_says.set(on);
        self.fit_bar();
        if on { self.bar.take_back() } else { self.column.take_from(&self.bar) }
        self.show();
    }

    pub fn set_card_gap(&self, gap: i32) {
        self.card.set_margin_top(gap);
        self.card.set_margin_bottom(gap);
        self.card.set_margin_start(gap);
        self.card.set_margin_end(gap);
    }

    /// The address of the link the pointer is on, or None as it leaves.
    pub fn show_link(self: &Rc<Self>, uri: Option<&str>) {
        self.link_timer.stop();
        if let Some(uri) = uri.filter(|_| self.app.is_on("status_line")) {
            let short: String = uri.chars().take(400).collect();
            self.link.set_label(bare(&names::address(&short)));
            self.link.set_visible(true);
        } else if self.link.is_visible() {
            let w = self;
            self.link_timer.start(LINK_MS, clone!(#[weak] w, move || w.hide_link()));
        }
    }

    pub fn hide_link(&self) {
        self.link_timer.stop();
        self.link.set_visible(false);
        self.link.set_halign(Align::Start);
    }

    /// The link's address steps aside when the pointer comes to it.
    fn mind_the_link(&self, x: f64, y: f64) {
        if !self.link.is_visible() || self.link.halign() != Align::Start {
            return;
        }
        if let Some(b) = self.link.compute_bounds(&self.card) {
            if x < f64::from(b.x() + b.width()) + 24.0 && y > f64::from(b.y()) - 24.0 {
                self.link.set_halign(Align::End);
                self.card.queue_allocate(); // which places it; the label alone wouldn't move
            }
        }
    }

    /// The tab's page has something to show, or never will.
    pub fn page_came(&self, tab: &Rc<Tab>, after: u64) {
        crate::covers::forget(tab);
        if self.cover.is_of(tab) {
            self.cover.lift(after);
        }
    }
}
