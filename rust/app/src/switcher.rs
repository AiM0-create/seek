//! Ctrl+Tab: the tabs as cards, the last used first, for as long as Ctrl is held. A
//! quick press goes straight back to the tab before this one.

use gtk::{gdk, glib, glib::clone, pango, prelude::*, Align, Orientation};
use std::cell::Cell;
use std::rc::{Rc, Weak};

use crate::column::fill_icon;
use crate::held::Held;
use crate::pictures;
use crate::tab::Tab;
use crate::timer::Timer;
use crate::window::Window;

const MOST: usize = 10;
const ACROSS: usize = 5;
const SHOW_MS: u64 = 150;
const CARD_W: i32 = 176;
const EDGE: i32 = 16; // a card's padding and border, both sides
const ASK_MS: u64 = 40; // between two pictures asked for
const STILL: f64 = 2.0; // px the pointer moves before it picks a card

pub struct Switcher {
    pub root: gtk::Box,
    grid: gtk::Grid,
    window: Held<Weak<Window>>,
    tabs: Held<Vec<Rc<Tab>>>,
    cards: Held<Vec<(gtk::Button, gtk::Picture)>>,
    at: Cell<usize>,
    timer: Timer,
    asking: Timer,
}

/// The tab in front, the others by when they were left, then those never looked at,
/// in the column's order.
fn order(w: &Window) -> Vec<Rc<Tab>> {
    let front = w.active().filter(|t| w.has(t));
    let is_front = |t: &Rc<Tab>| front.as_ref().is_some_and(|f| Rc::ptr_eq(f, t));
    let (mut seen, rest): (Vec<_>, Vec<_>) = w.tabs.get().into_iter().filter(|t| !is_front(t)).partition(|t| t.left.get() > 0.0);
    seen.sort_by(|a, b| b.left.get().total_cmp(&a.left.get()));
    front.iter().cloned().chain(seen).chain(rest).collect()
}

impl Switcher {
    pub fn new() -> Rc<Self> {
        let root = gtk::Box::builder().visible(false).css_classes(["switcher"]).build();
        let grid = gtk::Grid::builder().column_spacing(8).row_spacing(8).hexpand(true).halign(Align::Center).valign(Align::Center);
        let grid = grid.css_classes(["switcher-cards"]).build();
        root.append(&grid);
        let own = Rc::new(Self {
            root,
            grid,
            window: Held::default(),
            tabs: Held::default(),
            cards: Held::default(),
            at: Cell::new(0),
            timer: Timer::default(),
            asking: Timer::default(),
        });
        let click = gtk::GestureClick::new();
        click.connect_released(clone!(#[weak] own, move |_, _, _, _| own.stop()));
        own.root.add_controller(click);
        own
    }

    pub fn belongs_to(&self, w: &Rc<Window>) {
        self.window.set(Rc::downgrade(w));
    }

    pub fn step(self: &Rc<Self>, by: i32) {
        let Some(w) = self.window.get().upgrade() else { return };
        let mut tabs = self.tabs.get();
        if tabs.is_empty() {
            tabs = order(&w);
            tabs.truncate(MOST);
            if tabs.len() > 1 {
                self.at.set(by.rem_euclid(tabs.len() as i32) as usize);
                self.tabs.set(tabs);
                let own = self;
                self.timer.start(SHOW_MS, clone!(#[weak] own, move || own.show()));
            }
            return;
        }
        self.at.set((self.at.get() as i32 + by).rem_euclid(tabs.len() as i32) as usize);
        if self.root.is_visible() { self.mark() } else { self.show() }
    }

    /// Ctrl let go: to the card chosen.
    pub fn take(&self) {
        let tab = self.tabs.get().get(self.at.get()).cloned();
        self.stop();
        if let (Some(w), Some(tab)) = (self.window.get().upgrade(), tab) {
            w.select(&tab);
        }
    }

    pub fn stop(&self) {
        self.timer.stop();
        self.asking.stop();
        self.tabs.set(vec![]);
        self.root.set_visible(false);
        for (card, _) in self.cards.take() {
            self.grid.remove(&card);
        }
    }

    /// A key while it's up. True: it was the switcher's.
    pub fn key(self: &Rc<Self>, key: gdk::Key, held: gdk::ModifierType) -> bool {
        use gdk::Key as K;
        let all = self.tabs.get().len() as i32;
        if all == 0 {
            return false;
        }
        let by = match key {
            K::Tab if held.contains(gdk::ModifierType::SHIFT_MASK) => -1,
            K::Tab | K::Right => 1,
            K::ISO_Left_Tab | K::Left => -1,
            K::Up => -(ACROSS as i32),
            K::Down => ACROSS as i32,
            K::Escape => {
                self.stop();
                return true;
            }
            K::Return | K::KP_Enter => {
                self.take();
                return true;
            }
            K::Control_L | K::Control_R | K::Shift_L | K::Shift_R => return true,
            _ => {
                self.stop();
                return false;
            }
        };
        if by.abs() == 1 || (0..all).contains(&(self.at.get() as i32 + by)) {
            self.step(by);
        }
        true
    }

    // -- the cards ------------------------------------------------------------------------

    fn show(self: &Rc<Self>) {
        self.timer.stop();
        let Some(w) = self.window.get().upgrade() else { return };
        let tabs = self.tabs.get();
        let across = tabs.len().clamp(1, ACROSS) as i32;
        let width = ((w.win.width() - 48) / across - 8).clamp(96, CARD_W);
        let cards: Vec<_> = tabs.iter().enumerate().map(|(i, tab)| self.card(i, tab, width)).collect();
        for (i, (card, _)) in cards.iter().enumerate() {
            self.grid.attach(card, (i % ACROSS) as i32, (i / ACROSS) as i32, 1, 1);
        }
        self.cards.set(cards);
        self.mark();
        self.root.set_visible(true);
        self.ask(tabs.into_iter().filter(|t| t.picture.get().is_none() && t.view().is_some()).collect());
    }

    /// The missing pictures, one after the other.
    fn ask(self: &Rc<Self>, mut missing: Vec<Rc<Tab>>) {
        if missing.is_empty() {
            return;
        }
        let (own, tab) = (self, missing.remove(0));
        self.asking.start(ASK_MS, clone!(#[weak] own, move || {
            pictures::take(&tab.clone(), clone!(#[weak] own, move || {
                let at = own.tabs.get().iter().position(|t| Rc::ptr_eq(t, &tab));
                if let Some((_, picture)) = at.and_then(|i| own.cards.get().get(i).cloned()) {
                    picture.set_paintable(tab.picture.get().as_ref());
                }
            }));
            own.ask(missing);
        }));
    }

    fn card(self: &Rc<Self>, i: usize, tab: &Rc<Tab>, width: i32) -> (gtk::Button, gtk::Picture) {
        let all = gtk::Box::new(Orientation::Vertical, 6);
        let room = width - EDGE;
        let (framed, picture) = pictures::frame(room, (f64::from(room) * pictures::SHAPE).round() as i32);
        picture.set_paintable(tab.picture.get().as_ref());
        framed.add_css_class("switcher-picture");
        all.append(&framed);
        let name = gtk::Box::new(Orientation::Horizontal, 6);
        let icon = gtk::Box::builder().valign(Align::Center).width_request(16).height_request(16).build();
        fill_icon(&icon, tab, false);
        name.append(&icon);
        let title = gtk::Label::builder().label(tab.shown_title()).xalign(0.0).hexpand(true).max_width_chars(1);
        name.append(&title.ellipsize(pango::EllipsizeMode::End).build());
        all.append(&name);
        let card = gtk::Button::builder().child(&all).focusable(false).focus_on_click(false).css_classes(["switcher-card"]).build();
        let own = self;
        card.connect_clicked(clone!(#[weak] own, move |_| {
            own.at.set(i);
            crate::actions::later(move || own.take()); // the card goes with it
        }));
        // The pointer picks a card once it has moved, not by lying there.
        let (motion, first) = (gtk::EventControllerMotion::new(), Rc::new(Cell::new(None::<(f64, f64)>)));
        motion.connect_motion(clone!(#[weak] own, #[strong] first, move |_, x, y| match first.get() {
            None => first.set(Some((x, y))),
            Some(at) if i != own.at.get() && (x - at.0).abs() + (y - at.1).abs() > STILL => {
                own.at.set(i);
                own.mark();
            }
            _ => {}
        }));
        motion.connect_leave(move |_| first.set(None));
        card.add_controller(motion);
        (card, picture)
    }

    fn mark(&self) {
        for (i, (card, _)) in self.cards.get().iter().enumerate() {
            if i == self.at.get() { card.add_css_class("on") } else { card.remove_css_class("on") }
        }
    }
}
