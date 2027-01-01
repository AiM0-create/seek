//! What's new, shown once after an update.

use adw::prelude::*;
use gtk::{glib, glib::clone, Align};
use std::rc::Rc;

use crate::app::App;
use crate::plate;
use crate::update::version;

/// (version, what is new in it)
const NEWS: &[(&str, &[(&str, &str)])] = &[("0.4", &[
    ("Quicker pages", "Pages come up sooner: the ad blocker and the fonts take far less of their time."),
    ("Translate", "Pages in another language, translated on this computer. The address bar offers it, or Ctrl+Shift+Y."),
    ("Small players", "Float has buttons on the picture now, and songs and podcasts get a small music player."),
    ("Room for the page", "Ctrl+S folds the tabs to icons. Hide the address bar, and its buttons stay with the tabs."),
]), ("0.3", &[
    ("Lighter", "Seek itself is written in Rust now, and needs less memory and less of the processor."),
    ("Collect Data", "Turns the products, results or table on a page into a spreadsheet, over as many pages as you like. Ctrl+Shift+X, or the page's menu."),
    ("The same as before", "Your tabs, bookmarks, boards, passwords and settings are where you left them."),
])];

fn now() -> Option<&'static [(&'static str, &'static str)]> {
    NEWS.iter().find(|n| version().starts_with(n.0)).map(|n| n.1)
}

pub fn show(window: &adw::ApplicationWindow) {
    plate::load_css();
    let all = plate::vbox("news", 16);
    all.append(&plate::label("What's new in Seek", "plate-heading"));
    for (title, text) in now().into_iter().flatten() {
        let item = plate::vbox("", 2);
        item.append(&plate::label(title, "plate-title"));
        item.append(&plate::words(text, "plate-detail"));
        all.append(&item);
    }
    let d = adw::Dialog::builder().title("What's new").content_width(420).child(&all).build();
    let ok = plate::main_pill("Continue", clone!(#[weak] d, move || { d.close(); }));
    ok.set_halign(Align::End);
    all.append(&ok);
    d.set_default_widget(Some(&ok));
    if window.has_css_class("dark") {
        d.add_css_class("dark");
    }
    d.present(Some(window));
}

/// Whether this is the first start since an update. Said once.
pub fn due(app: &Rc<App>) -> bool {
    let first = app.settings.borrow().first_run;
    if app.text("seen_version") == version() {
        return false;
    }
    app.set("seen_version", version().into());
    !first && now().is_some()
}
