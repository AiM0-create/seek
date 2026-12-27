//! The first run: what Seek is, bringing things over, how it looks, and opening links
//! from other apps. Any of it can be skipped, and all of it is in Settings too.

use adw::prelude::*;
use gtk::{gdk, glib, glib::clone, Align};
use std::cell::Cell;
use std::rc::Rc;

use crate::field::Mode;
use crate::import_page::Panel;
use crate::motion;
use crate::pages::{Here, Page};
use crate::plate;
use crate::settings_page::some_rows;
use crate::shortcuts::caps;

const KEYS: [(&str, &str); 5] = [
    ("Go anywhere, or search", "Ctrl L"), ("New tab", "Ctrl T"), ("Find an open tab", "Ctrl K"), ("Fold the tabs away", "Ctrl S"),
    ("Every shortcut", "Ctrl ?"),
];
const STEPS: usize = 4;
const BRING: usize = 1;

struct Welcome {
    here: Here,
    at: Cell<usize>,
    stack: gtk::Stack,
    panel: Rc<Panel>,
    back: gtk::Button,
    next: gtk::Button,
    skip: gtk::Button,
    dots: Vec<gtk::Box>,
}

pub fn make(here: Here) -> Page {
    let mut own = vec![];
    let mut rows = |all: &gtk::Box, titles: &[&str]| {
        let (kept, card) = some_rows(&here, titles);
        all.append(&card);
        own.push(kept);
    };
    let what = step("Seek", "A small, quiet browser. Your tabs are in a column at the side, ads and trackers are blocked with the lists Brave \
                             uses, and your history stays on this computer.\n\nTo search or go to a site, type in the bar at the top, or press \
                             Ctrl+L.");
    let logo = include_bytes!("../../../data/icons/hicolor/scalable/apps/io.github.seek.Browser.svg");
    if let Ok(picture) = gdk::Texture::from_bytes(&glib::Bytes::from_static(logo)) {
        what.prepend(&gtk::Image::builder().paintable(&picture).pixel_size(88).halign(Align::Start).build());
    }
    let bring = step("Bring things over", "Your bookmarks, history and passwords, from the browser you use now.");
    let panel = Panel::new(&here);
    bring.append(&panel.root);
    let look = step("How it looks", "All of this is in Settings, whenever you change your mind.");
    rows(&look, &["Theme", "Tab position"]);
    let links = step("Links from other apps", "And a few keys worth knowing.");
    rows(&links, &["Default browser"]);
    let card = plate::vbox("plate-card", 0);
    for (what, keys) in KEYS {
        let row = gtk::Box::builder().spacing(12).css_classes(["plate-line", "shortcuts"]).build();
        let what = plate::label(what, "plate-title");
        what.set_hexpand(true);
        row.append(&what);
        row.append(&caps(keys));
        card.append(&row);
    }
    links.append(&card);

    let stack = gtk::Stack::builder().vexpand(true).transition_type(gtk::StackTransitionType::SlideLeftRight);
    let stack = stack.transition_duration(if motion::reduced() { 0 } else { 260 }).build();
    for (i, step) in [&what, &bring, &look, &links].into_iter().enumerate() {
        step.set_valign(Align::Center);
        stack.add_named(&plate::column(step, 520), Some(&i.to_string()));
    }
    let dots: Vec<_> = (0..STEPS).map(|_| gtk::Box::builder().valign(Align::Center).css_classes(["dot"]).build()).collect();
    let page = Rc::new_cyclic(|page: &std::rc::Weak<Welcome>| {
        let act = |act: fn(&Rc<Welcome>)| clone!(#[strong] page, move || if let Some(page) = page.upgrade() { act(&page) });
        Welcome {
            here: here.clone(),
            at: Cell::new(0),
            stack: stack.clone(),
            panel,
            back: plate::pill("Back", act(|p| p.go(p.at.get().saturating_sub(1)))),
            next: plate::main_pill("Continue", act(|p| p.go(p.at.get() + 1))),
            skip: plate::pill("Skip", act(|p| p.finish())),
            dots,
        }
    });
    let told = Rc::downgrade(&page);
    page.panel.when_brought.set(Some(Rc::new(move || if let Some(page) = told.upgrade() { page.go(page.at.get()) })));
    let foot = gtk::CenterBox::builder().css_classes(["welcome-foot"]).build();
    let middle = gtk::Box::builder().spacing(6).valign(Align::Center).build();
    page.dots.iter().for_each(|d| middle.append(d));
    let ends = gtk::Box::builder().spacing(8).build();
    ends.append(&page.skip);
    ends.append(&page.next);
    foot.set_start_widget(Some(&page.back));
    foot.set_center_widget(Some(&middle));
    foot.set_end_widget(Some(&ends));
    let all = plate::vbox("", 0);
    all.append(&stack);
    all.append(&adw::Clamp::builder().maximum_size(520).child(&foot).build());
    page.go(0);
    Page::whole(&here, Rc::new((page, own)), &all)
}

fn step(title: &str, text: &str) -> gtk::Box {
    let (all, words) = (plate::vbox("plate-column", 18), plate::vbox("", 6));
    words.append(&plate::label(title, "plate-heading"));
    words.append(&plate::words(text, "welcome-text"));
    all.append(&words);
    all
}

impl Welcome {
    fn go(self: &Rc<Self>, i: usize) {
        if i >= STEPS {
            return self.finish();
        }
        self.at.set(i);
        self.stack.set_visible_child_name(&i.to_string());
        self.back.set_sensitive(i > 0);
        let last = i == STEPS - 1;
        // One button in front: going on brings nothing over, and says so.
        let not_now = i == BRING && self.panel.any() && !self.panel.brought();
        self.next.set_label(if not_now { "Not Now" } else if last { "Start Browsing" } else { "Continue" });
        if not_now { self.next.remove_css_class("main") } else { self.next.add_css_class("main") }
        self.skip.set_visible(!last && !not_now);
        for (n, dot) in self.dots.iter().enumerate() {
            if n == i { dot.add_css_class("on") } else { dot.remove_css_class("on") }
        }
    }

    fn finish(&self) {
        self.here.soon(|w, tab| {
            w.close_for_good(tab);
            if w.active().is_none() {
                w.field.open(Mode::New);
            }
        });
    }
}
