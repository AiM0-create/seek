//! Dark pages for sites that have none (dusk.js, from Search).
//!
//! Only while the setting is on and Seek itself is dark. Each page is given the script
//! as it is committed, before it has anything to show; the script measures the page,
//! darkens it if it is light, and says what it found. What a site measured is
//! remembered until Seek quits, so its next page can be darkened from the first frame.
//! That is never written down: kept, it would be a list of every site visited. What is
//! kept is where you switched a site against its measure.

use serde_json::{json, Value};
use std::cell::Cell;
use std::collections::HashMap;
use std::rc::Rc;

use crate::app::App;
use crate::engine::host_of;
use crate::held::Held;
use crate::page::run;
use crate::tab::Tab;
use crate::window::Window;

// Google's editors draw the document in a canvas, which the filter leaves as it is:
// only the bars around it would be turned over.
const NO_FILTER: &str = "docs.google.com";

#[derive(Default)]
pub struct Dusk {
    /// host -> true for dark by itself
    seen: Held<HashMap<String, bool>>,
}

/// A tab's page, as it is darkened.
#[derive(Default)]
pub struct Shade {
    pub darkened: Cell<bool>,
    /// What its page measured, None until it has.
    pub itself: Cell<Option<bool>>,
    /// Switched by hand in a private window: for this page only.
    choice: Cell<Option<bool>>,
}

/// The host a page is darkened by, or "" if it isn't a web page.
fn site(url: &str) -> String {
    if url.starts_with("http://") || url.starts_with("https://") { host_of(url) } else { String::new() }
}

impl Dusk {
    pub fn active(&self, app: &App) -> bool {
        app.is_on("darken_pages") && adw::StyleManager::default().is_dark()
    }

    /// What the tab's page is to run, or None for nothing.
    fn script(&self, app: &App, tab: &Tab) -> Option<String> {
        let host = site(&tab.url.get());
        // What was chosen for the tab's site by hand.
        let kept = || app.settings.borrow().values["darken_sites"].get(&host).and_then(Value::as_bool);
        let choice = tab.shade.choice.get().or_else(kept);
        if !self.active(app) || host.is_empty() || choice == Some(false) {
            return None;
        }
        let known = self.seen.get().get(&host).copied();
        let config = json!({"on": true, "host": host, "tab": tab.id.to_string(), "choice": choice, "known": known,
                            "filter": host != NO_FILTER, "mode": "colours"});
        let script = include_str!("../../../seek/dusk.js");
        // A page just committed may have no root element yet.
        Some(format!(
            "(() => {{ const go = () => ({script})({config});\
             if (document.documentElement) return go();\
             new MutationObserver((_, o) => {{ if (document.documentElement) {{ o.disconnect(); go(); }} }})\
             .observe(document, {{ childList: true }}); }})()"
        ))
    }

    /// A new page is in the tab, with nothing drawn yet.
    pub fn page_came(&self, app: &App, tab: &Tab) {
        tab.shade.darkened.set(false);
        tab.shade.itself.set(None);
        tab.shade.choice.set(None);
        if let (Some(script), Some(view)) = (self.script(app, tab), tab.view()) {
            run(&view, &script);
        }
    }

    /// The page went to another address of its own.
    pub fn moved(&self, tab: &Tab) {
        if let Some(view) = tab.view().filter(|_| tab.shade.darkened.get()) {
            run(&view, "window.__seekDusk && window.__seekDusk.again()");
        }
    }

    pub fn let_go(&self, tab: &Tab) {
        let left = json!({"on": false, "host": site(&tab.url.get()), "tab": tab.id.to_string()});
        if let Some(view) = tab.view() {
            run(&view, &format!("window.__seekDusk && window.__seekDusk.update({left})"));
        }
    }

    pub fn heard(&self, app: &Rc<App>, said: &Value) {
        let whose = |t: &Tab| said["tab"] == t.id.to_string().as_str();
        let Some((_, tab)) = app.all_tabs().into_iter().find(|(_, t)| whose(t)) else { return };
        let Some(host) = said["host"].as_str().filter(|h| !h.is_empty() && *h == site(&tab.url.get())) else { return };
        tab.shade.darkened.set(said["on"] == true);
        if said["known"] == true {
            let dark = said["dark"] == true;
            tab.shade.itself.set(Some(dark));
            if !tab.profile.private {
                self.seen.update(|all| all.insert(host.into(), dark));
            }
        }
    }

    /// Switch the tab's site by hand. Kept only if it isn't what the page would get
    /// anyway, and never for a private window.
    pub fn choose(&self, app: &Rc<App>, tab: &Tab, darkened: bool) {
        let host = site(&tab.url.get());
        if host.is_empty() {
            return;
        }
        if tab.profile.private {
            tab.shade.choice.set(Some(darkened));
            return self.apply(app, tab);
        }
        let mut sites = app.settings.borrow().values["darken_sites"].as_object().cloned().unwrap_or_default();
        if darkened != tab.shade.itself.get().unwrap_or(false) {
            sites.shift_remove(&host);
        } else {
            sites.insert(host, darkened.into());
        }
        app.set("darken_sites", Value::Object(sites)); // every open page follows
    }

    /// The setting or the theme changed: every open page follows.
    pub fn refresh(&self, app: &Rc<App>) {
        app.all_tabs().iter().for_each(|(_, t)| self.apply(app, t));
    }

    fn apply(&self, app: &App, tab: &Tab) {
        let Some(view) = tab.view().filter(|_| !tab.reading.get()) else { return };
        match self.script(app, tab) {
            Some(script) => run(&view, &script),
            None => self.let_go(tab),
        }
    }

    pub fn forget(&self) {
        self.seen.take();
    }
}

impl Window {
    /// Darken the site this tab is on, or leave it as it was made.
    pub fn toggle_dusk(self: &Rc<Self>, tab: Option<&Rc<Tab>>) {
        let Some(tab) = tab.cloned().or_else(|| self.page_tab()) else { return };
        let (app, host) = (&self.app, site(&tab.url.get()));
        if host.is_empty() || tab.view().is_none() {
            return;
        }
        if !app.dusk.active(app) {
            if app.is_on("darken_pages") {
                return self.toast("Pages are darkened while Seek is dark");
            }
            let app = Rc::downgrade(app);
            return self.toast_with("Light pages aren't darkened", vec![("Turn On", Box::new(move || if let Some(app) = app.upgrade() {
                app.set("darken_pages", true.into());
                if !app.dusk.active(&app) {
                    app.toast("Pages are darkened while Seek is dark");
                }
            }))]);
        }
        let on = !tab.shade.darkened.get();
        app.dusk.choose(app, &tab, on);
        self.toast(&if on { format!("{host} is darkened") } else { format!("{host} is left as it was made") });
    }
}
