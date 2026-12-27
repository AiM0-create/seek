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
use crate::ease;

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
        if key == "camera" {
            self.ask_restart(if self.is_on(key) { "The camera is switched on" } else { "The camera is switched off" });
        }
    }

    /// What a setting does, now.
    pub fn setting_came(self: &Rc<Self>, key: &str) {
        let (on, web) = (self.is_on(key), &self.engine.settings);
        match key {
            "theme" => adw::StyleManager::default().set_color_scheme(match self.text(key).as_str() {
                "light" => adw::ColorScheme::ForceLight,
                "dark" => adw::ColorScheme::ForceDark,
                _ => adw::ColorScheme::Default,
            }),
            "show_address" => self.windows.get().iter().for_each(|w| w.show_bar()),
            "smooth_scrolling" => web.set_enable_smooth_scrolling(on),
            "smallest_text" => web.set_minimum_font_size(self.number(key) as u32),
            "block_third_party_cookies" => self.engine.set_cookies(on),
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

    /// For a setting that counts from the next start.
    pub fn ask_restart(self: &Rc<Self>, title: &str) {
        let Some(w) = self.front() else { return };
        let mut text = "It counts once Seek has started again. Your tabs come back.".to_string();
        if self.downloads.items.get().iter().any(|i| i.state() == seek_core::downloads::State::Underway) {
            text += " The downloads under way stop.";
        }
        let app = self;
        ask(&w.win, title, Some(&text), "Later", "Restart Now", false, clone!(#[weak] app, move |yes| if yes == Some(true) {
            app.again.set(true);
            app.quit();
        }));
    }

    // -- forgetting ---------------------------------------------------------------------

    pub fn clear_history(&self) {
        self.history.borrow_mut().clear(None);
        for name in ["session.json", "archive.json"] {
            storage::forget_copies(&self.folders.data.join(name));
        }
        self.toast("History cleared");
    }

    pub fn clear_site_data(self: &Rc<Self>) {
        let Some(data) = self.engine.session.website_data_manager() else { return };
        let app = self;
        let said = clone!(#[weak] app, move |said: Result<(), glib::Error>| match said {
            Ok(()) => app.toast("Cookies and site data cleared"),
            Err(e) => app.toast(&format!("Couldn't clear site data: {}", e.message())),
        });
        let said = glib::thread_guard::ThreadGuard::new(said); // it is called on this thread, though the binding doesn't know
        let all = webkit::WebsiteDataTypes::all();
        data.clear(all, glib::TimeSpan::from_seconds(0), None::<&gtk::gio::Cancellable>, move |r| (said.into_inner())(r));
    }

    /// The tabs Seek closed by itself, latest first.
    pub fn archive(&self) -> Vec<Closed> {
        archive::fresh(&archive::parse(self.read("archive.json").as_ref()), now())
    }

    pub fn set_archive(&self, all: Vec<Closed>) {
        self.write("archive.json", archive::record(&all), true);
    }

    // -- kept for a site --------------------------------------------------------------------

    pub fn zoom_of(&self, host: &str) -> f64 {
        self.zooms.borrow().get(host)
    }

    pub fn keep_zoom(&self, host: &str, zoom: f64) {
        self.zooms.borrow_mut().set(host, zoom);
        let record = self.zooms.borrow().record();
        self.write("zoom.json", record, false);
    }

    pub fn kept_awake(&self, host: &str) -> bool {
        self.settings.borrow().values["awake_sites"].as_array().is_some_and(|s| s.iter().any(|x| x == host))
    }

    pub fn keep_awake(self: &Rc<Self>, host: &str, on: bool) {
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
            Some("camera-off") => self.camera_wanted(said["host"].as_str().unwrap_or("")),
            _ => {}
        }
    }

    /// A page asked for the camera while Seek keeps it from every page. Said once for
    /// a site.
    fn camera_wanted(self: &Rc<Self>, host: &str) {
        let Some(w) = self.front() else { return };
        let there = w.active().is_some_and(|t| host_of(&t.here.get()) == host);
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
