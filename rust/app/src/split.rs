//! Two tabs side by side in the card, with a divider between them.

use gtk::{gdk, glib, glib::clone, graphene, prelude::*, subclass::prelude::*};
use std::rc::Rc;

use crate::tab::Tab;

pub const GUTTER: i32 = 7;
const LEAST: i32 = 250; // a page's width; with no room for two, only the one in use shows
const CATCH: f64 = 15.0; // the divider snaps to even this close to it
const LET_GO: f64 = 20.0; // and stays there until it's this far

/// (where the divider goes, whether it's held at the middle).
fn snap(at: f64, middle: f64, held: bool) -> (f64, bool) {
    let held = (at - middle).abs() <= if held { LET_GO } else { CATCH };
    (if held { middle } else { at }, held)
}

/// The two pages' widths, or None when there isn't room for both.
fn widths(width: i32, ratio: f64) -> Option<(i32, i32)> {
    let room = width - GUTTER;
    if room < 2 * LEAST {
        return None;
    }
    let first = ((f64::from(room) * ratio).round() as i32).min(room - LEAST).max(LEAST);
    Some((first, room - first))
}

glib::wrapper! {
    pub struct Pair(ObjectSubclass<imp::Pair>) @extends gtk::Widget, @implements gtk::Accessible, gtk::Buildable, gtk::ConstraintTarget;
}

impl Pair {
    pub fn new(first: &Rc<Tab>, second: &Rc<Tab>, ratio: f64) -> Self {
        let pair: Self = glib::Object::new();
        pair.set_hexpand(true);
        pair.set_vexpand(true);
        pair.set_overflow(gtk::Overflow::Hidden);
        let own = pair.imp();
        let ratio = ratio.clamp(0.1, 0.9);
        own.ratio.set(ratio);
        own.held.set(ratio == 0.5);
        own.tabs.set(vec![Rc::downgrade(first), Rc::downgrade(second)]);
        own.divider.add_css_class("split-divider");
        own.divider.set_cursor(gdk::Cursor::from_name("col-resize", None).as_ref());
        first.page.set_parent(&pair);
        own.divider.set_parent(&pair);
        second.page.set_parent(&pair);
        let drag = gtk::GestureDrag::new();
        drag.connect_drag_begin(clone!(#[weak] pair, move |_, x, _| {
            let both = widths(pair.width(), pair.ratio());
            pair.imp().from.set(both.map(|b| (f64::from(b.0), pair.along(x))));
        }));
        drag.connect_drag_update(clone!(#[weak] pair, move |g, dx, _| {
            if let (Some((x, _)), Some((start, at))) = (g.start_point(), pair.imp().from.get()) {
                pair.move_to(start + pair.along(x + dx) - at);
            }
        }));
        drag.connect_drag_end(clone!(#[weak] pair, move |_, _, _| if let Some(w) = pair.tabs().first().and_then(|t| t.window()) { w.app.save_soon() }));
        own.divider.add_controller(drag);
        // A press in a page makes it the one in use. Only watched.
        let press = gtk::GestureClick::builder().button(0).propagation_phase(gtk::PropagationPhase::Capture).build();
        press.connect_pressed(clone!(#[weak] pair, move |_, _, x, _| pair.pressed(x)));
        pair.add_controller(press);
        pair
    }

    pub fn tabs(&self) -> Vec<Rc<Tab>> {
        self.imp().tabs.get().iter().filter_map(|t| t.upgrade()).collect()
    }

    pub fn ratio(&self) -> f64 {
        self.imp().ratio.get()
    }

    pub fn other(&self, tab: &Rc<Tab>) -> Option<Rc<Tab>> {
        self.tabs().into_iter().find(|t| !Rc::ptr_eq(t, tab))
    }

    /// The tab that has it all, its page being in full screen.
    pub fn solo(&self, tab: Option<&Rc<Tab>>) {
        self.imp().solo.set(tab.map(|t| t.id));
        self.queue_allocate();
    }

    pub fn take_apart(&self) {
        while let Some(child) = self.first_child() {
            child.unparent();
        }
    }

    /// The one tab to show, or None for both.
    fn alone(&self) -> Option<u64> {
        let own = self.imp();
        own.solo.get().or_else(|| {
            if widths(self.width(), own.ratio.get()).is_some() {
                return None;
            }
            let tabs = self.tabs();
            let front = tabs.first().and_then(|t| t.window()).and_then(|w| w.active()).map(|t| t.id);
            tabs.iter().map(|t| t.id).find(|id| Some(*id) == front).or(tabs.first().map(|t| t.id))
        })
    }

    fn along(&self, x: f64) -> f64 {
        let at = self.imp().divider.compute_point(self, &graphene::Point::new(x as f32, 0.0));
        at.map_or(x, |p| p.x().into())
    }

    /// The first page `first` wide, or even when that is close.
    fn move_to(&self, first: f64) {
        let room = self.width() - GUTTER;
        if room < 2 * LEAST {
            return;
        }
        let own = self.imp();
        let (at, held) = snap(first, f64::from(room) / 2.0, own.held.get());
        own.held.set(held);
        own.ratio.set(if held { 0.5 } else { at.clamp(LEAST.into(), (room - LEAST).into()) / f64::from(room) });
        self.queue_allocate();
    }

    fn pressed(&self, x: f64) {
        let Some((first, _)) = widths(self.width(), self.ratio()).filter(|_| self.alone().is_none()) else { return };
        let tabs = self.tabs();
        let tab = if x < first.into() { tabs.first() } else if x >= (first + GUTTER).into() { tabs.last() } else { None };
        let Some((tab, w)) = tab.and_then(|t| Some((t, t.window()?))) else { return };
        if !w.active().is_some_and(|a| Rc::ptr_eq(&a, tab)) {
            w.select(tab);
        }
    }
}

mod imp {
    use super::{widths, GUTTER};
    use crate::held::Held;
    use crate::tab::Tab;
    use gtk::{glib, graphene, gsk, prelude::*, subclass::prelude::*, Orientation};
    use std::cell::Cell;
    use std::rc::Weak;

    #[derive(Default)]
    pub struct Pair {
        pub tabs: Held<Vec<Weak<Tab>>>,
        pub ratio: Cell<f64>,
        pub held: Cell<bool>,
        pub solo: Cell<Option<u64>>,
        pub from: Cell<Option<(f64, f64)>>,
        pub divider: gtk::Box,
    }

    #[glib::object_subclass]
    impl ObjectSubclass for Pair {
        const NAME: &'static str = "SeekPair";
        type Type = super::Pair;
        type ParentType = gtk::Widget;
    }

    impl ObjectImpl for Pair {
        fn dispose(&self) {
            self.obj().take_apart();
        }
    }

    impl WidgetImpl for Pair {
        fn measure(&self, orientation: Orientation, _for_size: i32) -> (i32, i32, i32, i32) {
            if orientation == Orientation::Horizontal {
                return (0, 0, -1, -1);
            }
            let sizes: Vec<_> = self.obj().tabs().iter().map(|t| t.page.measure(orientation, -1)).collect();
            (sizes.iter().map(|s| s.0).max().unwrap_or(0), sizes.iter().map(|s| s.1).max().unwrap_or(0), -1, -1)
        }

        fn size_allocate(&self, width: i32, height: i32, _baseline: i32) {
            let (alone, both) = (self.obj().alone(), widths(width, self.ratio.get()));
            self.divider.set_child_visible(alone.is_none());
            let mut x = 0;
            for (i, tab) in self.obj().tabs().iter().enumerate() {
                let page = &tab.page;
                if page.parent().as_ref() != Some(self.obj().upcast_ref()) {
                    continue;
                }
                page.set_child_visible(alone.is_none_or(|id| id == tab.id));
                match (alone, both) {
                    (None, Some((first, second))) => {
                        let wide = if i == 0 { first } else { second };
                        put(page, x, wide, height);
                        x += wide;
                        if i == 0 {
                            put(&self.divider, x, GUTTER, height);
                            x += GUTTER;
                        }
                    }
                    (Some(id), _) if id == tab.id => put(page, 0, width, height),
                    _ => {}
                }
            }
        }
    }

    fn put(widget: &impl IsA<gtk::Widget>, x: i32, width: i32, height: i32) {
        let wide = width.max(widget.measure(Orientation::Horizontal, -1).0);
        let tall = height.max(widget.measure(Orientation::Vertical, wide).0);
        widget.allocate(wide, tall, -1, Some(gsk::Transform::new().translate(&graphene::Point::new(x as f32, 0.0))));
    }
}
