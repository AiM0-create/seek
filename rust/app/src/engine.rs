//! Everything between Seek and WebKit: the network session, the helper in each
//! page's process, and the settings every view shares.

use gtk::{glib, glib::prelude::*};
use seek_core::storage;
use seek_core::{address, memory, names, url};
use std::cell::{Cell, OnceCell};
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::time::Duration;

use crate::content::Content;
use crate::shield::{beside, Shield};

pub const WORLD: &str = "seek"; // Seek's own scripts run apart from the page's
/// A page process starts giving memory back past a third of this, and gives all
/// it can past half: its pictures, its compiled scripts and what is drawn just
/// off the screen, again and again for as long as it stays there. 512 MB had the
/// big sites do that all the time. What all pages hold is sleeper.rs's to keep.
const PAGE_MEMORY_MB: u64 = 2048;
const DICTIONARIES: Duration = Duration::from_secs(2); // after the first page began

pub struct Engine {
    context: OnceCell<webkit::WebContext>,
    scripts: PathBuf,
    pub content: Content,
    settings: OnceCell<webkit::Settings>,
    smooth: Cell<bool>,
    smallest: Cell<u32>,
}

impl Engine {
    pub fn new(settings: &storage::Settings, shield: Rc<Shield>) -> Self {
        let on = |key: &str| settings.values.get(key) == Some(&true.into());

        let scripts = shield.pages();
        let content = Content::new(shield, on("block_ads"), on("camera"));
        let smallest = settings.values.get("smallest_text").and_then(|n| n.as_u64()).unwrap_or(0) as u32;
        Self { context: OnceCell::new(), scripts: scripts.to_path_buf(), content, settings: OnceCell::new(), smooth: on("smooth_wheel").into(), smallest: smallest.into() }
    }

    fn context(&self) -> &webkit::WebContext {
        self.context.get_or_init(|| {
            let mut limits = webkit::MemoryPressureSettings::new();
            limits.set_memory_limit(PAGE_MEMORY_MB.min(memory::whole_mb() / 4).max(512) as u32);
            let context = webkit::WebContext::builder().memory_pressure_settings(&limits).build();
            help_pages(&context, &self.scripts);
            context.set_cache_model(webkit::CacheModel::WebBrowser);
            context
        })
    }

    /// What every page is shown with, made with the first page or the first key typed for
    /// one: WebKit starts the graphics with it, which takes 28 MB, and the dictionaries 4.
    /// A window with no page does without, as Search's does.
    pub fn settings(&self) -> &webkit::Settings {
        self.settings.get_or_init(|| {
            let shared = webkit::Settings::new();
            shared.set_enable_developer_extras(true);
            shared.set_enable_smooth_scrolling(self.smooth.get());
            shared.set_enable_back_forward_navigation_gestures(true); // two-finger swipe
            shared.set_javascript_can_open_windows_automatically(false);
            shared.set_enable_webrtc(true);
            shared.set_enable_media_stream(true);
            shared.set_enable_encrypted_media(true);
            shared.set_media_playback_requires_user_gesture(false);
            shared.set_minimum_font_size(self.smallest.get());
            let context = self.context().clone();
            glib::timeout_add_local_once(DICTIONARIES, move || spell(&context));
            shared
        })
    }

    pub fn smooth(&self, on: bool) {
        self.smooth.set(on);
        if let Some(s) = self.settings.get() {
            s.set_enable_smooth_scrolling(on);
        }
    }

    pub fn smallest(&self, size: u32) {
        self.smallest.set(size);
        if let Some(s) = self.settings.get() {
            s.set_minimum_font_size(size);
        }
    }

    /// `from`: the page that opens this one, whose session and process it shares; or
    /// the session.
    pub fn view(&self, from: Result<&webkit::WebView, &webkit::NetworkSession>, content: &webkit::UserContentManager) -> webkit::WebView {
        let view = webkit::WebView::builder().settings(self.settings()).user_content_manager(content).vexpand(true);
        match from {
            Ok(related) => view.related_view(related),
            Err(session) => view.network_session(session).web_context(self.context()),
        }
        .build()
    }
}

fn spell(context: &webkit::WebContext) {
    context.set_spell_checking_enabled(true);
    let languages = glib::language_names();
    let mut languages: Vec<&str> = languages.iter().map(|l| l.as_str()).filter(|l| !l.contains('.') && *l != "C").collect();
    languages.truncate(2);
    context.set_spell_checking_languages(if languages.is_empty() { &["en_US"] } else { &languages });
}

/// Every page's process gets the helper that runs the filter lists' scripts
/// (page-helper), and may read `scripts`, where they are.
fn help_pages(context: &webkit::WebContext, scripts: &Path) {
    let Some(helper) = beside("page-helper/target/release/libseek_page.so") else { return };
    let Some(folder) = helper.parent().map(Path::to_path_buf) else { return };
    context.add_path_to_sandbox(&folder, true);
    context.add_path_to_sandbox(scripts, true);
    let scripts = scripts.to_string_lossy().to_variant();
    context.connect_initialize_web_process_extensions(move |context| {
        context.set_web_process_extensions_directory(&folder.to_string_lossy());
        context.set_web_process_extensions_initialization_user_data(&scripts);
    });
}

/// An address if what was typed is one, else a search for it, on a site when it
/// starts with one's keyword. (address, whether it's a search)
pub fn address_for(text: &str, settings: &storage::Settings) -> (String, bool) {
    let text = text.trim();
    let path = match text.strip_prefix("~/") {
        Some(rest) => glib::home_dir().join(rest),
        None => Path::new(text).into(),
    };
    if path.is_absolute() && path.exists() {
        if let Ok(uri) = glib::filename_to_uri(&path, None) {
            return (uri.into(), false);
        }
    }
    if let Some(url) = address::parse(text) {
        return (url, false);
    }
    match address::keyword(text) {
        Some((site, words)) => (site.url(&words), true),
        None => (settings.search_url(text), true),
    }
}

pub use seek_core::url::host_of;

/// The part of an address a page can't change without another page coming.
pub fn origin(address: &str) -> Option<(String, String)> {
    url::split(address).map(|p| (p.scheme.clone(), p.netloc.to_string()))
}

/// (before, name, after) of an address when nobody is editing it: the name is
/// the part that says whose it is.
pub fn at_rest(address: &str) -> (String, String, String) {
    let whole = || (String::new(), seek_core::history::bare(address).to_string(), String::new());
    let Some(p) = url::split(address).filter(|p| p.scheme == "http" || p.scheme == "https") else { return whole() };
    let (Some(host), Ok(port)) = (p.host(), p.port()) else { return whole() };
    let mut host = names::ascii_of(&host);
    if host.matches('.').count() >= 2 {
        host = host.strip_prefix("www.").map(Into::into).unwrap_or(host);
    }
    // The same labels as shown: the name is the last few, in any alphabet.
    let base = base_domain(&host);
    let shown = names::display(&host);
    let labels: Vec<_> = shown.split('.').collect();
    let (before, name) = labels.split_at(labels.len().saturating_sub(base.matches('.').count() + 1));
    let mut after = port.filter(|&n| n != 0).map(|n| format!(":{n}")).unwrap_or_default();
    after += if p.path == "/" { "" } else { p.path };
    if !p.query.is_empty() {
        after += &format!("?{}", p.query);
    }
    let before = before.join(".");
    (if before.is_empty() { before } else { before + "." }, name.join("."), after)
}

/// The letter a tab shows without a favicon, or None for a globe.
pub fn letter(address: &str, title: &str) -> Option<String> {
    let host = host_of(address);
    let is_ip = host.contains(':') || host.bytes().all(|b| b.is_ascii_digit() || b == b'.');
    if !host.is_empty() && host != "localhost" && !is_ip {
        return host.chars().next().map(|c| c.to_uppercase().collect());
    }
    title.chars().find(|c| c.is_alphabetic()).map(|c| c.to_uppercase().collect())
}

/// example.co.uk of www.example.co.uk; the host itself if it has none.
pub fn base_domain(host: &str) -> String {
    // Not soup::tld_get_base_domain: what libsoup says is the end of the name it was
    // given, which the binding has freed by the time it reads it.
    let Ok(name) = std::ffi::CString::new(host) else { return host.into() };
    let mut error = std::ptr::null_mut();
    unsafe {
        let base = soup::ffi::soup_tld_get_base_domain(name.as_ptr(), &mut error);
        if !error.is_null() {
            glib::ffi::g_error_free(error);
        }
        if base.is_null() { host.into() } else { std::ffi::CStr::from_ptr(base).to_string_lossy().into_owned() }
    }
}
