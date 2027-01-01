//! The list of keyboard shortcuts (Ctrl+?). What each does is in keys.rs.

use adw::prelude::*;
use gtk::{Align, Orientation};

type Group = (&'static str, &'static [(&'static str, &'static str)]);

/// (what it does, "keys / other keys"), in two columns.
const SHORTCUTS: [&[Group]; 2] = [
    &[
        ("Tabs", &[
            ("New tab", "Ctrl T"), ("Close tab", "Ctrl W"), ("Reopen closed tab", "Ctrl Shift T"), ("Find an open tab", "Ctrl K"),
            ("Back to the last used tab, or hold for all", "Ctrl Tab"), ("Next / previous tab", "Ctrl PgDn / Ctrl PgUp"),
            ("Open a page beside this one", "Ctrl Alt N"), ("Go to tab 1–8, last", "Ctrl 1–8 / Ctrl 9"),
            ("Move tab", "Ctrl Shift PgUp / PgDn"), ("Pin or unpin", "Ctrl D"), ("Put in a new group", "Ctrl Alt G"),
            ("Group tabs by site", "Ctrl Alt S"), ("Hide or show the tabs", "Ctrl S"),
        ]),
        ("Links", &[
            ("Peek at it", "Shift click"), ("Open in the background", "Ctrl click / Middle click"), ("Open in front", "Ctrl Shift click"),
            ("Open beside this page", "Alt click"), ("From the address field", "Alt Enter / Ctrl Enter"),
        ]),
        ("Windows", &[
            ("New window", "Ctrl N"), ("New private window", "Ctrl Shift N"), ("Full screen", "F11"), ("Quit", "Ctrl Q"),
        ]),
    ],
    &[
        ("Getting around", &[
            ("Address field", "Ctrl L"), ("Back / forward", "Alt ← / Alt →"), ("Reload", "Ctrl R / F5"),
            ("Copy the address", "Ctrl Shift C"), ("Copy it without trackers", "Ctrl Alt C"), ("Bookmark this page", "Ctrl Shift D"),
            ("Save it to a board", "Ctrl Shift S"),
        ]),
        ("On the page", &[
            ("Find", "Ctrl F"), ("Next / previous match", "Ctrl G / Ctrl Shift G"), ("Ask a model about it", "Ctrl Shift A"),
            ("Collect its lists and tables", "Ctrl Shift X"),
            ("Zoom in / out / 100%", "Ctrl + / Ctrl − / Ctrl 0"), ("Reading mode", "Ctrl Shift R"), ("Translate the page", "Ctrl Shift Y"), ("Hide elements", "Ctrl Shift H"),
            ("Darken this site, or not", "Ctrl Shift L"), ("Float the video", "Ctrl Shift P"), ("Site information", "Ctrl I"),
            ("Print", "Ctrl P"), ("Web inspector", "F12"),
        ]),
        ("Spaces", &[
            ("Go to space 1 … 9", "Ctrl Alt 1…9"), ("Next / previous", "Ctrl Alt K / Ctrl Alt J"),
        ]),
        ("Seek", &[
            ("History", "Ctrl H"), ("Downloads", "Ctrl J"), ("Bookmarks", "Ctrl Shift O"), ("Bookmarks bar", "Ctrl Shift B"),
            ("Boards", "Ctrl Shift E"), ("Settings", "Ctrl ,"), ("This list", "Ctrl ?"),
        ]),
    ],
];

/// "Ctrl G / Ctrl Shift G" as keycaps, with a slash between the two.
pub fn caps(keys: &str) -> gtk::Box {
    let all = gtk::Box::builder().spacing(3).valign(Align::Center).build();
    for key in keys.split_whitespace() {
        all.append(&gtk::Label::builder().label(key).css_classes([if key == "/" { "shortcuts-or" } else { "keycap" }]).build());
    }
    all
}

pub fn show(window: &adw::ApplicationWindow) {
    let page = gtk::Box::builder().spacing(16).homogeneous(true).css_classes(["shortcuts"]).build();
    for groups in SHORTCUTS {
        let column = gtk::Box::new(Orientation::Vertical, 16);
        for (title, rows) in groups {
            let group = gtk::Box::new(Orientation::Vertical, 6);
            group.append(&gtk::Label::builder().label(*title).xalign(0.0).css_classes(["shortcuts-title"]).build());
            let card = gtk::Box::builder().orientation(Orientation::Vertical).css_classes(["shortcuts-card"]).build();
            for (what, keys) in *rows {
                let row = gtk::Box::new(Orientation::Horizontal, 12);
                row.append(&gtk::Label::builder().label(*what).xalign(0.0).hexpand(true).build());
                row.append(&caps(keys));
                card.append(&row);
            }
            group.append(&card);
            column.append(&group);
        }
        page.append(&column);
    }
    let scroller = gtk::ScrolledWindow::builder().hscrollbar_policy(gtk::PolicyType::Never).propagate_natural_height(true).child(&page).build();
    let view = adw::ToolbarView::builder().content(&scroller).build();
    view.add_top_bar(&adw::HeaderBar::new());
    let d = adw::Dialog::builder().title("Keyboard Shortcuts").child(&view).content_width(780).build();
    if window.has_css_class("dark") {
        d.add_css_class("dark");
    }
    d.present(Some(window));
}
