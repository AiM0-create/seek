//! Seek made easier to see and to follow: colours moved apart for those who don't
//! tell some of them from others, larger letters, lines under links, stronger
//! greys, less motion. All off at first.

use gtk::{gdk, glib, graphene, prelude::*, subclass::prelude::*};
use std::cell::RefCell;

type Colours = [[f32; 3]; 3];

// What each kind of eye sees of red, green and blue (Machado, Oliveira and
// Fernandes, 2009), and where what it misses is shown instead.
const RED: (Colours, Colours) = (
    [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
    [[0.0, 0.0, 0.0], [0.7, 1.0, 0.0], [0.7, 0.0, 1.0]],
);
const GREEN: (Colours, Colours) = (
    [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]],
    [[0.0, 0.0, 0.0], [0.7, 1.0, 0.0], [0.7, 0.0, 1.0]],
);
const BLUE: (Colours, Colours) = (
    [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.303900]],
    [[1.0, 0.0, 0.7], [0.0, 1.0, 0.7], [0.0, 0.0, 0.0]],
);
const GREY: Colours = [[0.2126, 0.7152, 0.0722]; 3];
const ONE: Colours = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]];

const STRONG: &str = "
@define-color ink rgb(0, 0, 0);
@define-color muted rgb(75, 75, 75);
@define-color faint rgb(165, 165, 165);
@define-color asleep rgb(75, 75, 75);
@define-color hairline rgb(150, 150, 150);
@define-color ink_dark rgb(255, 255, 255);
@define-color muted_dark rgb(205, 205, 205);
@define-color faint_dark rgb(95, 95, 95);
@define-color asleep_dark rgb(205, 205, 205);
@define-color hairline_dark rgb(120, 120, 120);
";

thread_local! {
    static THROUGH: RefCell<Option<graphene::Matrix>> = const { RefCell::new(None) };
    static LENSES: RefCell<Vec<glib::WeakRef<Lens>>> = const { RefCell::new(vec![]) };
    static DARKER: RefCell<Option<gtk::CssProvider>> = const { RefCell::new(None) };
}

/// The 3 × 3 a colour goes through. Greys stay as they are.
fn matrix(kind: &str) -> Option<Colours> {
    let (seen, moved) = match kind {
        "grey" => return Some(GREY),
        "red" => RED,
        "green" => GREEN,
        "blue" => BLUE,
        _ => return None,
    };
    let mut out = ONE;
    for (r, row) in out.iter_mut().enumerate() {
        for (c, cell) in row.iter_mut().enumerate() {
            *cell += (0..3).map(|k| moved[r][k] * (ONE[k][c] - seen[k][c])).sum::<f32>();
        }
    }
    Some(out)
}

glib::wrapper! {
    /// What a window shows, its colours moved apart when asked: Seek's own and the
    /// pages' alike.
    pub struct Lens(ObjectSubclass<imp::Lens>) @extends gtk::Widget, @implements gtk::Accessible, gtk::Buildable, gtk::ConstraintTarget;
}

impl Lens {
    pub fn new(child: &impl IsA<gtk::Widget>) -> Self {
        let lens: Self = glib::Object::new();
        child.set_parent(&lens);
        LENSES.with_borrow_mut(|all| {
            all.retain(|l| l.upgrade().is_some());
            all.push(lens.downgrade());
        });
        lens
    }
}

pub fn colours(kind: &str) {
    // Graphene's matrices are written the other way round: columns first.
    let through = matrix(kind).map(|m| {
        graphene::Matrix::from_float(std::array::from_fn(|i| {
            let (r, c) = (i / 4, i % 4);
            if r < 3 && c < 3 { m[c][r] } else { f32::from(u8::from(r == c)) }
        }))
    });
    THROUGH.set(through);
    LENSES.with_borrow(|all| all.iter().filter_map(|l| l.upgrade()).for_each(|l| l.queue_draw()));
}

pub fn strong_contrast(on: bool) {
    let Some(display) = gdk::Display::default() else { return };
    if let Some(was) = DARKER.take() {
        gtk::style_context_remove_provider_for_display(&display, &was);
    }
    if on {
        let css = gtk::CssProvider::new();
        css.load_from_string(STRONG);
        gtk::style_context_add_provider_for_display(&display, &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION + 1);
        DARKER.set(Some(css));
    }
}

pub fn less_motion(on: bool) {
    let Some(settings) = gtk::Settings::default() else { return };
    if on {
        settings.set_gtk_enable_animations(false);
    } else {
        settings.reset_property("gtk-enable-animations"); // the desktop's own answer again
    }
}

mod imp {
    use super::*;

    #[derive(Default)]
    pub struct Lens;

    #[glib::object_subclass]
    impl ObjectSubclass for Lens {
        const NAME: &'static str = "SeekLens";
        type Type = super::Lens;
        type ParentType = gtk::Widget;

        fn class_init(class: &mut Self::Class) {
            class.set_layout_manager_type::<gtk::BinLayout>();
        }
    }

    impl ObjectImpl for Lens {
        fn dispose(&self) {
            while let Some(child) = self.obj().first_child() {
                child.unparent();
            }
        }
    }

    impl WidgetImpl for Lens {
        fn snapshot(&self, snapshot: &gtk::Snapshot) {
            let through = THROUGH.with_borrow(|m| m.as_ref().map(|m| snapshot.push_color_matrix(m, &graphene::Vec4::zero())));
            self.parent_snapshot(snapshot);
            if through.is_some() {
                snapshot.pop();
            }
        }
    }
}
