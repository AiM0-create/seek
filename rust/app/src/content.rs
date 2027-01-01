//! The two user content managers every view uses one of: with the ad blocker,
//! and without it for the sites it was turned off for. Both carry Seek's page
//! script.

use std::cell::Cell;
use std::collections::BTreeMap;
use std::rc::Rc;
use webkit::prelude::*;
use webkit::{UserContentInjectedFrames as Frames, UserContentManager, UserScript, UserScriptInjectionTime as Time, UserStyleLevel, UserStyleSheet};

use seek_core::sitecard::hidden_where;

use crate::calling::Calling;
use crate::engine::WORLD;
use crate::held::Held;
use crate::shield::Shield;

const YOUTUBE: [&str; 2] = ["*://*.youtube.com/*", "*://*.youtube-nocookie.com/*"];

/// One view's own, and the script in it that gives its session back.
#[derive(Clone)]
struct Own {
    manager: UserContentManager,
    blocks: bool,
    script: Option<UserScript>,
}

pub struct Content {
    shield: Rc<Shield>,
    camera: bool,
    pub block_ads: Cell<bool>,
    blocking: UserContentManager,
    plain: UserContentManager,
    own: Held<Vec<Own>>,
    looks: Held<Looks>,
    /// Told what page.js says.
    pub heard: Heard,
    pub calling: Rc<Calling>,
}

/// What you have hidden on each site, what of it is shown for a moment, and
/// whether every link is underlined.
type Looks = (BTreeMap<String, Vec<String>>, Option<(String, String)>, bool);
type Heard = Rc<Held<Option<Rc<dyn Fn(&str)>>>>;

impl Content {
    pub fn new(shield: Rc<Shield>, block_ads: bool, camera: bool) -> Self {
        let heard = Heard::default();
        let calling = Rc::new(Calling::default());
        let blocking = make(&shield, true, camera, &heard, &calling);
        let plain = make(&shield, false, camera, &heard, &calling);
        Self { shield, camera, block_ads: Cell::new(block_ads), blocking, plain, own: Held::default(), looks: Held::default(), heard, calling }
    }

    pub fn hide(&self, hidden: BTreeMap<String, Vec<String>>, reveal: Option<(String, String)>, underline: bool) {
        self.looks.set((hidden, reveal, underline));
        for manager in [self.blocking.clone(), self.plain.clone()].into_iter().chain(self.own.get().into_iter().map(|o| o.manager)) {
            self.dress(&manager);
        }
    }

    /// The style sheets of what is hidden.
    fn dress(&self, manager: &UserContentManager) {
        let (hidden, reveal, underline) = self.looks.get();
        manager.remove_all_style_sheets();
        if underline {
            let css = "a[href] { text-decoration-line: underline !important; }";
            manager.add_style_sheet(&UserStyleSheet::new(css, Frames::AllFrames, UserStyleLevel::User, &[], &[]));
        }
        for (host, sel) in hidden.iter().flat_map(|(host, all)| all.iter().map(move |sel| (host, sel))) {
            if reveal.as_ref().is_none_or(|(h, s)| h != host || s != sel) {
                let places: Vec<String> = hidden_where(sel).iter().flat_map(|p| [format!("*://{host}{p}"), format!("*://*.{host}{p}")]).collect();
                let places: Vec<&str> = places.iter().map(String::as_str).collect();
                let css = format!("{sel} {{ display: none !important; }}");
                manager.add_style_sheet(&UserStyleSheet::new(&css, Frames::TopFrame, UserStyleLevel::User, &places, &[]));
            }
        }
    }

    /// Whether ads are blocked on this site.
    pub fn blocks(&self, host: &str) -> bool {
        self.block_ads.get() && !self.shield.is_allowed(host)
    }

    pub fn for_host(&self, host: &str) -> UserContentManager {
        if self.blocks(host) { self.blocking.clone() } else { self.plain.clone() }
    }

    /// Whether this view was made to block them.
    pub fn view_blocks(&self, view: &webkit::WebView) -> bool {
        let Some(manager) = view.user_content_manager() else { return false };
        let own = self.own.get().iter().find(|o| o.manager == manager).map(|o| o.blocks);
        own.unwrap_or(manager == self.blocking)
    }

    /// A manager for one view alone, that has the page it wakes find its
    /// sessionStorage as it left it, before any script of its own runs: some sites
    /// keep a sign-in or a form half filled only there. In a shared one the script
    /// would reach the site's other tabs too.
    pub fn giving(&self, host: &str, session: &str) -> UserContentManager {
        let blocks = self.blocks(host);
        let manager = make(&self.shield, blocks, self.camera, &self.heard, &self.calling);
        self.dress(&manager);
        let text = format!(
            "try {{
              const [origin, items] = {session};
              if (location.origin === origin && !sessionStorage.length)
                for (const [k, v] of items) sessionStorage.setItem(k, v);
            }} catch (e) {{}}"
        );
        let script = UserScript::for_world(&text, Frames::TopFrame, Time::Start, WORLD, &[], &[]);
        manager.add_script(&script);
        self.own.update(|all| all.push(Own { manager: manager.clone(), blocks, script: Some(script) }));
        manager
    }

    /// Its page has come: what it kept is its own again.
    pub fn given(&self, view: &webkit::WebView) {
        let manager = view.user_content_manager();
        let script = self.own.update(|all| all.iter_mut().find(|o| Some(&o.manager) == manager.as_ref()).and_then(|o| o.script.take()));
        if let (Some(manager), Some(script)) = (manager, script) {
            manager.remove_script(&script);
        }
    }

    pub fn let_go(&self, view: &webkit::WebView) {
        let Some(manager) = view.user_content_manager() else { return };
        self.own.update(|all| all.retain(|o| o.manager != manager));
        if manager != self.blocking && manager != self.plain {
            self.shield.detach(&manager);
        }
    }
}

fn make(shield: &Shield, blocks: bool, camera: bool, heard: &Heard, calling: &Rc<Calling>) -> UserContentManager {
    let manager = UserContentManager::new();
    let own = |source, frames, sites: &[&str]| UserScript::for_world(source, frames, Time::Start, WORLD, sites, &[]);
    manager.add_script(&own(include_str!("../../../seek/page.js"), Frames::TopFrame, &[]));
    if !camera {
        manager.add_script(&UserScript::new(include_str!("../../../seek/camera-off.js"), Frames::TopFrame, Time::Start, &[], &[]));
    }
    calling.attach(&manager);
    manager.register_script_message_handler("seek", Some(WORLD));
    let heard = heard.clone();
    manager.connect_script_message_received(Some("seek"), move |_, said| if let Some(heard) = heard.get() { heard(&said.to_str()) });
    if blocks {
        shield.attach(&manager);
        // YouTube serves its ads itself, so no rule can stop them.
        manager.add_script(&UserScript::new(include_str!("../../../seek/youtube.js"), Frames::AllFrames, Time::Start, &YOUTUBE, &[]));
        manager.add_script(&own(include_str!("../../../seek/youtube-mute.js"), Frames::AllFrames, &YOUTUBE));
    }
    manager
}
