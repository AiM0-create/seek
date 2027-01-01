//! What becomes of a tab's page: given, loaded, listened to, put to sleep and
//! taken away.

use adw::prelude::*;
use gtk::{gdk, glib, glib::clone};
use seek_core::address::is_local;
use seek_core::url as links;
use serde_json::{json, Value};
use std::rc::{Rc, Weak};
use std::time::{Duration, Instant};
use webkit::prelude::*;

use crate::actions::later;
use crate::ask::ask_in;
use crate::covers;
use crate::engine::{host_of, origin, WORLD};
use crate::pages;
use crate::permissions;
use crate::context;
use crate::tab::{now, Tab};
use crate::window::Window;

const SENDING: Duration = Duration::from_secs(60 * 60); // an upload not over by then never will be
const LISTENED_S: f64 = 20.0; // heard this long, a site may start with its sound on
const TRACK_S: f64 = 5.0; // a page that blips as it loads has no place in a track to lose
const SETTLED_S: f64 = 10.0; // since it was left: a title until then is still the page's coming
const STIRRED_S: f64 = 10.0 * 60.0; // a page that changed its title with nobody looking is at something
const HTTPS_WAIT: Duration = Duration::from_secs(4); // for a site that never answers over https
const STOPPED: Duration = Duration::from_millis(150); // by then WebKit has said that a load is over, if it will
const CRASHES: usize = 2; // a page that stops more often than this in CRASH_WINDOW isn't loaded again
const CRASH_WINDOW: Duration = Duration::from_secs(60);
/// Other computers' files: opened by itself, a link to one tells them who you are.
const NEVER_OUT: [&str; 14] =
    ["smb", "cifs", "nfs", "sftp", "ftp", "ftps", "dav", "davs", "afp", "ssh", "telnet", "vnc", "rdp", "file"];
const WEB: [&str; 9] = ["http", "https", "file", "about", "data", "blob", "javascript", "webkit", "view-source"];

/// A page of Seek's own words, in place of a website's.
fn notice(title: &str, text: &str) -> String {
    format!(
        r#"<!doctype html><meta name="color-scheme" content="light dark"><title>{title}</title>
<body style="font:16px system-ui;display:grid;place-content:center;height:90vh;text-align:center">
<h1 style="font-size:22px;margin:0 0 .4em">{title}</h1><p style="margin:0;opacity:.7">{text}</p>"#
    )
}

impl Window {
    /// Its page, if it has none yet: as it was left, or its address. In turn,
    /// unless somebody is looking.
    pub fn wake(self: &Rc<Self>, tab: &Rc<Tab>) {
        if !tab.asleep() {
            return;
        }
        if pages::kind_of(&tab.url.get()).is_some() {
            self.show_native(tab);
        } else {
            self.ask_to_load(tab);
        }
    }

    /// To an address, as a page of Seek's own or a website's.
    pub fn go(self: &Rc<Self>, tab: &Rc<Tab>, url: &str) {
        tab.url.set(url.into());
        tab.reading.set(false);
        if pages::kind_of(url).is_some() {
            return self.show_native(tab);
        }
        self.drop_native(tab);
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
        let view = engine.view(Err(tab.profile.session()), &content);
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
        tab.say(None);
        tab.page.append(view);
        tab.view.set(Some(view.clone()));
        tab.here.set(String::new());
        // The tab may be in another window by then: `heard` asks it which.
        let heard = {
            let tab = Rc::downgrade(tab);
            move |v: &webkit::WebView| {
                let tab = tab.upgrade()?;
                let w = tab.window()?;
                tab.has(v).then_some((w, tab))
            }
        };
        view.connect_uri_notify(clone!(#[strong] heard, move |v| {
            let (uri, Some((w, tab))) = (v.uri().unwrap_or_default(), heard(v)) else { return };
            // A page on its way: its address shows when it's here.
            if !uri.is_empty() && origin(&uri) == origin(&tab.here.get()) {
                tab.here.set(uri.to_string());
                tab.url.set(uri.into());
                w.app.dusk.moved(&tab);
                w.changed(&tab);
            }
        }));
        view.connect_title_notify(clone!(#[strong] heard, move |v| {
            let (title, Some((w, tab))) = (v.title().unwrap_or_default(), heard(v)) else { return };
            if title.is_empty() && !tab.title.get().is_empty() && v.is_loading() {
                return; // a new page is on its way: the old name until it has one
            }
            if title != tab.title.get() && now() - tab.last_active.get() > SETTLED_S && !w.on_screen(&tab) {
                tab.stirred.set(now());
            }
            if !title.is_empty() && !tab.profile.private {
                tab.profile.history().borrow_mut().set_title(&tab.url.get(), &title);
            }
            tab.title.set(title.into());
            w.changed(&tab);
        }));
        view.connect_favicon_notify(clone!(#[strong] heard, move |v| if let Some((w, tab)) = heard(v) {
            tab.favicon.set(v.favicon());
            w.update_row(&tab);
        }));
        view.connect_is_playing_audio_notify(clone!(#[strong] heard, move |v| if let Some((w, tab)) = heard(v) {
            tab.quiet.set(false);
            w.listen_to(&tab);
            w.sounded(&tab);
        }));
        view.connect_is_loading_notify(clone!(#[strong] heard, move |v| if let Some((w, tab)) = heard(v) { w.update_progress(&tab) }));
        view.connect_estimated_load_progress_notify(clone!(#[strong] heard, move |v| if let Some((w, tab)) = heard(v) { w.step_progress(&tab) }));
        view.connect_is_web_process_responsive_notify(clone!(#[strong] heard, move |v| if let Some((w, tab)) = heard(v) { w.answering(&tab, v) }));
        view.connect_load_changed(clone!(#[strong] heard, move |v, event| if let Some((w, tab)) = heard(v) { w.load_changed(&tab, v, event) }));
        view.connect_load_failed(clone!(#[strong] heard, move |v, _, uri, error| heard(v).is_some_and(|(w, tab)| w.load_failed(&tab, v, uri, error))));
        view.connect_load_failed_with_tls_errors(clone!(#[strong] heard, move |v, uri, certificate, _| {
            if let Some((w, tab)) = heard(v) {
                w.not_proven(&tab, v, uri, certificate);
            }
            true
        }));
        view.connect_permission_request(clone!(#[strong] heard, move |v, request| {
            match heard(v) {
                Some((_, tab)) => permissions::asked(&tab, request),
                None => request.deny(),
            }
            true
        }));
        view.connect_enter_fullscreen(clone!(#[strong] heard, move |v| {
            if let Some((w, tab)) = heard(v) {
                w.page_fullscreen(Some(&tab));
            }
            false
        }));
        view.connect_leave_fullscreen(clone!(#[strong] heard, move |v| {
            if let Some((w, tab)) = heard(v) {
                if let Some(pair) = tab.pair.get() {
                    pair.solo(None);
                }
                w.page_fullscreen(None);
            }
            false
        }));
        view.connect_context_menu(clone!(#[strong] heard, move |v, menu, hit| {
            if let Some((w, tab)) = heard(v) {
                context::fill(&w, &tab, menu, hit);
            }
            false
        }));
        if let Some(found) = view.find_controller() {
            let find = clone!(#[weak] tab, #[upgrade_or] None, move || tab.window());
            found.connect_counted_matches(clone!(#[strong] find, move |_, n| if let Some(w) = find() { w.find.counted(n) }));
            found.connect_failed_to_find_text(move |_| if let Some(w) = find() { w.find.counted(0) });
        }
        view.connect_web_process_terminated(clone!(#[strong] heard, move |v, reason| {
            if reason != webkit::WebProcessTerminationReason::TerminatedByApi {
                if let Some((w, tab)) = heard(v) {
                    w.crashed(&tab, v);
                }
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
        view.connect_mouse_target_changed(clone!(#[strong] heard, move |v, hit, _| if let Some((w, _)) = heard(v) {
            w.show_link(hit.link_uri().filter(|_| hit.context_is_link()).as_deref());
        }));
        view.connect_create(clone!(#[strong] heard, move |v, action| {
            let (w, tab) = heard(v)?;
            Some(w.pop_up(&tab, v, action).upcast())
        }));
        // The page closed itself.
        view.connect_close(clone!(#[strong] heard, move |v| if let Some((w, tab)) = heard(v) { later(move || w.close_for_good(&tab)) }));
        view.connect_decide_policy(clone!(#[strong] heard, move |v, decision, kind| heard(v).is_some_and(|(w, tab)| w.decide(&tab, decision, kind))));
        // A mouse's own Back and Forward.
        let mouse = gtk::GestureClick::builder().button(0).propagation_phase(gtk::PropagationPhase::Capture).build();
        mouse.connect_pressed(clone!(#[weak] tab, move |g, _, _, _| {
            let back = match g.current_button() {
                8 => true,
                9 => false,
                _ => return,
            };
            g.set_state(gtk::EventSequenceState::Claimed);
            if let Some(w) = tab.window() {
                w.step(&tab, back);
            }
        }));
        view.add_controller(mouse);
        self.update_row(tab);
    }

    fn load_failed(self: &Rc<Self>, tab: &Rc<Tab>, v: &webkit::WebView, uri: &str, error: &glib::Error) -> bool {
        match tab.upgraded.get() {
            Some(plain) if uri.starts_with("https:") && self.plain_http(tab, v, &plain) => return true,
            Some(plain) if plain == uri => return true, // stopped by try_https: https is on its way
            _ => {}
        }
        let stopped = error.matches(webkit::NetworkError::Cancelled) || error.matches(webkit::PolicyError::FrameLoadInterruptedByPolicyChange);
        if stopped {
            if !v.is_loading() {
                self.stay(tab); // stopped, or it became a download
            }
        } else {
            self.say_failed(tab, v, uri, error.message());
        }
        self.page_came(tab, 0);
        self.app.release(tab);
        !stopped && uri.starts_with("http")
    }

    fn say_failed(self: &Rc<Self>, tab: &Rc<Tab>, v: &webkit::WebView, uri: &str, why: &str) {
        tab.asked.set(None);
        tab.url.set(uri.into());
        tab.here.set(uri.into()); // the page saying so takes its place
        if uri.starts_with("http") {
            tab.failed.set(true);
            tab.failing.set(true); // the page that says so is a load of its own
            v.load_alternate_html(&crate::app::failed(uri, why), uri, None);
        }
        self.changed(tab);
    }

    /// Stop loading. Where no page had come yet there is none to stay at, and WebKit
    /// may go on saying that it loads: a page says so, and tries again.
    pub fn stop(self: &Rc<Self>, tab: &Rc<Tab>) {
        let Some(v) = tab.view().filter(|v| v.is_loading()) else { return };
        v.stop_loading();
        let none = |v: &webkit::WebView| v.back_forward_list().is_none_or(|l| l.current_item().is_none());
        if !none(&v) {
            return;
        }
        let (w, url) = (self, tab.url.get());
        glib::timeout_add_local_once(STOPPED, clone!(#[weak] w, #[weak] tab, #[weak] v, move || {
            if tab.has(&v) && none(&v) && !tab.failed.get() && tab.url.get() == url {
                let mut view = v.clone();
                if v.is_loading() {
                    // Stopped before its process was there: that view shows nothing any more.
                    w.app.unfloat_if(&tab);
                    w.drop_view(&tab);
                    view = w.app.engine.view(Err(tab.profile.session()), &w.app.engine.content.for_host(&host_of(&url)));
                    w.adopt(&tab, &view);
                }
                w.say_failed(&tab, &view, &url, crate::app::STOPPED);
                w.app.release(&tab);
            }
        }));
    }

    /// Ask the page whether what plays in it is muted.
    pub fn listen_to(self: &Rc<Self>, tab: &Rc<Tab>) {
        let Some(view) = tab.view().filter(|v| v.is_playing_audio()) else { return };
        ask_page(&view, "__seek.quiet()", clone!(#[weak] tab, move |quiet| {
            if let Some(w) = tab.window().filter(|_| tab.view().is_some() && tab.quiet.replace(quiet) != quiet) {
                w.sounded(&tab);
            }
        }));
    }

    /// Ask the page whether it has a video to float.
    pub fn look_for_film(self: &Rc<Self>, tab: &Rc<Tab>) {
        let Some(view) = tab.view().filter(|_| !tab.floating.get()) else { return };
        ask_page(&view, "__seek.floats()", clone!(#[weak] tab, move |film| {
            if let Some(w) = tab.window().filter(|_| tab.view().is_some() && !tab.floating.get() && tab.film.replace(film) != film) {
                w.changed(&tab);
            }
        }));
    }

    /// You listen to a site: from now on it may start by itself, as in Brave. Until then
    /// WebKit holds it until a click, and YouTube tries again only seconds later.
    fn hear_out(self: &Rc<Self>, tab: &Rc<Tab>) {
        let (host, since) = (host_of(&tab.here.get()), tab.began.get());
        if tab.profile.private || host.is_empty() || self.app.sound_for(&host).is_some() {
            return;
        }
        let wait = std::time::Duration::from_secs_f64(LISTENED_S);
        glib::timeout_add_local_once(wait, clone!(#[weak(rename_to = app)] self.app, #[weak] tab, move || {
            if tab.began.get() == since && host_of(&tab.here.get()) == host && !tab.muted() && app.sound_for(&host).is_none() {
                app.let_sound(&host, true);
            }
        }));
    }

    fn sounded(self: &Rc<Self>, tab: &Rc<Tab>) {
        if tab.audible() && !tab.hushed.get() {
            tab.halted.set(false); // playing again, whoever started it
            if tab.began.get().is_none() {
                tab.began.set(Some(now()));
                self.hear_out(tab);
            }
        } else if tab.began.take().is_some_and(|since| now() - since >= TRACK_S) {
            tab.heard.set(now());
        }
        self.update_row(tab);
    }

    /// Its page stopped answering, or answers again. Only that page hangs: the window
    /// and the other tabs go on, and here is the way out.
    fn answering(self: &Rc<Self>, tab: &Rc<Tab>, v: &webkit::WebView) {
        if v.is_web_process_responsive() {
            if let Some(d) = tab.stuck.take() {
                d.close();
            }
            return;
        }
        if tab.stuck.get().is_some() || !self.on_screen(tab) {
            return;
        }
        let who = Some(host_of(&tab.here.get())).filter(|h| !h.is_empty()).unwrap_or("It".into());
        let text = format!("{who} has been busy for a while. You can wait, or stop it. Your other tabs aren't affected.");
        let answered = clone!(#[weak] tab, #[weak] v, move |yes| {
            tab.stuck.set(None);
            if yes == Some(true) && tab.has(&v) {
                v.terminate_web_process();
                let page = notice("You stopped this page", "It wasn't responding. Press Ctrl+R to load it again.");
                v.load_alternate_html(&page, &tab.url.get(), None);
            }
        });
        tab.stuck.set(ask_in(tab, "This page isn't responding", Some(&text), "Wait", "Stop Page", true, answered));
    }

    fn crashed(&self, tab: &Rc<Tab>, view: &webkit::WebView) {
        let often = tab.crashes.update(|all| {
            all.retain(|t| t.elapsed() < CRASH_WINDOW);
            all.push(Instant::now());
            all.len() > CRASHES
        });
        if often {
            tab.crashes.set(vec![]);
            let page = notice("This page keeps stopping", "Seek has stopped loading it. Press Ctrl+R to try again.");
            return view.load_alternate_html(&page, &tab.url.get(), None);
        }
        self.toast("This page stopped working, so it was reloaded");
        glib::timeout_add_local_once(Duration::from_millis(500), clone!(#[weak] view, move || view.reload()));
    }

    fn load_changed(self: &Rc<Self>, tab: &Rc<Tab>, v: &webkit::WebView, event: webkit::LoadEvent) {
        let uri = v.uri().unwrap_or_default();
        match event {
            webkit::LoadEvent::Started => {
                tab.failed.set(tab.failing.take()); // the first to start after a failure is what says so
                if self.other_way(tab, v, &uri) || self.try_https(tab, v, &uri) {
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
                tab.apps.set(None);
                tab.upgraded.set(None);
                tab.posting.set(false);
                self.app.tongue_came(tab);
                tab.film.set(false);
                tab.reading.set(false);
                tab.close_dialogs();
                tab.here.set(uri.to_string());
                let zoom = tab.profile.zoom_of(&host_of(&uri));
                if (v.zoom_level() - zoom).abs() > 1e-3 {
                    v.set_zoom_level(zoom);
                }
                tab.heard.set(0.0);
                tab.stirred.set(0.0);
                tab.began.set(None);
                if !uri.is_empty() {
                    tab.url.set(uri.into());
                }
                self.app.dusk.page_came(&self.app, tab);
                self.app.passwords().page_came(tab);
                self.page_came(tab, covers::AFTER_COMMIT_MS);
                later(clone!(#[weak] tab, #[weak] v, move || if tab.view().as_ref() == Some(&v) {
                    crate::calls::came(&tab);
                }));
            }
            webkit::LoadEvent::Finished => {
                self.app.engine.content.given(v);
                self.app.release(tab);
                self.page_came(tab, 0);
                self.app.passwords().page_done(tab);
                self.app.look_for_tongue(tab);
                self.follow_collect();
                if !tab.failed.get() && !tab.profile.private {
                    tab.profile.history().borrow_mut().visit(&uri, &v.title().unwrap_or_default(), false);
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
        if !uri.starts_with("http") || tab.floating.get() || content.view_blocks(v) == content.blocks(&host_of(uri)) {
            return false;
        }
        v.stop_loading();
        glib::idle_add_local_once(clone!(#[weak(rename_to = w)] self, #[weak] tab, #[weak] v, #[to_owned(rename_to = uri)] uri, move || {
            w.rebuild(&tab, &v, &uri);
        }));
        true
    }

    /// A new view for `uri` in the place of `v`, with its history.
    pub fn rebuild(self: &Rc<Self>, tab: &Rc<Tab>, v: &webkit::WebView, uri: &str) {
        if !tab.has(v) || self.app.find(tab.id).is_none() {
            return;
        }
        // In the floating window it comes home first.
        self.app.unfloat_if(tab);
        let state = tab.state_now();
        self.drop_view(tab);
        tab.url.set(uri.into());
        let view = self.app.engine.view(Err(tab.profile.session()), &self.app.engine.content.for_host(&host_of(uri)));
        self.adopt(tab, &view);
        if let Some(state) = state {
            view.restore_session_state(&webkit::WebViewSessionState::new(&glib::Bytes::from_owned(glib::base64_decode(&state))));
        }
        // The page it was at is there already: loaded anew it would be there twice.
        match view.back_forward_list().and_then(|l| l.current_item()).filter(|i| i.uri().as_deref() == Some(uri)) {
            Some(item) => view.go_to_back_forward_list_item(&item),
            None => view.load_uri(uri),
        }
    }

    /// An http page is asked for over https first (Settings). plain_http goes back
    /// to http when the site has none.
    fn try_https(self: &Rc<Self>, tab: &Rc<Tab>, v: &webkit::WebView, uri: &str) -> bool {
        let Some(parts) = links::split(uri).filter(|p| p.scheme == "http") else { return false };
        let host = parts.host().unwrap_or_default();
        let usual = matches!(parts.port(), Ok(None | Some(80)));
        if !usual || tab.posting.get() || !self.app.is_on("https_first") || is_local(&host) || tab.profile.http_only.get().contains(&host) {
            return false;
        }
        let rest = uri.split_once("://").map_or("", |s| s.1);
        let site = rest.find(['/', '?', '#']).map_or(rest, |i| &rest[..i]);
        let secure = format!("https://{}{}", site.strip_suffix(":80").unwrap_or(site), &rest[site.len()..]);
        tab.upgraded.set(Some(uri.into()));
        v.stop_loading();
        glib::idle_add_local_once(clone!(#[weak(rename_to = w)] self, #[weak] tab, #[weak] v, #[to_owned] uri, move || {
            if tab.has(&v) && tab.upgraded.get().as_deref() == Some(&uri) {
                v.load_uri(&secure);
                glib::timeout_add_local_once(HTTPS_WAIT, move || if v.is_loading() { w.plain_http(&tab, &v, &uri); });
            }
        }));
        true
    }

    /// https didn't work out for `uri`: it failed, or took too long.
    fn plain_http(&self, tab: &Rc<Tab>, v: &webkit::WebView, uri: &str) -> bool {
        if !tab.has(v) || tab.upgraded.get().as_deref() != Some(uri) {
            return false;
        }
        tab.upgraded.set(None);
        tab.profile.http_only.update(|all| all.insert(links::split(uri).and_then(|p| p.host()).unwrap_or_default()));
        v.load_uri(uri);
        true
    }

    /// The page that is there is still the one.
    fn stay(self: &Rc<Self>, tab: &Rc<Tab>) {
        tab.asked.set(None);
        let here = tab.here.get();
        if !here.is_empty() && here != tab.url.get() {
            tab.url.set(here);
        }
        self.app.release(tab);
        self.changed(tab);
    }

    /// A certificate that isn't valid: nothing loads until somebody says so.
    fn not_proven(self: &Rc<Self>, tab: &Rc<Tab>, v: &webkit::WebView, uri: &str, certificate: &gtk::gio::TlsCertificate) {
        if tab.upgraded.get().is_some_and(|plain| self.plain_http(tab, v, &plain)) {
            return; // http was asked for, not this
        }
        let host = links::split(uri).and_then(|p| p.host()).unwrap_or_else(|| uri.into());
        v.stop_loading();
        let answered = clone!(#[weak] tab, #[weak] v, #[strong] certificate, #[strong] host, #[to_owned] uri, move |yes| {
            let Some(w) = tab.window().filter(|_| tab.has(&v)) else { return };
            w.app.release(&tab); // WebKit says no more about it
            if yes == Some(true) {
                tab.profile.session().allow_tls_certificate_for_host(&certificate, &host);
                tab.asked.set(Some(uri.clone()));
                tab.url.set(uri.clone());
                v.load_uri(&uri);
            } else {
                w.stay(&tab);
            }
        });
        let text = "Its certificate isn't valid, so someone could be reading or changing what you send it. Continue only if you know this \
                    site, like a device on your own network.";
        ask_in(tab, &format!("{host} isn't proving who it is"), Some(text), "Go Back", "Continue Anyway", true, answered);
    }

    /// The link that opened this tab was a file, which is being written: back to
    /// where it was. Any sooner, and the download would go with the tab.
    pub fn only_a_download(self: &Rc<Self>, tab: &Rc<Tab>) {
        let Some(opener) = tab.brought_by.get() else { return };
        if tab.here.get() == "about:blank" {
            if let Some(opener) = opener.upgrade().filter(|o| self.has(o) && self.active().is_some_and(|a| Rc::ptr_eq(&a, tab))) {
                self.select(&opener);
            }
            self.close_without_trace(tab);
        }
    }

    /// The page `opener` opens a tab: its process is the new page's too.
    fn pop_up(self: &Rc<Self>, opener: &Rc<Tab>, v: &webkit::WebView, action: &webkit::NavigationAction) -> webkit::WebView {
        if let Some(main) = self.mains() {
            let view = main.pop_up_in(opener, v, action, None);
            main.win.present();
            return view;
        }
        let after = self.peek_opens(opener, action.clone().navigation_type() == webkit::NavigationType::LinkClicked);
        self.pop_up_in(opener, v, action, Some(&after))
    }

    fn pop_up_in(self: &Rc<Self>, opener: &Rc<Tab>, v: &webkit::WebView, action: &webkit::NavigationAction, after: Option<&Rc<Tab>>) -> webkit::WebView {
        let uri = action.clone().request().and_then(|r| r.uri()).unwrap_or_default();
        let engine = &self.app.engine;
        let view = engine.view(Ok(v), &engine.content.for_host(&host_of(&uri)));
        // Blank until its page comes: until then the opener can write in it.
        let tab = self.add(&json!({"url": "about:blank", "title": "", "pinned": false}), after);
        self.refresh_rows(true);
        self.adopt(&tab, &view);
        tab.here.set("about:blank".into());
        if !uri.is_empty() && uri != "about:blank" {
            tab.brought_by.set(Some(Rc::downgrade(opener)));
        }
        let mut kin = opener.kin.get();
        if kin.is_empty() {
            kin.push(Rc::downgrade(opener));
        }
        kin.push(Rc::downgrade(&tab));
        for t in kin.iter().filter_map(Weak::upgrade) {
            t.kin.set(kin.clone());
        }
        tab.tied.set(Some(Rc::downgrade(opener))); // until its page says otherwise
        self.show_tab(&tab);
        view
    }

    fn decide(self: &Rc<Self>, tab: &Rc<Tab>, decision: &webkit::PolicyDecision, kind: webkit::PolicyDecisionType) -> bool {
        if kind == webkit::PolicyDecisionType::Response {
            let response = decision.downcast_ref::<webkit::ResponsePolicyDecision>();
            let web = |r: &webkit::ResponsePolicyDecision| r.response().and_then(|r| r.uri()).is_some_and(|u| u.starts_with("http"));
            let file = response.is_some_and(|r| !r.is_mime_type_supported() && web(r));
            if file {
                decision.download();
            }
            return file;
        }
        let action = decision.downcast_ref::<webkit::NavigationPolicyDecision>().and_then(|d| d.navigation_action());
        let Some(action) = action else { return false };
        let Some(request) = action.request() else { return false };
        let uri = request.uri().unwrap_or_default();
        let scheme = uri.split(':').next().unwrap_or("").to_lowercase();
        if scheme == "seek" {
            decision.ignore(); // a website has no business opening Seek's pages
            return true;
        }
        tab.posting.set(request.http_method().is_some_and(|m| m == "POST"));
        if tab.posting.get() || action.navigation_type() == webkit::NavigationType::FormSubmitted {
            self.app.passwords().form_sent(tab);
        }
        if !WEB.contains(&scheme.as_str()) {
            self.ask_outside(tab, &uri, &scheme, action.is_user_gesture());
            decision.ignore();
            return true;
        }
        // A link click, in this page or for a new window (target=_blank).
        // Not as the tabs of last time come back.
        let sound = action.navigation_type() != webkit::NavigationType::BackForward && self.app.sound_for(&host_of(&uri)) == Some(true);
        let go = || {
            if sound {
                decision.use_with_policies(&webkit::WebsitePolicies::builder().autoplay(webkit::AutoplayPolicy::Allow).build());
            }
            sound
        };
        if action.navigation_type() != webkit::NavigationType::LinkClicked {
            return go();
        }
        let held = gdk::ModifierType::from_bits_truncate(action.modifiers());
        let shift = held.contains(gdk::ModifierType::SHIFT_MASK);
        if action.mouse_button() == 2 || held.contains(gdk::ModifierType::CONTROL_MASK) {
            self.open_from(&uri, tab, shift);
        } else if held.contains(gdk::ModifierType::ALT_MASK) {
            self.open_beside(&uri, tab);
        } else if shift && self.app.is_on("peek") {
            self.peek_at(&uri, tab);
        } else if shift {
            self.open_after(&uri, Some(tab), true);
        } else {
            return go();
        }
        decision.ignore();
        true
    }

    /// A link another app opens. The site is asked about by name first: any page, or
    /// an ad in it, can send one.
    fn ask_outside(self: &Rc<Self>, tab: &Rc<Tab>, uri: &str, scheme: &str, gesture: bool) {
        if NEVER_OUT.contains(&scheme) || uri.is_empty() {
            return;
        }
        if scheme == "mailto" && gesture {
            return self.open_outside(uri, scheme);
        }
        // Refused before for this page, unless this one was clicked; or asked now.
        if tab.apps.get() == Some(true) || tab.apps.get() == Some(false) && !gesture {
            return;
        }
        let Some(app) = gtk::gio::AppInfo::default_for_uri_scheme(scheme) else {
            if gesture {
                self.toast(&format!("No app opens {scheme}: links"));
            }
            return;
        };
        tab.apps.set(Some(true));
        let who = Some(host_of(&tab.here.get())).filter(|h| !h.is_empty()).unwrap_or("This page".into());
        let w = self;
        let answered = clone!(#[weak] w, #[weak] tab, #[to_owned] uri, #[to_owned] scheme, move |yes| {
            tab.apps.set(if yes == Some(true) { None } else { Some(false) });
            if yes == Some(true) {
                w.open_outside(&uri, &scheme);
            }
        });
        ask_in(tab, &format!("Open {}?", app.display_name()), Some(&format!("{who} wants to open a link in it.")), "Cancel", "Open", false, answered);
    }

    fn open_outside(self: &Rc<Self>, uri: &str, scheme: &str) {
        let (w, scheme) = (self, scheme.to_string());
        gtk::UriLauncher::new(uri).launch(Some(&self.win), None::<&gtk::gio::Cancellable>, clone!(#[weak] w, move |said| if said.is_err() {
            w.toast(&format!("No app opens {scheme}: links"));
        }));
    }

    /// Somebody said so.
    pub async fn put_to_sleep(self: Rc<Self>, tab: Rc<Tab>) {
        self.sleep(tab, false).await;
    }

    // -- sleeping and going -------------------------------------------------------------

    /// Whether this tab can't be put to sleep by itself: waking it couldn't give
    /// back what it is in the middle of.
    pub fn keeps_awake(&self, tab: &Rc<Tab>) -> bool {
        let Some(v) = tab.view() else { return false };
        let off = webkit::MediaCaptureState::None;
        let captures = [v.camera_capture_state(), v.microphone_capture_state(), v.display_capture_state()];
        let kin: Vec<_> = tab.kin.get().iter().filter_map(Weak::upgrade).filter(|t| !Rc::ptr_eq(t, tab)).collect();
        let sending = |since: &Option<Instant>| since.is_some_and(|s| s.elapsed() < SENDING);
        self.on_screen(tab)
            || tab.pinned.get()
            || self.app.kept_awake(tab)
            || tab.floating.get()
            || !tab.dialogs.get().is_empty()
            || tab.halted.get()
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
        if tab.floating.get() {
            return;
        }
        covers::save(&tab, &view).await;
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
        tab.close_dialogs();
        let Some(view) = tab.view.take() else { return };
        self.app.tongue_went(tab);
        tab.going.set(Default::default());
        tab.began.set(None);
        tab.halted.set(false);
        tab.hushed.set(false);
        if view.parent().as_ref() == Some(tab.page.upcast_ref()) {
            tab.page.remove(&view);
        }
        tab.say(Some(&glib::markup_escape_text(&tab.shown_title())));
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
        self.app.engine.content.calling.tab_went();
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
}

pub fn run(view: &webkit::WebView, script: &str) {
    view.evaluate_javascript(script, Some(WORLD), None, None::<&gtk::gio::Cancellable>, |_| {});
}

/// What the page answers to a yes-or-no question; no when it can't.
pub fn ask_page(view: &webkit::WebView, script: &str, said: impl FnOnce(bool) + 'static) {
    let none = None::<&gtk::gio::Cancellable>;
    view.evaluate_javascript(script, Some(WORLD), None, none, move |v| said(v.is_ok_and(|v| v.to_boolean())));
}
