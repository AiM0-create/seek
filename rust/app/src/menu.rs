//! A menu whose items do something: the main one, a page's Clear.

use gtk::{glib, glib::clone, prelude::*};

pub struct Menu {
    pub popover: gtk::Popover,
    all: gtk::Box,
}

impl Menu {
    pub fn new() -> Self {
        let menu = Self { popover: gtk::Popover::new(), all: gtk::Box::new(gtk::Orientation::Vertical, 2) };
        menu.all.add_css_class("menu-box");
        // A long menu scrolls on a small screen, its last items within reach.
        let screens = gtk::gdk::Display::default().map(|d| d.monitors());
        let heights = screens.iter().flat_map(|m| m.iter::<gtk::gdk::Monitor>()).flatten().map(|m| m.geometry().height());
        let room = heights.min().unwrap_or(800) - 120;
        let scroller = gtk::ScrolledWindow::builder().child(&menu.all).hscrollbar_policy(gtk::PolicyType::Never).propagate_natural_height(true);
        menu.popover.set_child(Some(&scroller.propagate_natural_width(true).max_content_height(room.max(300)).build()));
        menu
    }

    pub fn empty(&self) {
        while let Some(item) = self.all.first_child() {
            self.all.remove(&item);
        }
    }

    pub fn item(&self, label: &str, key: &str, act: impl Fn() + 'static) {
        let row = gtk::Box::new(gtk::Orientation::Horizontal, 16);
        row.append(&gtk::Label::builder().label(label).xalign(0.0).hexpand(true).build());
        if !key.is_empty() {
            row.append(&gtk::Label::builder().label(key).xalign(1.0).css_classes(["dim"]).build());
        }
        let b = gtk::Button::builder().child(&row).css_classes(["flat", "menu-item"]).build();
        let popover = &self.popover;
        b.connect_clicked(clone!(#[weak] popover, move |_| {
            popover.popdown();
            act();
        }));
        self.all.append(&b);
    }

    pub fn line(&self) {
        self.all.append(&gtk::Separator::new(gtk::Orientation::Horizontal));
    }
}
