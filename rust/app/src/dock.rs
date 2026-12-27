//! Ubuntu's dock, and Dash to Dock: where it is and how high, when it hides and
//! comes out over the windows. Tabs on the same edge step clear of it.

use gtk::{gdk, gio, prelude::*};
use std::cell::{Cell, OnceCell};

const ROUND: i32 = 28; // what is round its icons, and a little room

fn settings(schema: &str) -> Option<gio::Settings> {
    gio::SettingsSchemaSource::default()?.lookup(schema, true)?;
    Some(gio::Settings::new(schema))
}

fn running() -> bool {
    let Some(shell) = settings("org.gnome.shell") else { return false };
    let has = |key: &str, name: &str| shell.strv(key).iter().any(|e| e.contains(name));
    let ours = std::env::var("XDG_CURRENT_DESKTOP").is_ok_and(|d| d.to_lowercase().contains("ubuntu"));
    has("enabled-extensions", "dash-to-dock@") || has("enabled-extensions", "ubuntu-dock@") || ours && !has("disabled-extensions", "ubuntu-dock@")
}

/// How far a hiding dock comes in over a window from `side`; 0: none does.
pub fn reach(side: &str) -> i32 {
    match settings("org.gnome.shell.extensions.dash-to-dock") {
        Some(s) if !s.boolean("dock-fixed") && s.string("dock-position").to_lowercase() == side && running() => s.int("dash-max-icon-size") + ROUND,
        _ => 0,
    }
}

/// Moves a widget in from its edge, over the page: nothing is laid out anew.
pub struct Lift {
    widget: gtk::Widget,
    pub by: Cell<i32>,
    css: OnceCell<gtk::CssProvider>,
}

impl Lift {
    pub fn new(widget: &impl IsA<gtk::Widget>) -> Self {
        Self { widget: widget.clone().upcast(), by: Cell::new(0), css: OnceCell::new() }
    }

    pub fn to(&self, side: &str, by: i32) {
        if self.by.replace(by) == by {
            return;
        }
        if by == 0 {
            return self.widget.remove_css_class("lifted");
        }
        let css = self.css.get_or_init(|| {
            let css = gtk::CssProvider::new();
            if let Some(display) = gdk::Display::default() {
                gtk::style_context_add_provider_for_display(&display, &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION + 2);
            }
            css
        });
        let (x, y) = match side {
            "left" => (by, 0),
            "right" => (-by, 0),
            "top" => (0, by),
            _ => (0, -by),
        };
        css.load_from_string(&format!(".column.lifted {{ transform: translate({x}px, {y}px); }}"));
        self.widget.add_css_class("lifted");
    }
}
