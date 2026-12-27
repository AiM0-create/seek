//! What becomes of a tab's page: given, loaded, listened to, put to sleep and
//! taken away.

use adw::prelude::*;
use gtk::{gdk, glib, glib::clone};
use seek_core::history::bare;
use seek_core::names;
use serde_json::{json, Value};
use std::rc::{Rc, Weak};
use std::time::{Duration, Instant};
use webkit::prelude::*;

use crate::engine::{host_of, origin, WORLD};
use crate::tab::{now, Tab};
use crate::window::Window;

const SENDING: Duration = Duration::from_secs(60 * 60); // an upload not over by then never will be
const TRACK_S: f64 = 5.0; // a page that blips as it loads has no place in a track to lose
const SETTLED_S: f64 = 10.0; // since it was left: a title until then is still the page's coming
const STIRRED_S: f64 = 10.0 * 60.0; // a page that changed its title with nobody looking is at something
const CRASHES: usize = 2; // a page that stops more often than this in CRASH_WINDOW isn't loaded again
const CRASH_WINDOW: Duration = Duration::from_secs(60);
const STOPPED: &str = r#"<!doctype html><meta name="color-scheme" content="light dark"><title>This page keeps stopping</title>
<body style="font:16px system-ui;display:grid;place-content:center;height:90vh;text-align:center">
<h1 style="font-size:22px;margin:0 0 .4em">This page keeps stopping</h1><p style="margin:0;opacity:.7">Seek has stopped loading it. Press Ctrl+R to try again.</p>"#;

impl Window {
    /// Its page, if it has none yet: as it was left, or its address. In turn,
    /// unless somebody is looking.
    pub fn wake(self: &Rc<Self>, tab: &Rc<Tab>) {
        if tab.view.get().is_none() {
            self.ask_to_load(tab);
        }
    }

    pub fn load(self: &Rc<Self>, tab: &Rc<Tab>, url: &str) {
        tab.url.set(url.into());
        tab.state.set(None);
        tab.asked.set(Some(url.into()));
        tab.wanted.set(true);
        self.ask_to_load(tab);
        self.show();
    }

    fn ask_to_load(self: &Rc<Self>, tab: &Rc<Tab>) {
        let (app, id) = (self.app.clone(), tab.id);
        // Not for a tab closed while the rules were loading.
        self.app.shield.when_ready(move || {
            if let Some((w, tab)) = app.find(id) {
                app.ask_to_load(&w, &tab);
            }
        });
    }

    /// Its turn has come.
    pub fn begin(self: &Rc<Self>, tab: &Rc<Tab>) {
        tab.last_active.set(now()); // it may have waited: left alone from now on
        tab.ahead.set((!self.on_screen(tab)).then(Instant::now));
        let wanted = tab.wanted.take();
        match tab.view() {
            Some(view) if wanted => view.load_uri(&tab.url.get()),
            Some(_) => {}
            None => self.make_page(tab),
        }
    }

    fn make_page(self: &Rc<Self>, tab: &Rc<Tab>) {
        let (engine, host) = (&self.app.engine, host_of(&tab.url.get()));
        let content = match tab.session.take() {
            Some(session) => engine.content.giving(&host, &session),
            None => engine.content.for_host(&host),
        };
        let view = engine.view(None, &content);
        self.adopt(tab, &view);
        let state = tab.state.take().map(|s| glib::Bytes::from_owned(glib::base64_decode(&s)));
        if let Some(state) = state {
            view.restore_session_state(&webkit::WebViewSessionState::new(&state));
            if let Some(item) = view.back_forward_list().and_then(|l| l.current_item()) {
                return view.go_to_back_forward_list_item(&item);
            }
        }
        view.load_uri(&tab.url.get());
    }

    // -- what the view tells us ------------------------------------------------------

    // A view a tab has dropped still says that its title and address are gone as
    // its process ends: that isn't news about the tab.

    fn adopt(self: &Rc<Self>, tab: &Rc<Tab>, view: &webkit::WebView) {
        let w = self;
        tab.page.append(view);
        tab.view.set(Some(view.clone()));
        tab.here.set(String::new());
        view.connect_uri_notify(clone!(#[weak] w, #[weak] tab, move |v| {
            let uri = v.uri().unwrap_or_default();
            // A page on its way: its address shows when it's here.
            if tab.has(v) && !uri.is_empty() && origin(&uri) == origin(&tab.here.get()) {
                tab.here.set(uri.to_string());
                tab.url.set(uri.into());
                w.changed(&tab);
            }
        }));
        view.connect_title_notify(clone!(#[weak] w, #[weak] tab, move |v| {
            let title = v.title().unwrap_or_default();
            if !tab.has(v) || title.is_empty() && !tab.title.get().is_empty() && v.is_loading() {
                return; // a new page is on its way: the old name until it has one
            }
            if title != tab.title.get() && now() - tab.last_active.get() > SETTLED_S && !w.on_screen(&tab) {
                tab.stirred.set(now());
            }
            w.app.history.borrow_mut().set_title(&tab.url.get(), &title);
            tab.title.set(title.into());
            w.changed(&tab);
        }));
        view.connect_favicon_notify(clone!(#[weak] tab, move |v| if tab.has(v) { tab.show() }));
        view.connect_is_playing_audio_notify(clone!(#[weak] tab, move |v| {
            tab.sound.set_visible(v.is_playing_audio());
            if v.is_playing_audio() {
                tab.began.set(tab.began.get().or_else(|| Some(now())));
            } else if tab.began.take().is_some_and(|since| now() - since >= TRACK_S) {
                tab.heard.set(now());
            }
        }));
        view.connect_is_loading_notify(clone!(#[weak] w, #[weak] tab, move |_| w.changed(&tab)));
        view.connect_estimated_load_progress_notify(clone!(#[weak] w, move |_| w.show_progress()));
        view.connect_load_changed(clone!(#[weak] w, #[weak] tab, move |v, event| if tab.has(v) { w.load_changed(&tab, v, event) }));
        view.connect_load_failed(clone!(#[weak] tab, #[upgrade_or] false, move |v, _, uri, error| {
            if error.matches(webkit::NetworkError::Cancelled) || error.matches(webkit::PolicyError::FrameLoadInterruptedByPolicyChange) {
                return false;
            }
            tab.failed.set(true);
            tab.failing.set(true); // the page that says so is a load of its own
            tab.url.set(uri.into());
            v.load_alternate_html(&crate::app::failed(uri, error.message()), uri, None);
            true
        }));
        view.connect_web_process_terminated(clone!(#[weak] tab, move |v, reason| {
            if reason != webkit::WebProcessTerminationReason::TerminatedByApi && tab.has(v) {
                tab.crashed(v);
            }
        }));
        // What the page asks for, until it has it: a page still sending or waiting
        // for something isn't one to put to sleep.
        let going = tab.going.get();
        let count = std::cell::Cell::new(0);
        view.connect_resource_load_started(move |_, resource, request| {
            let key = count.replace(count.get() + 1);
            let sends = request.http_method().is_some_and(|m| !matches!(m.as_str(), "GET" | "HEAD" | "OPTIONS"));
            going.borrow_mut().insert(key, sends.then(Instant::now));
            let going = going.clone();
            resource.connect_finished(move |_| {
                going.borrow_mut().remove(&key);
            });
        });
        view.connect_mouse_target_changed(clone!(#[weak] w, move |_, hit, _| {
            let uri = hit.link_uri().filter(|_| hit.context_is_link());
            if let Some(uri) = &uri {
                w.link.set_label(bare(&names::address(uri)));
            }
            w.link.set_visible(uri.is_some());
        }));
        view.connect_create(clone!(#[weak] w, #[weak] tab, #[upgrade_or] None, move |v, action| {
            let uri = action.clone().request().and_then(|r| r.uri()).unwrap_or_default();
            Some(w.pop_up(&tab, v, &uri).upcast())
        }));
        view.connect_close(clone!(#[weak] w, #[weak] tab, move |v| {
            if tab.has(v) {
                glib::idle_add_local_once(move || w.close_tab(&tab));
            }
        }));
        view.connect_decide_policy(clone!(#[weak] w, #[upgrade_or] false, move |_, decision, kind| w.decide(decision, kind)));
        tab.show();
    }

    fn load_changed(self: &Rc<Self>, tab: &Rc<Tab>, v: &webkit::WebView, event: webkit::LoadEvent) {
        let uri = v.uri().unwrap_or_default();
        match event {
            webkit::LoadEvent::Started => {
                tab.failed.set(tab.failing.take()); // the first to start after a failure is what says so
                if self.other_way(tab, v, &uri) {
                    return;
                }
                // A page you chose may show its address at once; one the page there
                // went to shows when it comes, or that page would stand under the
                // other's name for as long as the other takes.
                let chosen = tab.asked.get().is_some_and(|a| host_of(&a) == host_of(&uri));
                let here = tab.here.get();
                if !chosen && !tab.failed.get() && !here.is_empty() {
                    tab.asked.set(None);
                    tab.url.set(here);
                }
            }
            webkit::LoadEvent::Committed => {
                tab.asked.set(None);
                tab.here.set(uri.to_string());
                tab.heard.set(0.0);
                tab.stirred.set(0.0);
                tab.began.set(None);
                if !uri.is_empty() {
                    tab.url.set(uri.into());
                }
            }
            webkit::LoadEvent::Finished => {
                self.app.engine.content.given(v);
                self.app.release(tab);
                if !tab.failed.get() {
                    self.app.history.borrow_mut().visit(&uri, &v.title().unwrap_or_default(), false);
                }
                if let Some((x, y)) = tab.scroll.take() {
                    run(v, &format!("__seek.scrollTo({x},{y})"));
                }
                if let Some(panels) = tab.panels.take() {
                    run(v, &format!("__seek.scrollPanels({}, {})", panels[0], panels[1]));
                }
                if tab.tied.get().is_some() {
                    // Whether its page can still reach the one that opened it.
                    let none = None::<&gtk::gio::Cancellable>;
                    v.evaluate_javascript("!!window.opener", Some(WORLD), None, none, clone!(#[weak] tab, move |said| {
                        if said.is_ok_and(|v| !v.to_boolean()) {
                            tab.tied.set(None);
                        }
                    }));
                }
                self.app.save_soon();
            }
            _ => {}
        }
        self.changed(tab);
    }

    /// A site blocking is off for needs the other content manager, which is
    /// fixed when a view is made: so, a new view. Whether that is so.
    fn other_way(self: &Rc<Self>, tab: &Rc<Tab>, v: &webkit::WebView, uri: &str) -> bool {
        let content = &self.app.engine.content;
        if !uri.starts_with("http") || content.view_blocks(v) == content.blocks(&host_of(uri)) {
            return false;
        }
        v.stop_loading();
        glib::idle_add_local_once(clone!(#[weak(rename_to = w)] self, #[weak] tab, #[weak] v, #[to_owned(rename_to = uri)] uri, move || {
            if tab.has(&v) && w.app.find(tab.id).is_some() {
                let state = tab.state_now();
                w.drop_view(&tab);
                tab.url.set(uri.clone());
                let view = w.app.engine.view(None, &w.app.engine.content.for_host(&host_of(&uri)));
                w.adopt(&tab, &view);
                if let Some(state) = state {
                    view.restore_session_state(&webkit::WebViewSessionState::new(&glib::Bytes::from_owned(glib::base64_decode(&state))));
                }
                view.load_uri(&uri);
            }
        }));
        true
    }

    /// The page `opener` opens a tab: its process is the new page's too.
    fn pop_up(self: &Rc<Self>, opener: &Rc<Tab>, v: &webkit::WebView, uri: &str) -> webkit::WebView {
        let engine = &self.app.engine;
        let view = engine.view(Some(v), &engine.content.for_host(&host_of(uri)));
        let at = self.tabs.get().iter().position(|t| Rc::ptr_eq(t, opener)).map(|i| i + 1);
        // Blank until its page comes: until then the opener can write in it.
        let tab = self.add(&json!({"url": "about:blank", "title": "", "pinned": false}), at);
        self.adopt(&tab, &view);
        tab.here.set("about:blank".into());
        let mut kin = opener.kin.get();
        if kin.is_empty() {
            kin.push(Rc::downgrade(opener));
        }
        kin.push(Rc::downgrade(&tab));
        for t in kin.iter().filter_map(Weak::upgrade) {
            t.kin.set(kin.clone());
        }
        tab.tied.set(Some(Rc::downgrade(opener))); // until its page says otherwise
        self.select(&tab);
        view
    }

    fn decide(self: &Rc<Self>, decision: &webkit::PolicyDecision, kind: webkit::PolicyDecisionType) -> bool {
        match kind {
            webkit::PolicyDecisionType::Response => {
                let response = decision.downcast_ref::<webkit::ResponsePolicyDecision>();
                if response.is_some_and(|r| !r.is_mime_type_supported() && r.is_main_frame_main_resource()) {
                    decision.download();
                    return true;
                }
            }
            webkit::PolicyDecisionType::NavigationAction => {
                let action = decision.downcast_ref::<webkit::NavigationPolicyDecision>().and_then(|d| d.navigation_action());
                let Some(action) = action.filter(|a| a.is_user_gesture()) else { return false };
                // The middle button, or Ctrl: in a tab behind this one.
                let behind = action.mouse_button() == 2 || action.modifiers() & gdk::ModifierType::CONTROL_MASK.bits() != 0;
                if behind && action.navigation_type() == webkit::NavigationType::LinkClicked {
                    if let Some(uri) = action.request().and_then(|r| r.uri()) {
                        decision.ignore();
                        self.open_tab(&uri, false);
                        return true;
                    }
                }
            }
            _ => {}
        }
        false
    }

    // -- sleeping and going -------------------------------------------------------------

    /// Whether this tab can't be put to sleep by itself: waking it couldn't give
    /// back what it is in the middle of.
    pub fn keeps_awake(&self, tab: &Rc<Tab>) -> bool {
        let Some(v) = tab.view() else { return false };
        let off = webkit::MediaCaptureState::None;
        let captures = [v.camera_capture_state(), v.microphone_capture_state(), v.display_capture_state()];
        let kin: Vec<_> = tab.kin.get().iter().filter_map(Weak::upgrade).filter(|t| !Rc::ptr_eq(t, tab)).collect();
        let host = host_of(&tab.url.get());
        let sending = |since: &Option<Instant>| since.is_some_and(|s| s.elapsed() < SENDING);
        self.on_screen(tab)
            || tab.pinned
            || self.app.settings.borrow().values["awake_sites"].as_array().is_some_and(|s| s.iter().any(|x| x == &host))
            || v.is_playing_audio()
            || captures.iter().any(|state| *state != off)
            || v.is_loading()
            || kin.iter().any(|t| self.on_screen(t))
            || kin.iter().any(|t| t.view().is_some() && (t.tied_to(tab) || tab.tied_to(t)))
            || tab.going.get().borrow().values().any(sending)
    }

    /// Give the web process back and keep what it takes to come back; not when
    /// something was typed into the page or keeps it awake by now, nor with
    /// `early` when it is busy either.
    pub async fn sleep(self: Rc<Self>, tab: Rc<Tab>, early: bool) {
        let Some(view) = tab.view() else { return self.app.release(&tab) };
        let state = tab.state_now();
        let busy = if early { "await __seek.busy() || " } else { "" }; // asked last, typed() is what was typed meanwhile too
        let ask = format!(
            "const busy = {busy}false; return JSON.stringify([...__seek.scroll(), busy || __seek.typed(), __seek.session(), __seek.panels()])"
        );
        let said = view.call_async_javascript_function_future(&ask, None, Some(WORLD), None).await;
        let said = said.ok().and_then(|v| serde_json::from_str::<Value>(&v.to_str()).ok());
        // No answer: not sure enough to let it go early.
        let typed = said.as_ref().map_or(early, |s| s[2] != json!(false));
        if !tab.has(&view) || typed || self.keeps_awake(&tab) || early && tab.busy() {
            return;
        }
        if let Some(said) = said {
            tab.scroll.set(said[0].as_f64().zip(said[1].as_f64()).map(|(x, y)| (x as i64, y as i64)));
            tab.session.set(said[3].as_str().map(String::from));
            tab.panels.set(Some(said[4].clone()).filter(|p| p.is_array()));
        }
        tab.state.set(state);
        self.drop_view(&tab);
        self.changed(&tab);
    }

    /// Its page goes, and its process with it. One that shares its process with
    /// another page still there is disposed instead: ending the process would end
    /// the other too.
    pub fn drop_view(&self, tab: &Rc<Tab>) {
        self.app.release(tab);
        let Some(view) = tab.view.take() else { return };
        tab.going.set(Default::default());
        tab.began.set(None);
        tab.sound.set_visible(false);
        tab.page.remove(&view);
        self.app.engine.content.let_go(&view);
        let kin: Vec<_> = tab.kin.take().iter().filter_map(Weak::upgrade).filter(|t| !Rc::ptr_eq(t, tab)).collect();
        tab.tied.set(None);
        for t in &kin {
            // A lone survivor shares its process with nobody now.
            t.kin.set(if kin.len() > 1 { kin.iter().map(Rc::downgrade).collect() } else { vec![] });
        }
        if kin.iter().any(|t| t.view().is_some()) {
            unsafe { view.run_dispose() }
        } else {
            view.terminate_web_process();
        }
    }
}

impl Tab {
    /// Whether this is its view, not one it has dropped.
    pub fn has(&self, view: &webkit::WebView) -> bool {
        self.view.get().as_ref() == Some(view)
    }

    /// Whether its page can still reach the other's, which opened it.
    fn tied_to(&self, other: &Rc<Tab>) -> bool {
        self.tied.get().and_then(|t| t.upgrade()).is_some_and(|t| Rc::ptr_eq(&t, other))
    }

    /// Whether it isn't put to sleep early, only to spare memory, though it may
    /// be once it has been left alone for as long as Settings says.
    pub fn busy(&self) -> bool {
        let shares = |t: &Weak<Tab>| t.upgrade().is_some_and(|t| t.id != self.id && t.view().is_some());
        !self.going.get().borrow().is_empty() || now() - self.stirred.get() < STIRRED_S || self.kin.get().iter().any(shares)
    }

    fn crashed(&self, view: &webkit::WebView) {
        let often = self.crashes.update(|all| {
            all.retain(|t| t.elapsed() < CRASH_WINDOW);
            all.push(Instant::now());
            all.len() > CRASHES
        });
        if often {
            self.crashes.set(vec![]);
            return view.load_alternate_html(STOPPED, &self.url.get(), None);
        }
        glib::timeout_add_local_once(Duration::from_millis(500), clone!(#[weak] view, move || view.reload()));
    }
}

fn run(view: &webkit::WebView, script: &str) {
    view.evaluate_javascript(script, Some(WORLD), None, None::<&gtk::gio::Cancellable>, |_| {});
}
