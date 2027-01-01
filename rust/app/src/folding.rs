//! The column on its side of the page, and how it folds away and slides back out;
//! and a page that takes the whole screen.

use adw::prelude::*;
use gtk::{gdk, glib, glib::clone};
use std::cell::Cell;
use std::rc::Rc;
use std::time::Instant;

use crate::dock::{self, Lift};
use crate::motion::{self, Moving};
use crate::tab::Tab;
use crate::timer::Timer;
use crate::window::{Window, GAP};

const HOT_EDGE: f64 = 4.0; // the strip that brings a folded column out at once
const NEAR_EDGE: f64 = 14.0; // a little further in from a side, and it comes once the pointer stays;
const DOCK_MS: u64 = 120; // against the screen's edge, before the tabs step clear of a dock there
const NEAR_MS: u64 = 40; // at the top or bottom, anywhere the tabs will be: short of a dock on that edge
const TOWARDS: f64 = 110.0; // heading for the tabs' edge this near it, and this fast (px/ms), brings them out before it's reached
const FAST: f64 = 0.5;
const PAST_MS: u64 = 1200; // they wait this long for a pointer that overshot, onto the desktop's own bar
const GRACE_MS: u64 = 300; // before a folded column goes back, once the pointer has left

pub struct Folding {
    lift: Lift,
    /// A folded column, slid out over the page.
    pub out: Cell<bool>,
    /// Where it is past its edge: 0 is all there.
    offset: Rc<Cell<f64>>,
    sliding: Moving,
    grace: Timer,
    near: Timer,
    dock: Timer,
    /// The pointer has been away from the tabs' edge since they were collapsed.
    from_afar: Cell<bool>,
    /// The pointer's last (distance from the tabs' edge, time, speed towards it).
    was: Cell<Option<(f64, Instant, f64)>>,
    /// Whether it was folded before the page took the whole screen.
    pub before: Cell<Option<bool>>,
}

impl Folding {
    pub fn new(lift: Lift) -> Self {
        Self {
            lift,
            out: Cell::new(false),
            offset: Rc::default(),
            sliding: Moving::default(),
            grace: Timer::default(),
            near: Timer::default(),
            dock: Timer::default(),
            from_afar: Cell::new(false),
            was: Cell::new(None),
            before: Cell::new(None),
        }
    }

    pub fn stop(&self) {
        self.sliding.stop();
        for timer in [&self.grace, &self.near, &self.dock] {
            timer.stop();
        }
    }
}

impl Window {
    pub fn watch_edges(self: &Rc<Self>) {
        let w = self;
        self.root.connect_get_child_position(clone!(#[weak] w, #[upgrade_or] None, move |_, child| {
            (child == w.column.root.upcast_ref::<gtk::Widget>()).then(|| w.column_place())
        }));
        let edge = gtk::EventControllerMotion::builder().propagation_phase(gtk::PropagationPhase::Capture).build();
        edge.connect_motion(clone!(#[weak] w, move |c, x, y| if !w.little && w.own_event(c) { w.pointer_moved(x, y) }));
        edge.connect_leave(clone!(#[weak] w, move |_| w.pointer_left()));
        self.root.add_controller(edge);
        let over = gtk::EventControllerMotion::new();
        over.connect_enter(clone!(#[weak] w, move |_, _, _| w.folding.grace.stop()));
        over.connect_leave(clone!(#[weak] w, move |_| w.start_grace()));
        self.column.root.add_controller(over);
    }

    /// Put the column in the grid, on its side of the card.
    pub fn place_column(&self) {
        let column = &self.column.root;
        column.remove_css_class("over");
        // The card first, so the column is drawn over it when it steps clear of a dock.
        if self.card.parent().is_none() {
            self.grid.attach(&self.card, 1, 1, 1, 1);
        }
        if column.parent().is_none() {
            self.grid.attach(column, 0, 1, 1, 1);
        }
        let side = self.column.side.get();
        if let Some(place) = self.grid.layout_manager().map(|m| m.layout_child(column)).and_downcast::<gtk::GridLayoutChild>() {
            place.set_column(match side.as_str() { "left" => 0, "right" => 2, _ => 1 });
            place.set_row(match side.as_str() { "top" => 0, "bottom" => 2, _ => 1 });
        }
        self.lend_controls();
    }

    /// With the tabs at the bottom, the window's own buttons are above the page.
    fn lend_controls(&self) {
        if self.column.side.get() == "bottom" {
            self.bar.take_controls(&self.column.controls, self.column.controls_end.get());
        }
    }

    pub fn set_column_side(self: &Rc<Self>, side: &str) {
        self.lower();
        self.folding.sliding.stop();
        let (was, folded) = (self.away(), self.folded.get());
        if !was {
            self.stow(false, false);
        }
        self.column.set_side(side);
        self.column.show_folded(self.folded.get());
        self.lend_controls();
        if !self.card.has_css_class("bare") {
            self.show_bar();
        }
        if self.folded.get() {
            // As far past its new edge as it is deep there.
            self.folding.offset.set(if self.folding.out.get() { 0.0 } else { -f64::from(self.column.extent()) });
            self.root.queue_allocate();
        } else {
            self.place_column();
        }
        if folded {
            self.fold(true);
        }
    }

    /// Where a folded column sits: its offset past the window's edge.
    fn column_place(&self) -> gdk::Rectangle {
        let (extent, off) = (self.column.extent(), self.folding.offset.get().round() as i32);
        let (width, height) = (self.root.width(), self.root.height());
        let far = matches!(self.column.side.get().as_str(), "right" | "bottom");
        let at = |long: i32| if far { long - extent - off } else { off };
        if self.column.across.get() {
            gdk::Rectangle::new(0, at(height), width, extent)
        } else {
            gdk::Rectangle::new(at(width), 0, extent, height)
        }
    }

    /// Folded, the tabs are only their icons, or away: then the card takes the whole
    /// window; the column waits off the edge and slides out over the page when the pointer
    /// pushes there.
    pub fn fold(self: &Rc<Self>, on: bool) {
        self.stow(on, on && !self.little && !self.column.across.get() && self.app.is_on("fold_to_icons"));
    }

    /// Folded, and out of sight.
    pub fn away(&self) -> bool {
        self.folded.get() && !self.column.slim.get()
    }

    fn stow(self: &Rc<Self>, on: bool, slim: bool) {
        let was = self.away();
        if self.folded.replace(on) == on && self.column.slim.get() == slim {
            return;
        }
        let (own, column) = (&self.folding, &self.column.root);
        self.field.place(self);
        self.site_card.close();
        self.column.set_slim(slim, !was && (slim || !on));
        self.fit_bar();
        let away = self.away();
        self.bar.tabs.set_visible(away);
        own.from_afar.set(false); // collapsed from a button there: not out again at once
        own.near.stop();
        self.lower();
        self.column.show_folded(on);
        own.grace.stop();
        own.sliding.stop();
        own.out.set(false);
        if away && !was {
            self.grid.remove(column);
            column.add_css_class("over");
            own.offset.set(-f64::from(self.column.extent()));
            self.root.add_overlay(column);
        } else if was && !away {
            self.root.remove_overlay(column);
            own.offset.set(0.0);
            self.place_column();
        }
        self.app.save_soon();
    }

    fn slide(&self, out: bool) {
        self.folding.out.set(out);
        let to = if out { 0.0 } else { -f64::from(self.column.extent()) };
        let (root, offset) = (&self.root, self.folding.offset.clone());
        let step = clone!(#[weak] root, #[strong] offset, move |v| {
            offset.set(v);
            root.queue_allocate();
        });
        self.folding.sliding.go_clamped(&self.column.root, offset.get(), to, if out { motion::OUT } else { motion::IN }, step);
    }

    fn pointer_moved(self: &Rc<Self>, x: f64, y: f64) {
        // How far the pointer is from the edge the column is at.
        let far = match self.column.side.get().as_str() {
            "left" => x,
            "right" => f64::from(self.root.width()) - x,
            "top" => y,
            _ => f64::from(self.root.height()) - y,
        };
        self.mind_dock(far);
        if !self.away() {
            return;
        }
        let (own, now) = (&self.folding, Instant::now());
        let since = own.was.get().map(|w| (w.0, now.duration_since(w.1).as_secs_f64()));
        let speed = since.filter(|s| 0.0 < s.1 && s.1 < 0.1).map_or(0.0, |(was, s)| (was - far) / (s * 1000.0));
        own.was.set(Some((far, now, speed)));
        let (across, extent) = (self.column.across.get(), f64::from(self.column.extent()));
        if own.out.get() {
            if far < extent + f64::from(own.lift.by.get()) {
                own.grace.stop();
            } else {
                self.start_grace();
            }
            return;
        }
        if self.win.is_fullscreen() {
            return;
        }
        let hurrying = own.from_afar.get() && speed >= FAST && far <= if across { TOWARDS } else { NEAR_EDGE };
        if far <= HOT_EDGE || hurrying {
            self.come_out();
        } else if far > if across { extent } else { NEAR_EDGE } {
            own.near.stop();
            own.from_afar.set(true);
        } else if own.from_afar.get() && !own.near.is_running() {
            let w = self;
            own.near.start(NEAR_MS, clone!(#[weak] w, move || w.come_out()));
        }
    }

    /// A dock that hides comes out over the tabs once the pointer is against the edge
    /// they share: they step clear of it, and back when the pointer is on the page
    /// again.
    fn mind_dock(self: &Rc<Self>, far: f64) {
        let (own, by) = (&self.folding, self.folding.lift.by.get());
        if by > 0 {
            if far > f64::from(by + self.column.extent()) + NEAR_EDGE {
                self.lower();
            }
        } else if far > HOT_EDGE {
            own.dock.stop();
        } else if !own.dock.is_running() && (own.out.get() || !self.away()) {
            let w = self;
            own.dock.start(DOCK_MS, clone!(#[weak] w, move || {
                use gdk::ToplevelState as S;
                let state = w.win.surface().and_downcast::<gdk::Toplevel>().map_or(S::empty(), |t| t.state());
                if state.intersects(S::MAXIMIZED | S::FULLSCREEN | S::TILED) {
                    let side = w.column.side.get();
                    w.folding.lift.to(&side, dock::reach(&side));
                }
            }));
        }
    }

    pub fn lower(self: &Rc<Self>) {
        self.folding.dock.stop();
        self.folding.lift.to(&self.column.side.get(), 0);
        self.start_grace();
    }

    /// Off the window. Over the tabs' edge, on its way to them: a quick hand ends up on
    /// the desktop's bar, and the tabs are what it was for.
    fn pointer_left(self: &Rc<Self>) {
        let own = &self.folding;
        own.near.stop();
        let over = own.was.take().is_some_and(|(far, when, speed)| when.elapsed().as_millis() < 100 && speed >= FAST && far <= TOWARDS + speed * 16.0);
        if over && self.away() && self.column.across.get() && self.win.is_maximized() && !self.win.is_fullscreen() {
            if !own.out.get() {
                self.come_out();
            }
            if own.lift.by.get() == 0 {
                let w = self;
                own.grace.start(PAST_MS, clone!(#[weak] w, move || w.grace_over()));
            }
        } else {
            self.start_grace();
        }
    }

    fn come_out(&self) {
        self.folding.near.stop();
        self.folding.grace.stop();
        if self.away() && !self.folding.out.get() {
            self.slide(true);
        }
    }

    fn start_grace(self: &Rc<Self>) {
        let own = &self.folding;
        if self.away() && own.out.get() && own.lift.by.get() == 0 && !own.grace.is_running() {
            let w = self;
            own.grace.start(GRACE_MS, clone!(#[weak] w, move || w.grace_over()));
        }
    }

    fn grace_over(self: &Rc<Self>) {
        if !self.away() || !self.folding.out.get() {
            return;
        }
        if self.site_card.is_open() || self.column.menu.is_active() {
            self.start_grace(); // a menu is open
        } else {
            self.slide(false);
        }
    }

    /// A page (a video) asked for the whole screen: no column, no gap. None: it gave it
    /// back.
    pub fn page_fullscreen(self: &Rc<Self>, tab: Option<&Rc<Tab>>) {
        let own = &self.folding;
        if let Some(tab) = tab {
            if let Some(pair) = tab.pair.get() {
                pair.solo(Some(tab));
            }
            if own.before.get().is_none() {
                own.before.set(Some(self.folded.get()));
            }
            self.stow(true, false);
            self.card.add_css_class("bare");
            self.show_aside(Some(false));
            self.show_collect(Some(false));
            self.bar.root.set_visible(false);
            self.show_marks(false);
            self.set_card_gap(0);
            self.win.fullscreen();
        } else {
            self.card.remove_css_class("bare");
            self.show_bar();
            self.show_marks(self.app.is_on("bookmarks_bar"));
            self.set_card_gap(GAP);
            self.win.unfullscreen();
            self.fold(own.before.take().unwrap_or(false));
        }
    }
}
