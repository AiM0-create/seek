//! The little window: a link from another app, in a window of its own, with one tab
//! and no column. What would be another tab opens in the main window; Keep moves its
//! page, as it is, there.

use adw::prelude::*;
use gtk::{glib, glib::clone, Align};
use serde_json::json;
use std::rc::Rc;

use crate::app::App;
use crate::dots;
use crate::window::Window;

const SIZE: (i32, i32) = (900, 640);
const LEAST: (i32, i32) = (420, 320);

impl App {
    pub fn little_window(self: &Rc<Self>, url: &str) -> Rc<Window> {
        // Signed in as the space last used.
        let profile = self.main_windows(false).last().map_or_else(|| self.profile_of_first(), |w| w.profile.get());
        let w = self.add_window(&profile, "", true);
        w.win.add_css_class("little");
        w.win.set_size_request(LEAST.0, LEAST.1);
        let size = |i: usize| self.settings.borrow().values["little_size"][i].as_i64().filter(|n| (1..10000).contains(n)).map(|n| n as i32);
        let (width, height) = size(0).zip(size(1)).unwrap_or(SIZE);
        w.win.set_default_size(width, height);
        let keep = gtk::Button::builder().label("Keep in Seek").valign(Align::Center).css_classes(["keep"]);
        let keep = keep.tooltip_text("Move this page to the main window (Ctrl+Enter)").build();
        keep.connect_clicked(clone!(#[weak] w, move |_| w.keep()));
        let controls = gtk::WindowControls::builder().side(gtk::PackType::End).valign(Align::Center).build();
        w.bar.row.append(&keep);
        w.bar.row.append(&controls);
        dots::watch(&controls, &w.bar.root);
        w.fold(true);
        w.bar.tabs.set_visible(false); // it has none
        let tab = w.add(&json!({"url": url, "title": "", "pinned": false}), None);
        w.refresh_rows(false);
        w.select(&tab);
        w
    }
}

impl Window {
    /// Its page, as it is, into the main window.
    pub fn keep(self: &Rc<Self>) {
        let Some(tab) = self.active().filter(|_| self.little) else { return };
        self.extras.peek.close(false);
        let main = self.app.main_window(Some(&self.profile.get()));
        self.take_out(&tab); // empty now, it closes
        main.adopt_tab(&tab, None);
        main.win.present();
    }

    /// Its size, for the next one.
    pub fn keep_size(&self) {
        let (width, height) = (self.win.width(), self.win.height());
        if self.little && width >= LEAST.0 && height >= LEAST.1 && !self.win.is_maximized() && !self.win.is_fullscreen() {
            self.app.set("little_size", json!([width, height]));
        }
    }
}
