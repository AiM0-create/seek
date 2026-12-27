//! When a site asks for something: your place, the camera, a notification. The
//! answers last for the session.

use gtk::glib::{self, clone};
use seek_core::names::display;
use std::collections::BTreeMap;
use std::rc::Rc;
use webkit::prelude::*;

use crate::ask::ask;
use crate::engine::host_of;
use crate::held::Held;
use crate::tab::Tab;
use crate::window::Window;

pub const KINDS: [(&str, &str); 4] =
    [("camera", "Camera"), ("microphone", "Microphone"), ("location", "Location"), ("notifications", "Notifications")];

/// (site, one of KINDS): whether it may.
#[derive(Default)]
pub struct Permissions(Held<BTreeMap<(String, &'static str), bool>>);

impl Permissions {
    /// The one answer to all of `kinds`, if every one has the same.
    fn answer(&self, host: &str, kinds: &[&'static str]) -> Option<bool> {
        let all = self.0.get();
        let said: Vec<_> = kinds.iter().map(|k| all.get(&(host.to_string(), *k)).copied()).collect();
        let first = *said.first()?;
        first.filter(|_| said.iter().all(|s| *s == first))
    }

    fn set(&self, host: &str, kind: &'static str, may: bool) {
        self.0.update(|all| all.insert((host.into(), kind), may));
    }

    pub fn forget(&self, host: &str, kind: &'static str) {
        self.0.update(|all| all.remove(&(host.into(), kind)));
    }

    /// (kind, its name, whether it may), in the order of KINDS.
    pub fn of(&self, host: &str) -> Vec<(&'static str, &'static str, bool)> {
        let all = self.0.get();
        KINDS.iter().filter_map(|(kind, name)| Some((*kind, *name, *all.get(&(host.to_string(), *kind))?))).collect()
    }
}

/// What the site wants to do, and what the answer is remembered as.
fn wanted(request: &webkit::PermissionRequest) -> Option<(&'static str, Vec<&'static str>)> {
    if let Some(media) = request.downcast_ref::<webkit::UserMediaPermissionRequest>() {
        if webkit::functions::user_media_permission_is_for_display_device(media) {
            return Some(("see your screen", vec![])); // asked every time
        }
        return Some(match (media.is_for_audio_device(), media.is_for_video_device()) {
            (true, false) => ("use your microphone", vec!["microphone"]),
            (false, true) => ("use your camera", vec!["camera"]),
            _ => ("use your camera or microphone", vec!["camera", "microphone"]),
        });
    }
    if request.is::<webkit::GeolocationPermissionRequest>() {
        Some(("know your location", vec!["location"]))
    } else if request.is::<webkit::NotificationPermissionRequest>() {
        Some(("show notifications", vec!["notifications"]))
    } else if request.is::<webkit::ClipboardPermissionRequest>() {
        Some(("read your clipboard", vec![]))
    } else {
        None
    }
}

/// The page in `tab` asks for something: answered once, now or when somebody has.
pub fn asked(w: &Rc<Window>, tab: &Rc<Tab>, request: &webkit::PermissionRequest) {
    let Some((what, mut kinds)) = wanted(request) else {
        // Games and films; harmless, and expected.
        let fine = request.is::<webkit::PointerLockPermissionRequest>() || request.is::<webkit::MediaKeySystemPermissionRequest>();
        return if fine { request.allow() } else { request.deny() };
    };
    // The page that is there, not one on its way: a page can start for another
    // site and ask in its name.
    let host = host_of(&tab.here.get());
    if host.is_empty() {
        kinds.clear(); // nobody to remember it for
    }
    match w.app.permissions.answer(&host, &kinds) {
        Some(true) => return request.allow(),
        Some(false) => return request.deny(),
        None => {}
    }
    let who = if host.is_empty() { "This page".into() } else { display(&host) };
    let number = tab.dialogs.get().iter().map(|d| d.0 + 1).max().unwrap_or(0);
    let answered = clone!(#[weak] w, #[weak] tab, #[strong] request, #[upgrade_or_else] || (), move |yes: Option<bool>| {
        tab.dialogs.update(|all| all.retain(|d| d.0 != number));
        // Escape, or the tab going, is no answer: denied this time, not remembered.
        if let Some(yes) = yes {
            kinds.iter().for_each(|kind| w.app.permissions.set(&host, kind, yes));
        }
        if yes == Some(true) { request.allow() } else { request.deny() }
    });
    let d = ask(&w.win, &format!("{who} wants to {what}"), None, "Don't Allow", "Allow", false, answered);
    tab.dialogs.update(|all| all.push((number, d)));
}

impl Tab {
    /// Its page goes: what it asked goes too.
    pub fn close_dialogs(&self) {
        for (_, d) in self.dialogs.take() {
            adw::prelude::AdwDialogExt::force_close(&d);
        }
    }
}
