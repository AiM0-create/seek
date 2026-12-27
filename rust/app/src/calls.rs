//! A video call's link: Seek's own calls are new, so it is offered to the computer's
//! other browser.

use gtk::{gdk, gio, glib, glib::clone, prelude::*};
use seek_core::calls::is_call;
use serde_json::json;
use std::rc::Rc;
use std::time::Duration;
use webkit::prelude::WebViewExt;

use crate::actions::later;
use crate::ask::ask_in;
use crate::tab::Tab;

const SOON: Duration = Duration::from_secs(20); // after a press or a key: a page that came by itself, as at start, hands nothing over
const OURS: [&str; 2] = ["seek.desktop", "io.github.seek.Browser.desktop"];

/// The computer's own browser; Seek being that, another one.
fn other_browser() -> Option<gio::AppInfo> {
    let kind = "x-scheme-handler/https";
    gio::AppInfo::default_for_type(kind, true).into_iter().chain(gio::AppInfo::all_for_type(kind)).find(|app| {
        let id = app.id().unwrap_or_default();
        let file = glib::KeyFile::new();
        let _ = file.load_from_data_dirs(format!("applications/{id}"), glib::KeyFileFlags::NONE);
        let kinds = file.string("Desktop Entry", "Categories").unwrap_or_default();
        !OURS.contains(&id.as_str()) && kinds.split(';').any(|k| k == "WebBrowser")
    })
}

fn name_of(app: &gio::AppInfo) -> String {
    let name = app.display_name();
    name.trim_end_matches(" Browser").trim_end_matches(" Web").to_string()
}

/// A page has come in `tab`. If it's a call, it goes to the other browser: asked the
/// first time, and in a private window every time.
pub fn came(tab: &Rc<Tab>) {
    let Some(w) = tab.window() else { return };
    let url = tab.url.get();
    let how = w.app.settings.borrow().values["calls"].clone();
    if how == "here" || !is_call(&url) || w.touched.get().is_none_or(|t| t.elapsed() > SOON) {
        return;
    }
    let Some(app) = other_browser() else { return };
    let private = tab.profile.private;
    if how == "away" && !private {
        return hand_over(tab, &app, &url);
    }
    let text = format!("Seek's own video calls are new, and may not work with this site yet.{}",
        if private { "" } else { " The next ones will open there by themselves. Settings, General changes that." });
    let there = format!("Open in {}", name_of(&app));
    let asker = tab;
    ask_in(tab, &format!("Open this call in {}?", name_of(&app)), Some(&text), "Stay Here", &there, false, clone!(#[weak] asker, move |yes| {
        if yes == Some(true) {
            if !private {
                w.app.set("calls", json!("away"));
            }
            hand_over(&asker, &app, &url);
        }
    }));
}

fn hand_over(tab: &Rc<Tab>, app: &gio::AppInfo, url: &str) {
    let Some(w) = tab.window() else { return };
    let with = gdk::Display::default().map(|d| d.app_launch_context());
    if app.launch_uris(&[url], with.as_ref()).is_err() {
        return w.toast(&format!("{} didn't open", name_of(app)));
    }
    w.toast(&format!("The call is in {}", name_of(app)));
    let url = url.to_string();
    // The page it was opened from again.
    later(clone!(#[weak] tab, move || {
        let (Some(view), Some(w)) = (tab.view(), tab.window()) else { return };
        if tab.url.get() != url {
            return;
        }
        if view.can_go_back() {
            view.go_back();
        } else if w.tabs.get().len() > 1 && !tab.pinned.get() {
            w.close_tab(&tab);
        }
    }));
}
