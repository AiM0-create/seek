//! What the tab column's rows sit in: a place that makes and gives up room, and
//! the sheet of them all, which slides as one space gives way to another.

use gtk::{glib, prelude::*, subclass::prelude::*};

use crate::motion::Kind;

pub const ROW: i32 = 28; // a tab's row
pub const GAP: i32 = 2; // between rows
pub const TAB_MIN: i32 = 104; // a tab's place in a strip, at the least

glib::wrapper! {
    /// One row's place in the list. Its height (`room`; in a strip, its width) is
    /// what moves when rows make room; the row inside keeps its own size and is
    /// clipped.
    pub struct Slot(ObjectSubclass<imp::Slot>) @extends gtk::Widget, @implements gtk::Accessible, gtk::Buildable, gtk::ConstraintTarget;
}

impl Slot {
    /// `full`: the room it has once nothing moves.
    pub fn new(child: Option<&gtk::Widget>, full: i32, across: bool) -> Self {
        let slot: Self = glib::Object::new();
        slot.set_overflow(gtk::Overflow::Hidden);
        slot.turn(full, across);
        if let Some(child) = child {
            child.set_parent(&slot);
        }
        slot
    }

    pub fn turn(&self, full: i32, across: bool) {
        self.imp().across.set(across);
        self.set_full(full);
    }

    pub fn full(&self) -> i32 {
        self.imp().full.get()
    }

    pub fn set_full(&self, full: i32) {
        self.imp().full.set(full);
        self.imp().moving.stop();
        self.set_room(full.into());
    }

    /// Without the room itself.
    pub fn from_nothing(&self) {
        self.imp().moving.stop();
        self.set_room(0.0);
    }

    fn set_room(&self, room: f64) {
        self.imp().room.set(room);
        self.queue_resize();
    }

    pub fn glide(&self, to: f64, kind: Kind, done: impl FnOnce(&Self) + 'static) {
        let (a, b) = (self.downgrade(), self.downgrade());
        self.imp().moving.go(
            self,
            self.imp().room.get(),
            to,
            kind,
            move |v| if let Some(slot) = a.upgrade() { slot.set_room(v) },
            move || if let Some(slot) = b.upgrade() { done(&slot) },
        );
    }

    pub fn stop(&self) {
        self.imp().moving.stop();
    }
}

glib::wrapper! {
    /// The tabs, moved sideways by `shift`.
    pub struct Sheet(ObjectSubclass<imp::Sheet>) @extends gtk::Widget, @implements gtk::Accessible, gtk::Buildable, gtk::ConstraintTarget;
}

impl Sheet {
    pub fn new(child: &impl IsA<gtk::Widget>) -> Self {
        let sheet: Self = glib::Object::new();
        sheet.set_overflow(gtk::Overflow::Hidden);
        child.set_parent(&sheet);
        sheet
    }

    pub fn shift(&self, by: f64) {
        self.imp().moving.stop();
        self.put(by);
    }

    fn put(&self, by: f64) {
        self.imp().shift.set(by);
        self.queue_allocate();
    }

    /// Back to its place, from where it is or from `from`.
    pub fn slide_back(&self, from: Option<f64>) {
        let sheet = self.downgrade();
        let from = from.unwrap_or(self.imp().shift.get());
        self.imp().moving.go(self, from, 0.0, crate::motion::GLIDE, move |v| if let Some(s) = sheet.upgrade() { s.put(v) }, || {});
    }
}

mod imp {
    use super::{GAP, ROW, TAB_MIN};
    use crate::motion::Moving;
    use gtk::{glib, graphene, gsk, prelude::*, subclass::prelude::*, Orientation};
    use std::cell::Cell;

    #[derive(Default)]
    pub struct Slot {
        pub across: Cell<bool>,
        pub full: Cell<i32>,
        pub room: Cell<f64>,
        pub moving: Moving,
    }

    #[glib::object_subclass]
    impl ObjectSubclass for Slot {
        const NAME: &'static str = "SeekSlot";
        type Type = super::Slot;
        type ParentType = gtk::Widget;
    }

    impl ObjectImpl for Slot {
        fn dispose(&self) {
            self.moving.stop();
            while let Some(child) = self.obj().first_child() {
                child.unparent();
            }
        }
    }

    impl WidgetImpl for Slot {
        fn measure(&self, orientation: Orientation, _for_size: i32) -> (i32, i32, i32, i32) {
            if (orientation == Orientation::Horizontal) == self.across.get() {
                let room = self.room.get().round().max(0.0) as i32;
                return (room, room, -1, -1);
            }
            self.obj().first_child().map_or((0, 0, -1, -1), |c| c.measure(orientation, -1))
        }

        fn size_allocate(&self, width: i32, height: i32, _baseline: i32) {
            let Some(child) = self.obj().first_child() else { return };
            if self.across.get() {
                let least = child.measure(Orientation::Horizontal, -1).0;
                child.allocate((self.full.get() - GAP).max(least), height, -1, None);
            } else {
                let tall = child.measure(Orientation::Vertical, width).0;
                child.allocate(width, tall.max(ROW), -1, None);
            }
        }
    }

    #[derive(Default)]
    pub struct Sheet {
        pub shift: Cell<f64>,
        pub moving: Moving,
    }

    #[glib::object_subclass]
    impl ObjectSubclass for Sheet {
        const NAME: &'static str = "SeekSheet";
        type Type = super::Sheet;
        type ParentType = gtk::Widget;
    }

    impl ObjectImpl for Sheet {
        fn dispose(&self) {
            self.moving.stop();
            while let Some(child) = self.obj().first_child() {
                child.unparent();
            }
        }
    }

    impl WidgetImpl for Sheet {
        fn request_mode(&self) -> gtk::SizeRequestMode {
            self.obj().first_child().map_or(gtk::SizeRequestMode::ConstantSize, |c| c.request_mode())
        }

        fn measure(&self, orientation: Orientation, for_size: i32) -> (i32, i32, i32, i32) {
            let Some(child) = self.obj().first_child() else { return (0, 0, -1, -1) };
            let (least, usual, ..) = child.measure(orientation, for_size);
            // A strip never asks for a wider window than there is: its tabs scroll.
            (if orientation == Orientation::Horizontal { least.min(TAB_MIN) } else { least }, usual, -1, -1)
        }

        fn size_allocate(&self, width: i32, height: i32, baseline: i32) {
            let Some(child) = self.obj().first_child() else { return };
            let by = self.shift.get() as f32;
            let moved = (by.abs() > 0.01).then(|| gsk::Transform::new().translate(&graphene::Point::new(by, 0.0)));
            child.allocate(width, height, baseline, moved);
        }
    }
}
