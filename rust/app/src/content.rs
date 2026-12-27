//! The two user content managers every view uses one of: with the ad blocker,
//! and without it for the sites it was turned off for. Both carry Seek's page
//! script.

use std::cell::Cell;
use std::rc::Rc;
use webkit::prelude::*;
use webkit::{UserContentInjectedFrames as Frames, UserContentManager, UserScript, UserScriptInjectionTime as Time};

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
}

impl Content {
    pub fn new(shield: Rc<Shield>, block_ads: bool, camera: bool) -> Self {
        let blocking = make(&shield, true, camera);
        let plain = make(&shield, false, camera);
        Self { shield, camera, block_ads: Cell::new(block_ads), blocking, plain, own: Held::default() }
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
        let manager = make(&self.shield, blocks, self.camera);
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

fn make(shield: &Shield, blocks: bool, camera: bool) -> UserContentManager {
    let manager = UserContentManager::new();
    let own = |source, frames, sites: &[&str]| UserScript::for_world(source, frames, Time::Start, WORLD, sites, &[]);
    manager.add_script(&own(include_str!("../../../seek/page.js"), Frames::TopFrame, &[]));
    if !camera {
        manager.add_script(&UserScript::new(include_str!("../../../seek/camera-off.js"), Frames::TopFrame, Time::Start, &[], &[]));
    }
    manager.register_script_message_handler("seek", Some(WORLD));
    if blocks {
        shield.attach(&manager);
        // YouTube serves its ads itself, so no rule can stop them.
        manager.add_script(&UserScript::new(include_str!("../../../seek/youtube.js"), Frames::AllFrames, Time::Start, &YOUTUBE, &[]));
        manager.add_script(&own(include_str!("../../../seek/youtube-mute.js"), Frames::AllFrames, &YOUTUBE));
    }
    manager
}
