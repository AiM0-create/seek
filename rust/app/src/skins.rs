//! What a board's folder wears: a colour and a pattern, chosen for each.

use gtk::{gdk, glib, graphene, gsk, prelude::*, subclass::prelude::*};
use seek_core::boards::{COLOURS, PATTERNS};
use std::cell::RefCell;
use std::rc::Rc;

use crate::plate;

pub type Skin = (String, String);

// White words are easy to read on every one. The grey one is plate.css's.
const RGB: [(&str, &str); 8] = [
    ("blue", "#2b63c6"), ("indigo", "#5450c4"), ("purple", "#8344b8"), ("pink", "#b52d77"),
    ("red", "#b93838"), ("orange", "#a8500f"), ("green", "#2a7547"), ("teal", "#0f6c70"),
];

/// None for the grey one.
pub fn rgba(colour: &str) -> Option<gdk::RGBA> {
    gdk::RGBA::parse(RGB.iter().find(|c| c.0 == colour)?.1).ok()
}

pub fn darker(c: &gdk::RGBA) -> gdk::RGBA {
    gdk::RGBA::new(c.red() * 0.72, c.green() * 0.72, c.blue() * 0.72, 1.0)
}

/// `kind` over a rectangle; the caller clips it to a shape.
pub fn pattern(snapshot: &gtk::Snapshot, kind: &str, (x, y, w, h): (f32, f32, f32, f32), ink: &gdk::RGBA, step: f32) {
    let b = gsk::PathBuilder::new();
    let (across, down) = ((w / step) as i32, (h / step) as i32);
    match kind {
        "dots" => {
            for row in 0..down + 2 {
                for i in 0..across + 2 {
                    let at = graphene::Point::new(x + i as f32 * step + (row % 2) as f32 * step / 2.0, y + row as f32 * step);
                    b.add_circle(&at, step * 0.13);
                }
            }
            return snapshot.append_fill(&b.to_path(), gsk::FillRule::Winding, ink);
        }
        "stripes" => {
            for i in 0..=((w + h) / step) as i32 {
                b.move_to(x + i as f32 * step, y);
                b.line_to(x + i as f32 * step - h, y + h);
            }
        }
        "grid" => {
            for i in 0..=across {
                b.move_to(x + (i as f32 + 0.5) * step, y);
                b.line_to(x + (i as f32 + 0.5) * step, y + h);
            }
            for i in 0..=down {
                b.move_to(x, y + (i as f32 + 0.5) * step);
                b.line_to(x + w, y + (i as f32 + 0.5) * step);
            }
        }
        "waves" => {
            for row in 0..down + 2 {
                b.move_to(x, y + row as f32 * step);
                for i in 0..=across {
                    b.rel_quad_to(step / 2.0, step * 0.55 * if i % 2 == 1 { 1.0 } else { -1.0 }, step, 0.0);
                }
            }
        }
        _ => return,
    }
    let thick = if kind == "stripes" { 0.3 } else { 0.08 };
    snapshot.append_stroke(&b.to_path(), &gsk::Stroke::new(step * thick), ink);
}

glib::wrapper! {
    /// A round sample of a colour and a pattern.
    pub struct Swatch(ObjectSubclass<imp::Swatch>) @extends gtk::Widget, @implements gtk::Accessible, gtk::Buildable, gtk::ConstraintTarget;
}

impl Swatch {
    fn new(colour: &str, kind: &str) -> Self {
        let swatch: Self = glib::Object::new();
        swatch.add_css_class("folder-front");
        swatch.imp().skin.replace((colour.into(), kind.into()));
        swatch
    }

    fn recolour(&self, colour: &str) {
        self.imp().skin.borrow_mut().0 = colour.into();
        self.queue_draw();
    }
}

mod imp {
    use super::*;

    const SIZE: f32 = 26.0;

    #[derive(Default)]
    pub struct Swatch {
        pub skin: RefCell<Skin>,
    }

    #[glib::object_subclass]
    impl ObjectSubclass for Swatch {
        const NAME: &'static str = "SeekSwatch";
        type Type = super::Swatch;
        type ParentType = gtk::Widget;
    }

    impl ObjectImpl for Swatch {}

    impl WidgetImpl for Swatch {
        fn measure(&self, _orientation: gtk::Orientation, _for_size: i32) -> (i32, i32, i32, i32) {
            (SIZE as i32, SIZE as i32, -1, -1)
        }

        fn snapshot(&self, snapshot: &gtk::Snapshot) {
            let skin = self.skin.borrow();
            let (ground, own) = (rgba(&skin.0), self.obj().color());
            let light = ground.is_none() && own.red() > 0.5;
            let all = graphene::Rect::new(0.0, 0.0, SIZE, SIZE);
            let round = gsk::RoundedRect::from_rect(all, SIZE / 2.0);
            let ink = |dark: f32, pale: f32| if light { gdk::RGBA::new(0.0, 0.0, 0.0, dark) } else { gdk::RGBA::new(1.0, 1.0, 1.0, pale) };
            snapshot.push_rounded_clip(&round);
            snapshot.append_color(&ground.unwrap_or(own), &all);
            pattern(snapshot, &skin.1, (0.0, 0.0, SIZE, SIZE), &ink(0.3, 0.45), 8.0);
            snapshot.pop();
            snapshot.append_border(&round, &[1.0; 4], &[ink(0.25, 0.25); 4]);
        }
    }
}

/// Colours over patterns; chosen(the skin) at each press.
pub fn picker(now: &Skin, chosen: impl Fn(Skin) + 'static) -> gtk::Box {
    let (have, chosen) = (Rc::new(RefCell::new(now.clone())), Rc::new(chosen));
    let samples: Vec<_> = PATTERNS.iter().map(|p| Swatch::new(&now.0, p.0)).collect();
    let all = plate::vbox("skin-picker", 10);
    for (title, names) in [("Colour", &COLOURS[..]), ("Pattern", &PATTERNS[..])] {
        all.append(&plate::label(title, "plate-group"));
        let (line, mut first) = (gtk::Box::builder().spacing(4).build(), None::<gtk::ToggleButton>);
        let colours = title == "Colour";
        for (i, (key, name)) in names.iter().enumerate() {
            let active = if colours { now.0 == *key } else { now.1 == *key };
            let b = gtk::ToggleButton::builder().active(active).tooltip_text(*name).css_classes(["skin-swatch"]).build();
            b.update_property(&[gtk::accessible::Property::Label(name)]);
            b.set_child(Some(&if colours { Swatch::new(key, "") } else { samples[i].clone() }));
            b.set_group(first.as_ref());
            first.get_or_insert(b.clone());
            let (have, chosen, samples) = (have.clone(), chosen.clone(), samples.clone());
            b.connect_toggled(move |b| {
                let mut now = have.borrow().clone();
                let one = if colours { &mut now.0 } else { &mut now.1 };
                if !b.is_active() || one == key {
                    return;
                }
                *one = key.to_string();
                if colours {
                    samples.iter().for_each(|s| s.recolour(key)); // the patterns are shown on it
                }
                have.replace(now.clone());
                chosen(now);
            });
            line.append(&b);
        }
        all.append(&line);
    }
    all
}
