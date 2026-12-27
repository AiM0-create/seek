//! Choosing folders for downloads: a dialog with one for each site.

use adw::prelude::*;
use gtk::{gio, glib, glib::clone};
use seek_core::{address, folders, names};
use std::path::Path;
use std::rc::Rc;

use crate::app::App;
use crate::engine::host_of;
use crate::plate;
use crate::window::Window;

/// `then` the path once a folder is chosen.
pub fn choose(w: &Rc<Window>, title: &str, start: &Path, then: impl FnOnce(String) + 'static) {
    let dialog = gtk::FileDialog::builder().title(title).initial_folder(&gio::File::for_path(start)).build();
    dialog.select_folder(Some(&w.win), None::<&gio::Cancellable>, move |chosen| {
        if let Some(path) = chosen.ok().and_then(|f| f.path()) {
            then(path.to_string_lossy().into_owned());
        }
    });
}

pub fn set_site(app: &Rc<App>, host: &str, folder: Option<&str>) {
    let sites = folders::with_site(&app.settings.borrow().values, host, folder);
    app.set("downloads_sites", sites);
}

/// A folder for what is downloaded from `host`.
pub fn choose_for(w: &Rc<Window>, host: &str, then: impl FnOnce() + 'static) {
    let start = {
        let settings = w.app.settings.borrow();
        let of = folders::site_for(&settings.values, host);
        folders::rules(&settings.values).get(&of).map(Into::into)
    };
    let start = start.unwrap_or_else(|| w.app.downloads_folder());
    let shown = names::display(host);
    choose(w, &format!("Save downloads from {shown} in"), &start, clone!(#[weak] w, #[to_owned] host, move |path| {
        set_site(&w.app, &host, Some(&path));
        w.toast(&format!("Downloads from {shown} go in {}", folders::short(&path)));
        then();
    }));
}

/// Every site with a folder of its own.
pub fn manage(w: &Rc<Window>) {
    plate::load_css();
    let (page, all, rows) = (plate::vbox("plate", 0), plate::vbox("folders-card", 12), plate::vbox("plate-card", 0));
    page.append(&all);
    all.append(&plate::label("Download Folders", "plate-title"));
    all.append(&plate::words("What you download from these sites goes straight to its folder.", "plate-detail"));
    all.append(&rows);
    let site = gtk::Entry::builder().placeholder_text("A site, like github.com").hexpand(true).build();
    let add = clone!(#[weak] w, #[weak] rows, #[weak] site, move || {
        let url = address::parse(site.text().trim()).unwrap_or_default();
        let host = names::ascii_of(&host_of(&if url.contains("://") { url } else { format!("https://{url}") }));
        if host.is_empty() {
            return w.toast("Type a site first, like github.com");
        }
        choose_for(&w, &host, clone!(#[weak] w, move || {
            site.set_text("");
            fill(&w, &rows);
        }));
    });
    let foot = gtk::Box::new(gtk::Orientation::Horizontal, 8);
    foot.append(&site);
    foot.append(&plate::main_pill("Choose Folder…", add.clone()));
    site.connect_activate(move |_| add());
    all.append(&foot);
    fill(w, &rows);
    let d = adw::Dialog::builder().title("Download Folders").content_width(460).child(&page).build();
    d.present(Some(&w.win));
}

fn fill(w: &Rc<Window>, rows: &gtk::Box) {
    plate::empty(rows);
    let of = folders::rules(&w.app.settings.borrow().values);
    rows.set_visible(!of.is_empty());
    for (host, folder) in of {
        let change = clone!(#[weak] w, #[weak] rows, #[strong] host, move || {
            choose_for(&w, &host, clone!(#[weak] w, move || fill(&w, &rows)));
        });
        let forget = clone!(#[weak] w, #[weak] rows, #[strong] host, move || {
            set_site(&w.app, &host, None);
            glib::idle_add_local_once(clone!(#[weak] w, move || fill(&w, &rows)));
        });
        let shown = names::display(&host);
        let line = plate::Line::new(&shown, &folders::short(&folder)).end(&plate::pill("Change…", change));
        let tip = format!("Save downloads from {shown} as usual again");
        rows.append(&line.end(&plate::door("window-close-symbolic", &tip, forget)).row);
    }
}
