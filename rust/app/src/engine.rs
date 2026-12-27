//! Everything between Seek and WebKit: the network session, the helper in each
//! page's process, and the settings every view shares.

use gtk::{glib, glib::prelude::*};
use seek_core::storage::{self, Folders};
use seek_core::{address, names, url};
use std::path::Path;
use std::rc::Rc;

use crate::content::Content;
use crate::shield::{beside, Shield};

pub const WORLD: &str = "seek"; // Seek's own scripts run apart from the page's
/// A page process starts giving memory back past a third of this, and gives all
/// it can past half.
const PAGE_MEMORY_MB: u32 = 512;

pub struct Engine {
    context: webkit::WebContext,
    session: webkit::NetworkSession,
    pub content: Content,
    settings: webkit::Settings,
}

impl Engine {
    pub fn new(folders: &Folders, settings: &storage::Settings, shield: Rc<Shield>) -> Self {
        let on = |key: &str| settings.values.get(key) == Some(&true.into());

        let mut limits = webkit::MemoryPressureSettings::new();
        limits.set_memory_limit(PAGE_MEMORY_MB);
        let context = webkit::WebContext::builder().memory_pressure_settings(&limits).build();
        help_pages(&context, &shield.pages());
        context.set_cache_model(webkit::CacheModel::WebBrowser);
        context.set_spell_checking_enabled(true);
        let languages = glib::language_names();
        let mut languages: Vec<&str> = languages.iter().map(|l| l.as_str()).filter(|l| !l.contains('.') && *l != "C").collect();
        languages.truncate(2);
        context.set_spell_checking_languages(if languages.is_empty() { &["en_US"] } else { &languages });

        let text = |p: std::path::PathBuf| p.to_string_lossy().into_owned();
        let session = webkit::NetworkSession::new(Some(&text(folders.data.join("web"))), Some(&text(folders.cache.join("web"))));
        session.set_itp_enabled(true); // Intelligent Tracking Prevention
        if let Some(data) = session.website_data_manager() {
            data.set_favicons_enabled(true);
        }
        if let Some(cookies) = session.cookie_manager() {
            cookies.set_persistent_storage(&text(folders.data.join("cookies.sqlite")), webkit::CookiePersistentStorage::Sqlite);
            cookies.set_accept_policy(if on("block_third_party_cookies") {
                webkit::CookieAcceptPolicy::NoThirdParty
            } else {
                webkit::CookieAcceptPolicy::Always
            });
        }
        session.connect_download_started(|_, download| {
            download.connect_decide_destination(|d, name| {
                let folder = glib::user_special_dir(glib::UserDirectory::Downloads).unwrap_or_else(glib::home_dir);
                d.set_destination(&storage::download_path(&folder, name).to_string_lossy());
                true
            });
        });

        let shared = webkit::Settings::new();
        shared.set_enable_developer_extras(true);
        shared.set_enable_smooth_scrolling(on("smooth_scrolling"));
        shared.set_enable_back_forward_navigation_gestures(true); // two-finger swipe
        shared.set_javascript_can_open_windows_automatically(false);
        shared.set_enable_webrtc(true);
        shared.set_enable_media_stream(true);
        shared.set_enable_encrypted_media(true);
        shared.set_media_playback_requires_user_gesture(false);
        shared.set_minimum_font_size(settings.values.get("smallest_text").and_then(|n| n.as_u64()).unwrap_or(0) as u32);
        let content = Content::new(shield, on("block_ads"), on("camera"));
        Self { context, session, content, settings: shared }
    }

    /// `related`: the page that opens this one, whose session and process it shares.
    pub fn view(&self, related: Option<&webkit::WebView>, content: &webkit::UserContentManager) -> webkit::WebView {
        let view = webkit::WebView::builder().settings(&self.settings).user_content_manager(content).vexpand(true);
        match related {
            Some(related) => view.related_view(related),
            None => view.network_session(&self.session).web_context(&self.context),
        }
        .build()
    }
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

pub fn host_of(address: &str) -> String {
    let host = url::split(address).and_then(|s| s.host()).unwrap_or_default();
    host.strip_prefix("www.").map(Into::into).unwrap_or(host)
}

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
    let base = soup::tld_get_base_domain(&host).map(String::from).unwrap_or_else(|_| host.clone());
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
