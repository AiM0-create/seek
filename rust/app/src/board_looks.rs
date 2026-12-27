//! How boards look: columns of cards, pictures that know their shape before they
//! are read, and a board's folder. The folder is after 21st.dev's Glassmorphism
//! Folder Cards, the cards after its Masonry Grid and Masonry Lightbox, in Seek's
//! colours.

use gtk::{gdk, glib, graphene, gsk, prelude::*, subclass::prelude::*, Align, Orientation};
use std::path::PathBuf;

use crate::motion;
use crate::skins::{self, Skin};

const COLUMN: i32 = 236; // the least a column is wide
const GAP: i32 = 16;

glib::wrapper! {
    /// Children in columns of one width, each under the shortest so far.
    pub struct Masonry(ObjectSubclass<imp::Masonry>) @extends gtk::Widget, @implements gtk::Accessible, gtk::Buildable, gtk::ConstraintTarget;
}

impl Masonry {
    pub fn new() -> Self {
        let all: Self = glib::Object::new();
        all.set_hexpand(true);
        all.set_valign(Align::Start);
        all
    }

    pub fn clear(&self) {
        clear(self.upcast_ref());
    }

    pub fn add(&self, child: &impl IsA<gtk::Widget>) {
        child.set_parent(self);
    }
}

fn clear(widget: &gtk::Widget) {
    while let Some(child) = widget.first_child() {
        child.unparent();
    }
}

glib::wrapper! {
    /// A picture's room, as tall as its shape asks before the picture is read.
    pub struct Shape(ObjectSubclass<imp::Shape>) @extends gtk::Widget, @implements gtk::Accessible, gtk::Buildable, gtk::ConstraintTarget;
}

impl Shape {
    /// `wide`: always that wide; 0, as wide as there is room.
    pub fn new(path: Option<PathBuf>, shape: f64, wide: i32) -> Self {
        let one: Self = glib::Object::new();
        one.set_overflow(gtk::Overflow::Hidden);
        one.add_css_class("board-picture");
        let own = one.imp();
        own.path.replace(path);
        own.shape.set(shape);
        own.wide.set(wide);
        own.picture.set_content_fit(gtk::ContentFit::Cover);
        own.picture.set_can_shrink(true);
        own.picture.set_parent(&one);
        one
    }

    pub fn path(&self) -> Option<PathBuf> {
        self.imp().path.borrow().clone()
    }

    pub fn paintable(&self) -> Option<gdk::Paintable> {
        self.imp().picture.paintable()
    }

    pub fn set_paintable(&self, picture: Option<&gdk::Paintable>) {
        self.imp().picture.set_paintable(picture);
    }

    /// Whether its picture is in memory.
    pub fn show(&self, on: bool) {
        let own = self.imp();
        let Some(path) = self.path().filter(|_| on != own.picture.paintable().is_some()) else { return };
        match on.then(|| gdk::Texture::from_filename(path)) {
            Some(Err(_)) => drop(own.path.take()),
            Some(Ok(picture)) => own.picture.set_paintable(Some(&picture)),
            None => own.picture.set_paintable(gdk::Paintable::NONE),
        }
    }
}

glib::wrapper! {
    /// A board's folder, its name on the front, in the skin chosen for it. Two pictures
    /// are inside, out of sight, and come up a little as `open` goes from 0 to 1. With
    /// Glass on, they show softly through the front, whatever its colour and pattern.
    pub struct Folder(ObjectSubclass<imp::Folder>) @extends gtk::Widget, @implements gtk::Accessible, gtk::Buildable, gtk::ConstraintTarget;
}

impl Folder {
    pub const PICTURE: f64 = imp::TALL as f64 / imp::WIDE as f64;

    /// `glass`: how strong the glass is, 0 to 1.
    pub fn new(shapes: Vec<Shape>, words: &gtk::Box, skin: &Skin, glass: f64) -> Self {
        let folder: Self = glib::Object::new();
        let own = folder.imp();
        own.glass.set(glass as f32);
        own.skin.replace(skin.clone());
        if skins::rgba(&skin.0).is_some() {
            words.add_css_class("on-colour");
        }
        own.back.add_css_class("folder-back");
        own.front.add_css_class("folder-front");
        for w in [&own.back, &own.front] {
            w.set_parent(&folder);
        }
        for s in &shapes {
            s.add_css_class("folder-picture");
            s.set_parent(&folder);
        }
        words.set_parent(&folder);
        own.inside.replace(shapes);
        own.words.replace(Some(words.clone()));
        folder
    }

    pub fn set_glass(&self, glass: f64) {
        self.imp().glass.set(glass as f32);
        self.queue_draw();
    }

    pub fn fan(&self, on: bool) {
        let folder = self.downgrade();
        let step = move |v: f64| if let Some(f) = folder.upgrade() {
            f.imp().open.set(v as f32);
            f.queue_allocate();
        };
        self.imp().moving.go(self, self.imp().open.get().into(), if on { 1.0 } else { 0.0 }, motion::GLIDE, step, || {});
    }
}

mod imp {
    use super::*;
    use std::cell::{Cell, RefCell};

    #[derive(Default)]
    pub struct Masonry;

    #[glib::object_subclass]
    impl ObjectSubclass for Masonry {
        const NAME: &'static str = "SeekMasonry";
        type Type = super::Masonry;
        type ParentType = gtk::Widget;
    }

    impl ObjectImpl for Masonry {
        fn dispose(&self) {
            clear(self.obj().upcast_ref());
        }
    }

    impl Masonry {
        /// Each child's x, y, width and height, and the height of it all.
        fn places(&self, width: i32) -> (Vec<(gtk::Widget, [i32; 4])>, i32) {
            let n = ((width + GAP) / (COLUMN + GAP)).max(1);
            let w = (width - GAP * (n - 1)) / n;
            let (mut ends, mut out) = (vec![0; n as usize], vec![]);
            let mut next = self.obj().first_child();
            while let Some(c) = next {
                let i = (0..ends.len()).min_by_key(|i| ends[*i]).unwrap_or(0);
                let h = c.measure(Orientation::Vertical, w).1;
                next = c.next_sibling();
                out.push((c, [i as i32 * (w + GAP), ends[i], w, h]));
                ends[i] += h + GAP;
            }
            (out, (ends.into_iter().max().unwrap_or(0) - GAP).max(0))
        }
    }

    impl WidgetImpl for Masonry {
        fn request_mode(&self) -> gtk::SizeRequestMode {
            gtk::SizeRequestMode::HeightForWidth
        }

        fn measure(&self, orientation: Orientation, for_size: i32) -> (i32, i32, i32, i32) {
            if orientation == Orientation::Horizontal {
                return (COLUMN, COLUMN * 4 + GAP * 3, -1, -1);
            }
            let h = self.places(if for_size > 0 { for_size } else { COLUMN }).1;
            (h, h, -1, -1)
        }

        fn size_allocate(&self, width: i32, _height: i32, _baseline: i32) {
            for (c, [x, y, w, h]) in self.places(width).0 {
                c.size_allocate(&gdk::Rectangle::new(x, y, w, h), -1);
            }
        }
    }

    #[derive(Default)]
    pub struct Shape {
        pub path: RefCell<Option<PathBuf>>,
        pub shape: Cell<f64>,
        pub wide: Cell<i32>,
        pub picture: gtk::Picture,
    }

    #[glib::object_subclass]
    impl ObjectSubclass for Shape {
        const NAME: &'static str = "SeekShape";
        type Type = super::Shape;
        type ParentType = gtk::Widget;
    }

    impl ObjectImpl for Shape {
        fn dispose(&self) {
            self.picture.unparent();
        }
    }

    impl WidgetImpl for Shape {
        fn request_mode(&self) -> gtk::SizeRequestMode {
            if self.wide.get() > 0 { gtk::SizeRequestMode::ConstantSize } else { gtk::SizeRequestMode::HeightForWidth }
        }

        fn measure(&self, orientation: Orientation, for_size: i32) -> (i32, i32, i32, i32) {
            let n = match self.wide.get() {
                0 if orientation == Orientation::Horizontal || for_size < 0 => 0,
                0 => (f64::from(for_size) * self.shape.get()).round() as i32,
                wide => wide,
            };
            (n, n, -1, -1)
        }

        fn size_allocate(&self, width: i32, height: i32, _baseline: i32) {
            self.picture.measure(Orientation::Horizontal, -1);
            self.picture.size_allocate(&gdk::Rectangle::new(0, 0, width, height), -1);
        }
    }

    const BODY: f32 = 216.0; // the folder
    const HEIGHT: f32 = 172.0;
    const FRONT: f32 = 126.0;
    const STEP: f32 = 21.0;
    const ROUND: f32 = 16.0;
    pub const WIDE: i32 = 112; // a picture inside
    pub const TALL: i32 = 84;
    const SOFT: f64 = 14.0; // how soft they are behind the glass
    const ROOM: f32 = 16.0; // round it, for the shadow and the turned pictures

    /// Its back and front are never drawn: they carry the colours (plate.css).
    #[derive(Default)]
    pub struct Folder {
        pub open: Cell<f32>,
        pub glass: Cell<f32>,
        pub skin: RefCell<Skin>,
        pub back: gtk::Box,
        pub front: gtk::Box,
        pub inside: RefCell<Vec<super::Shape>>,
        pub words: RefCell<Option<gtk::Box>>,
        pub moving: motion::Moving,
    }

    #[glib::object_subclass]
    impl ObjectSubclass for Folder {
        const NAME: &'static str = "SeekFolder";
        type Type = super::Folder;
        type ParentType = gtk::Widget;
    }

    impl ObjectImpl for Folder {
        fn dispose(&self) {
            clear(self.obj().upcast_ref());
        }
    }

    impl Folder {
        /// Where the folder is: x, y, and how wide.
        fn place(&self) -> (f32, f32, f32) {
            let all = self.obj().width() as f32;
            let wide = BODY.min(all);
            ((all - wide) / 2.0, ROOM, wide)
        }

        fn contents(&self, snapshot: &gtk::Snapshot) {
            for s in self.inside.borrow().iter().rev() {
                self.obj().snapshot_child(s, snapshot);
            }
        }
    }

    impl WidgetImpl for Folder {
        fn measure(&self, orientation: Orientation, _for_size: i32) -> (i32, i32, i32, i32) {
            if orientation == Orientation::Horizontal {
                return (0, BODY as i32, -1, -1);
            }
            let tall = (HEIGHT + 2.0 * ROOM) as i32;
            (tall, tall, -1, -1)
        }

        fn size_allocate(&self, _width: i32, _height: i32, _baseline: i32) {
            let ((x, y, wide), open) = (self.place(), self.open.get());
            let point = |x: f32, y: f32| graphene::Point::new(x, y);
            for w in [&self.back, &self.front] {
                w.measure(Orientation::Horizontal, -1);
                w.allocate(0, 0, -1, None);
            }
            let top = y + HEIGHT - FRONT + STEP;
            for (i, s) in self.inside.borrow().iter().enumerate() {
                let side = if i == 0 { 1.0 } else { -1.0 };
                let up = (30.0 + 6.0 * i as f32) * open;
                s.measure(Orientation::Horizontal, -1);
                let at = gsk::Transform::new()
                    .translate(&point(x + wide / 2.0 + side * wide * 0.17, top + TALL as f32 / 2.0 + 6.0 - up))
                    .rotate(side * (2.0 + 3.0 * open))
                    .translate(&point(-WIDE as f32 / 2.0, -TALL as f32 / 2.0));
                s.allocate(WIDE, TALL, -1, Some(at));
            }
            if let Some(words) = self.words.borrow().as_ref() {
                let w = wide.round() as i32 - 28;
                let tall = words.measure(Orientation::Vertical, w).1;
                words.allocate(w, tall, -1, Some(gsk::Transform::new().translate(&point(x + 14.0, y + HEIGHT - 11.0 - tall as f32))));
            }
        }

        fn snapshot(&self, snapshot: &gtk::Snapshot) {
            let ((x, y, wide), skin) = (self.place(), self.skin.borrow());
            let colour = skins::rgba(&skin.0);
            let ground = colour.unwrap_or_else(|| self.front.color());
            let behind = colour.map_or_else(|| self.back.color(), |c| skins::darker(&c));
            let white = |a: f32| gdk::RGBA::new(1.0, 1.0, 1.0, a);
            let black = |a: f32| gdk::RGBA::new(0.0, 0.0, 0.0, a);
            let pale = ground.red() > 0.8;
            let ink = if pale { black(0.07) } else { white(if colour.is_some() { 0.13 } else { 0.07 }) };
            let all = graphene::Rect::new(x, y, wide, HEIGHT);
            let (top, rule) = (y + HEIGHT - FRONT, gsk::FillRule::Winding);

            let body = gsk::RoundedRect::from_rect(graphene::Rect::new(x, y + STEP, wide, HEIGHT - STEP), ROUND);
            snapshot.append_outset_shadow(&body, &black(0.16), 0.0, 5.0, -3.0, 13.0);
            snapshot.push_fill(&outline(x, y, wide, HEIGHT, STEP + 1.0, false), rule);
            snapshot.append_color(&behind, &all);
            snapshot.pop();
            self.contents(snapshot);

            let front = outline(x, top, wide, FRONT, STEP, true);
            snapshot.push_fill(&front, rule);
            let glass = self.glass.get();
            if glass > 0.0 {
                snapshot.append_color(&behind, &all);
                snapshot.push_blur(SOFT);
                snapshot.append_color(&behind, &all);
                self.contents(snapshot);
                snapshot.pop();
            }
            let tints = [(0.0, 0.6 - 0.5 * glass), (0.42, 0.8 - 0.4 * glass), (0.7, 0.94 - 0.2 * glass), (1.0, 0.97 - 0.1 * glass)];
            let stops = tints.map(|(at, tint)| {
                gsk::ColorStop::new(at, gdk::RGBA::new(ground.red(), ground.green(), ground.blue(), if glass > 0.0 { tint } else { 1.0 }))
            });
            let point = |y: f32| graphene::Point::new(x, y);
            snapshot.append_linear_gradient(&graphene::Rect::new(x, top, wide, FRONT), &point(top), &point(top + FRONT), &stops);
            skins::pattern(snapshot, &skin.1, (x, top, wide, FRONT), &ink, 16.0);
            snapshot.pop();
            snapshot.append_stroke(&front, &gsk::Stroke::new(1.0), &white(if pale { 0.8 } else { 0.2 }));
            if let Some(words) = self.words.borrow().as_ref() {
                self.obj().snapshot_child(words, snapshot);
            }
        }
    }

    /// A folder's side: its tab on the left or the right, `step` high.
    fn outline(x: f32, y: f32, w: f32, h: f32, step: f32, left: bool) -> gsk::Path {
        let (b, r) = (gsk::PathBuilder::new(), ROUND);
        let across = |px: f32| x + if left { px } else { w - px };
        let line = |px: f32, py: f32| b.line_to(across(px), y + py);
        let corner = |px: f32, py: f32, qx: f32, qy: f32| b.conic_to(across(px), y + py, across(qx), y + qy, std::f32::consts::FRAC_1_SQRT_2);
        let (a, z) = (w * 0.36, w * 0.48); // where the tab starts down, and is down
        b.move_to(across(0.0), y + r);
        corner(0.0, 0.0, r, 0.0);
        line(a, 0.0);
        b.cubic_to(across((a + z) / 2.0), y, across((a + z) / 2.0), y + step, across(z), y + step);
        line(w - r, step);
        corner(w, step, w, step + r);
        line(w, h - r);
        corner(w, h, w - r, h);
        line(r, h);
        corner(0.0, h, 0.0, h - r);
        b.close();
        b.to_path()
    }
}

/// A small square for a list: a picture, else the first letter of `name`. The box is
/// where an icon may take the letter's place.
pub fn thumb(name: &str, path: Option<PathBuf>) -> (gtk::Widget, Option<gtk::CenterBox>) {
    if path.is_some() {
        let s = Shape::new(path, 1.0, 32);
        s.set_halign(Align::Center);
        s.set_valign(Align::Center);
        s.add_css_class("board-thumb");
        s.show(true);
        return (s.upcast(), None);
    }
    let holder = gtk::CenterBox::builder().width_request(32).height_request(32).valign(Align::Center).css_classes(["board-thumb"]).build();
    let first = name.trim().chars().next().unwrap_or('·').to_uppercase().to_string();
    holder.set_center_widget(Some(&gtk::Label::new(Some(&first))));
    (holder.clone().upcast(), Some(holder))
}
