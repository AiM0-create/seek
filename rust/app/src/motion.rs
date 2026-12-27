//! Springs that move like the macOS browser Search. Work that holds up the main
//! loop (new filter rules handed to WebKit) waits for a moment between them
//! instead of dropping their frames.

use adw::prelude::*;
use gtk::{gio, glib};
use std::cell::Cell;
use std::f64::consts::PI;
use std::time::{Duration, Instant};

const QUIET: Duration = Duration::from_millis(1500);
const LIGHT_MS: u32 = 160;
const QUICK_MS: u32 = 140;

/// (response in seconds, damping)
pub type Kind = (f64, f64);
pub const GLIDE: Kind = (0.34, 0.82);
pub const SETTLE: Kind = (0.30, 0.86);
pub const PRESS: Kind = (0.22, 0.9);
pub const OUT: Kind = (0.14, 0.86);
pub const IN: Kind = (0.13, 1.0);
/// No spring: there in QUICK_MS.
pub const QUICK: Kind = (0.0, 0.0);

thread_local!(static ENDS: Cell<Option<Instant>> = const { Cell::new(None) });

/// An animation starts that lasts so long.
pub fn note(ms: u32) {
    let end = Instant::now() + Duration::from_millis(ms.min(5000).into());
    ENDS.set(Some(ENDS.get().map_or(end, |last| last.max(end))));
}

/// Whether one runs, or ended less than QUIET ago.
pub fn busy() -> bool {
    ENDS.get().is_some_and(|end| end + QUIET > Instant::now())
}

pub fn reduced() -> bool {
    std::env::var_os("SEEK_REDUCE_MOTION").is_some_and(|v| v == "1")
        || gtk::Settings::default().is_some_and(|s| !s.is_gtk_enable_animations())
}

fn light() -> bool {
    gio::PowerProfileMonitor::get_default().is_power_saver_enabled()
}

/// From one value to another, each handed to `step`. What is returned may be
/// stopped with pause().
pub fn animate(widget: &impl IsA<gtk::Widget>, from: f64, to: f64, kind: Kind, step: impl Fn(f64) + 'static) -> Option<adw::Animation> {
    if reduced() {
        step(to);
        return None;
    }
    let target = adw::CallbackAnimationTarget::new(step);
    let (response, damping) = kind;
    let animation: adw::Animation = if kind == QUICK || light() {
        let ms = if kind == QUICK { QUICK_MS } else { LIGHT_MS };
        note(ms);
        adw::TimedAnimation::builder().widget(widget).value_from(from).value_to(to).duration(ms).target(&target).build().upcast()
    } else {
        let params = adw::SpringParams::new(damping, 1.0, (2.0 * PI / response).powi(2));
        let spring = adw::SpringAnimation::new(widget, from, to, params, target);
        note(spring.estimated_duration());
        spring.upcast()
    };
    animation.play();
    Some(animation)
}

/// One thing that moves: starting it again, or stopping it, leaves it where it is
/// and the end of the last move untold.
#[derive(Default)]
pub struct Moving(std::cell::RefCell<Option<adw::Animation>>);

impl Moving {
    /// Whether one was running.
    pub fn stop(&self) -> bool {
        self.0.take().is_some_and(|a| {
            let ran = a.state() == adw::AnimationState::Playing;
            a.pause();
            ran
        })
    }

    pub fn go(&self, widget: &impl IsA<gtk::Widget>, from: f64, to: f64, kind: Kind, step: impl Fn(f64) + 'static, done: impl FnOnce() + 'static) {
        self.stop();
        match animate(widget, from, to, kind, step) {
            Some(animation) => {
                let done = Cell::new(Some(done));
                animation.connect_done(move |_| if let Some(done) = done.take() { done() });
                self.0.replace(Some(animation));
            }
            None => done(),
        }
    }

    /// Not past its end on the way, for what can't be less than nothing.
    pub fn go_clamped(&self, widget: &impl IsA<gtk::Widget>, from: f64, to: f64, kind: Kind, step: impl Fn(f64) + 'static) {
        self.go(widget, from, to, kind, step, || {});
        if let Some(spring) = self.0.borrow().as_ref().and_then(|a| a.downcast_ref::<adw::SpringAnimation>()) {
            spring.set_clamp(true);
        }
    }
}

glib::wrapper! {
    /// A one-child container that draws its child scaled about its centre: no
    /// layout change for the neighbours.
    pub struct ScaleBin(ObjectSubclass<imp::ScaleBin>) @extends gtk::Widget, @implements gtk::Accessible, gtk::Buildable, gtk::ConstraintTarget;
}

impl ScaleBin {
    pub fn new(child: &impl IsA<gtk::Widget>) -> Self {
        let bin: Self = glib::Object::new();
        child.set_parent(&bin);
        bin
    }

    /// Fade and scale in, for a panel just shown.
    pub fn come_in(&self) {
        self.settle();
        if reduced() {
            return;
        }
        let bin = self.downgrade();
        let show = move |v: f64| {
            if let Some(bin) = bin.upgrade() {
                bin.set_opacity(v.clamp(0.0, 1.0));
                glib::subclass::prelude::ObjectSubclassIsExt::imp(&bin).scale.set((0.96 + 0.04 * v) as f32);
                bin.queue_allocate();
            }
        };
        show(0.0);
        glib::subclass::prelude::ObjectSubclassIsExt::imp(self).moving.replace(animate(self, 0.0, 1.0, SETTLE, show));
    }

    /// It gives a little under a press, and comes back.
    pub fn press(&self, down: bool) {
        let own = glib::subclass::prelude::ObjectSubclassIsExt::imp(self);
        let bin = self.downgrade();
        let show = move |v: f64| {
            if let Some(bin) = bin.upgrade() {
                glib::subclass::prelude::ObjectSubclassIsExt::imp(&bin).scale.set(v as f32);
                bin.queue_allocate();
            }
        };
        let from = own.scale.get().into();
        if let Some(moving) = own.moving.take() {
            moving.pause();
        }
        own.moving.replace(animate(self, from, if down { 0.97 } else { 1.0 }, PRESS, show));
    }

    /// Fully there at once, whatever was moving.
    pub fn settle(&self) {
        let own = glib::subclass::prelude::ObjectSubclassIsExt::imp(self);
        if let Some(moving) = own.moving.take() {
            moving.pause();
        }
        own.scale.set(1.0);
        self.set_opacity(1.0);
        self.queue_allocate();
    }
}

mod imp {
    use gtk::{glib, graphene, gsk, prelude::*, subclass::prelude::*};
    use std::cell::{Cell, RefCell};

    pub struct ScaleBin {
        pub scale: Cell<f32>,
        pub moving: RefCell<Option<adw::Animation>>,
    }

    impl Default for ScaleBin {
        fn default() -> Self {
            Self { scale: Cell::new(1.0), moving: RefCell::default() }
        }
    }

    #[glib::object_subclass]
    impl ObjectSubclass for ScaleBin {
        const NAME: &'static str = "SeekScaleBin";
        type Type = super::ScaleBin;
        type ParentType = gtk::Widget;
    }

    impl ObjectImpl for ScaleBin {
        fn dispose(&self) {
            while let Some(child) = self.obj().first_child() {
                child.unparent();
            }
        }
    }

    impl WidgetImpl for ScaleBin {
        fn request_mode(&self) -> gtk::SizeRequestMode {
            self.obj().first_child().map_or(gtk::SizeRequestMode::ConstantSize, |c| c.request_mode())
        }

        fn measure(&self, orientation: gtk::Orientation, for_size: i32) -> (i32, i32, i32, i32) {
            self.obj().first_child().filter(|c| c.is_visible()).map_or((0, 0, -1, -1), |c| c.measure(orientation, for_size))
        }

        fn size_allocate(&self, width: i32, height: i32, baseline: i32) {
            let Some(child) = self.obj().first_child() else { return };
            let (s, w, h) = (self.scale.get(), width as f32, height as f32);
            let transform = ((s - 1.0).abs() > 1e-4).then(|| {
                let there = gsk::Transform::new().translate(&graphene::Point::new(w / 2.0, h / 2.0));
                there.scale(s, s).translate(&graphene::Point::new(-w / 2.0, -h / 2.0))
            });
            child.allocate(width, height, baseline, transform);
        }
    }
}
