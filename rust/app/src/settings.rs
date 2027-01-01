//! Settings at work: what each does when it changes, and what is kept for sites.

use gtk::{glib, glib::clone};
use seek_core::archive::{self, Closed};
use seek_core::storage::{self, Zoom};
use serde_json::{json, Value};
use std::rc::Rc;

use crate::app::App;
use crate::ask::ask;
use crate::engine::host_of;
use crate::page::run;
use crate::tab::now;
use crate::profile::Profile;
use crate::tab::Tab;
use crate::window::Window;
use crate::{ease, glass};

impl App {
    pub fn read(&self, name: &str) -> Option<Value> {
        self.store.borrow().read(&self.folders.data.join(name))
    }

    /// `keep`: with the copy from before, to go back to if this one breaks.
    pub fn write(&self, name: &str, value: Value, keep: bool) {
        self.store.borrow_mut().write(&self.folders.data.join(name), value, keep);
    }

    pub fn is_on(&self, key: &str) -> bool {
        self.settings.borrow().values.get(key) == Some(&json!(true))
    }

    pub fn text(&self, key: &str) -> String {
        self.settings.borrow().values.get(key).and_then(|v| v.as_str()).unwrap_or("").into()
    }

    pub fn set(self: &Rc<Self>, key: &str, value: Value) {
        let all = {
            let mut settings = self.settings.borrow_mut();
            settings.values.insert(key.into(), value);
            Value::Object(settings.values.clone())
        };
        self.store.borrow_mut().write(&self.folders.config.join("settings.json"), all, true);
        self.setting_came(key);
        self.tell_sync(key);
        if key == "camera" {
            self.ask_restart(if self.is_on(key) { "The camera is switched on" } else { "The camera is switched off" });
        }
    }

    /// What a setting does, now.
    pub fn setting_came(self: &Rc<Self>, key: &str) {
        let on = self.is_on(key);
        match key {
            "theme" => adw::StyleManager::default().set_color_scheme(match self.text(key).as_str() {
                "light" => adw::ColorScheme::ForceLight,
                "dark" => adw::ColorScheme::ForceDark,
                _ => adw::ColorScheme::Default,
            }),
            "show_address" => self.windows.get().iter().filter(|w| !gtk::prelude::WidgetExt::has_css_class(&w.card, "bare")).for_each(|w| w.show_bar()),
            "translate_offer" | "translate_to" | "translate_never" => self.windows.get().iter().for_each(|w| w.bar.show(w.active().as_ref())),
            "smooth_wheel" => self.engine.smooth(on),
            "smallest_text" => self.engine.smallest(self.number(key) as u32),
            "block_third_party_cookies" => {
                self.profiles.get().values().chain(self.private.get().iter()).for_each(|p| p.apply_cookies());
            }
            "bookmarks_bar" => {
                // A page in full screen gets it back afterwards.
                self.windows.get().iter().filter(|w| !gtk::prelude::WidgetExt::has_css_class(&w.card, "bare")).for_each(|w| w.show_marks(on));
            }
            "fold_to_icons" => self.windows.get().iter().filter(|w| w.folded.get() && !w.little && !gtk::prelude::WidgetExt::has_css_class(&w.card, "bare")).for_each(|w| w.fold(true)),
            "sidebar_side" => self.windows.get().iter().for_each(|w| w.set_column_side(&self.text(key))),
            "darken_pages" | "darken_sites" => self.dusk.refresh(self),
            "glass" | "glass_strength" | "glass_texture" => glass::show(self),
            "block_ads" => {
                self.engine.content.block_ads.set(on);
                self.shield.tell_pages(on);
            }
            "underline_links" => self.show_hidden(None),
            "strong_contrast" => ease::strong_contrast(on),
            "less_motion" => ease::less_motion(on),
            "colour_help" => ease::colours(&self.text(key)),
            _ => {}
        }
    }

    fn is_downloading(&self) -> bool {
        self.downloads.items.get().iter().any(|i| i.state() == seek_core::downloads::State::Underway)
    }

    /// Something open now wouldn't come back.
    pub fn loses_by_restart(&self) -> bool {
        self.is_downloading() || !self.main_windows(true).is_empty()
    }

    /// For a setting that counts from the next start.
    pub fn ask_restart(self: &Rc<Self>, title: &str) {
        let Some(w) = self.front() else { return };
        let mut text = "It counts once Seek has started again. Your tabs come back.".to_string();
        if !self.main_windows(true).is_empty() {
            text += " Private windows close for good.";
        }
        if self.is_downloading() {
            text += " The downloads under way stop.";
        }
        let app = self;
        ask(&w.win, title, Some(&text), "Later", "Restart Now", false, clone!(#[weak] app, move |yes| if yes == Some(true) {
            app.again.set(true);
            app.quit();
        }));
    }

    // -- forgetting ---------------------------------------------------------------------

    /// ", in <this space>" where others keep theirs.
    pub fn whose(&self, w: &Window) -> String {
        let spaces = self.spaces.borrow();
        let several = spaces.list.iter().any(|s| s.profile != spaces.list[0].profile);
        if !several || w.space.get().is_empty() {
            return String::new();
        }
        let names: Vec<_> = spaces.using(&w.profile.get().key).iter().map(|s| s.name.clone()).collect();
        format!(" in {}", names.join(", "))
    }

    pub fn clear_history(&self, profile: &Profile) {
        profile.history().borrow_mut().clear(None);
        for name in ["session.json", "archive.json"] {
            storage::forget_copies(&self.folders.data.join(name));
        }
        self.dusk.forget();
        self.empty_covers(); // pictures of pages, too
        self.toast("History cleared");
    }

    pub fn clear_site_data(self: &Rc<Self>, profile: &Rc<Profile>) {
        let app = self;
        profile.clear(clone!(#[weak] app, move |said| match said {
            Ok(()) => app.toast("Cookies and site data cleared"),
            Err(e) => app.toast(&format!("Couldn't clear site data: {}", e.message())),
        }));
    }

    /// The tabs Seek closed by itself, latest first.
    pub fn archive(&self) -> Vec<Closed> {
        archive::fresh(&archive::parse(self.read("archive.json").as_ref()), now())
    }

    pub fn set_archive(&self, all: Vec<Closed>) {
        self.write("archive.json", archive::record(&all), true);
    }

    // -- kept for a site --------------------------------------------------------------------

    pub fn awake_for(&self, profile: &Profile, host: &str) -> bool {
        profile.awake.get().contains(host)
            || self.settings.borrow().values["awake_sites"].as_array().is_some_and(|s| s.iter().any(|x| x == host))
    }

    pub fn kept_awake(&self, tab: &Tab) -> bool {
        self.awake_for(&tab.profile, &host_of(&tab.url.get()))
    }

    pub fn keep_awake(self: &Rc<Self>, profile: &Profile, host: &str, on: bool) {
        profile.awake.update(|all| if on && profile.private { all.insert(host.to_string()) } else { all.remove(host) });
        if on && profile.private {
            return; // written nowhere
        }
        let mut sites: Vec<String> = {
            let settings = self.settings.borrow();
            settings.values["awake_sites"].as_array().into_iter().flatten().filter_map(|h| h.as_str().map(String::from)).collect()
        };
        sites.retain(|h| h != host);
        if on {
            sites.push(host.into());
        }
        sites.sort();
        self.set("awake_sites", sites.into());
    }

    /// Whether a site may start playing with its sound on, without a click. None: not said,
    /// and you haven't listened to anything there.
    pub fn sound_for(&self, host: &str) -> Option<bool> {
        self.settings.borrow().values["sound_sites"][host].as_bool()
    }

    pub fn let_sound(self: &Rc<Self>, host: &str, on: bool) {
        let mut sites = self.settings.borrow().values["sound_sites"].as_object().cloned().unwrap_or_default();
        sites.insert(host.into(), on.into());
        self.set("sound_sites", sites.into());
    }

    /// With the history goes where you listened; what you switched off stays off.
    pub fn forget_sound(self: &Rc<Self>) {
        let mut sites = self.settings.borrow().values["sound_sites"].as_object().cloned().unwrap_or_default();
        sites.retain(|_, on| on == false);
        self.set("sound_sites", sites.into());
    }

    /// The hidden things' style sheets again; `reveal`, a (host, selector), left out.
    pub fn show_hidden(&self, reveal: Option<(String, String)>) {
        self.engine.content.hide(self.hidden.get(), reveal, self.is_on("underline_links"));
    }

    fn hidden_changed(&self) {
        self.write("hidden.json", json!(self.hidden.get()), false);
        self.show_hidden(None);
    }

    /// Bring back what was hidden on `host`: one selector, or all of them. Open pages
    /// show it again at once, without a reload.
    pub fn unhide(&self, host: &str, selector: Option<&str>) {
        let is = |s: &String| selector.is_none_or(|x| x == s);
        let gone: Vec<String> = self.hidden.get().get(host).into_iter().flatten().filter(|s| is(s)).cloned().collect();
        if gone.is_empty() {
            return;
        }
        self.hidden.update(|all| {
            if let Some(left) = all.get_mut(host) {
                left.retain(|s| !is(s));
            }
            all.retain(|_, left| !left.is_empty());
        });
        self.hidden_changed();
        let script: Vec<_> = gone.iter().map(|s| format!("__seek.unhide({})", json!(s))).collect();
        for view in self.tabs_on(host).iter().filter_map(|(_, t)| t.view()) {
            run(&view, &script.join(";"));
        }
    }

    // -- what page.js says --------------------------------------------------------------------

    pub fn heard(self: &Rc<Self>, text: &str) {
        let Ok(said) = serde_json::from_str::<Value>(text) else { return };
        match said["type"].as_str() {
            Some("hide") => {
                // The site is the picked tab's own, whatever the message says, and the
                // selector only a selector.
                let host = self.picking.get().and_then(|id| self.find(id)).map(|(_, t)| host_of(&t.here.get())).unwrap_or_default();
                let Some(sel) = said["selector"].as_str().filter(|s| !s.is_empty() && !s.contains(['{', '}']) && !host.is_empty()) else { return };
                self.hidden.update(|all| {
                    let list = all.entry(host).or_default();
                    if !list.iter().any(|s| s == sel) {
                        list.push(sel.into());
                    }
                });
                self.hidden_changed();
            }
            Some("picker-done") => self.picking.set(None),
            Some("dusk") => self.dusk.heard(self, &said),
            Some("forms") => self.passwords().heard(&said),
            // They don't say whose they are.
            Some("sound") => self.all_tabs().iter().for_each(|(w, t)| w.listen_to(t)),
            Some("film") => self.all_tabs().iter().for_each(|(w, t)| w.look_for_film(t)),
            Some("camera-off") => self.camera_wanted(said["host"].as_str().unwrap_or("")),
            _ => {}
        }
    }

    /// A page asked for the camera while Seek keeps it from every page. Said once for
    /// a site.
    fn camera_wanted(self: &Rc<Self>, host: &str) {
        let Some(w) = self.front() else { return };
        let there = w.page_tab().is_some_and(|t| host_of(&t.here.get()) == host);
        if host.is_empty() || !there || self.is_on("camera") || !self.told_camera.update(|all| all.insert(host.to_string())) {
            return;
        }
        let text = format!(
            "{host} asked for it, but Seek keeps it from every page. Switched on, each site has to ask you first. Settings, Privacy changes it back."
        );
        let app = self;
        ask(&w.win, "The camera is switched off", Some(&text), "Leave It Off", "Switch It On", false, clone!(#[weak] app, move |yes| {
            if yes == Some(true) {
                app.set("camera", true.into());
            }
        }));
    }
}

pub fn hidden_from(stored: Option<Value>) -> std::collections::BTreeMap<String, Vec<String>> {
    stored.and_then(|v| serde_json::from_value(v).ok()).unwrap_or_default()
}

pub fn zooms_from(stored: Option<Value>) -> Zoom {
    Zoom::parse(stored.as_ref())
}
