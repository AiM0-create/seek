//! Which folder a download goes in: its site's, else its kind's inside the
//! Downloads folder, else that folder itself.

use serde_json::{json, Map, Value};
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

type Values = Map<String, Value>;

pub const KINDS: [&str; 6] = ["Pictures", "Videos", "Music", "Documents", "Archives", "Apps"];
// What the desktop calls an archive, or nothing in particular.
const APPS: [&str; 11] = [".deb", ".rpm", ".appimage", ".flatpakref", ".flatpak", ".snap", ".exe", ".msi", ".dmg", ".pkg", ".apk"];

/// One of KINDS by the file's name, which is what it is opened by.
pub fn is_app(name: &str) -> bool {
    let name = name.to_lowercase();
    APPS.iter().any(|end| name.ends_with(end))
}

/// And by the icon the desktop gives files like it.
pub fn kind_of_icon(icon: &str) -> &'static str {
    match icon {
        "image-x-generic" => "Pictures",
        "video-x-generic" => "Videos",
        "audio-x-generic" => "Music",
        "x-office-document" | "x-office-spreadsheet" | "x-office-presentation" | "text-x-generic" => "Documents",
        "package-x-generic" => "Archives",
        _ => "",
    }
}

/// {site: folder}, without trusting the file they were kept in.
pub fn rules(settings: &Values) -> BTreeMap<String, String> {
    let kept = settings.get("downloads_sites").and_then(Value::as_object).into_iter().flatten();
    kept.filter_map(|(k, v)| Some((k.clone(), v.as_str()?.to_string()))).filter(|(k, v)| !k.is_empty() && v.starts_with('/')).collect()
}

/// The site with a folder that `host` belongs to, or "": drive.google.com is
/// google.com's too, unless it has its own.
pub fn site_for(settings: &Values, host: &str) -> String {
    let of = rules(settings);
    let mut host = host;
    while !host.is_empty() {
        if of.contains_key(host) {
            return host.into();
        }
        host = host.split_once('.').map_or("", |(_, rest)| rest);
    }
    String::new()
}

/// What downloads_sites is with a folder for a site; None takes it away.
pub fn with_site(settings: &Values, host: &str, folder: Option<&str>) -> Value {
    let mut now = rules(settings);
    match folder {
        Some(folder) => now.insert(host.into(), folder.into()),
        None => now.remove(host),
    };
    json!(now)
}

pub fn general(settings: &Values, desktops: &Path) -> PathBuf {
    let chosen = settings.get("downloads_folder").and_then(Value::as_str).unwrap_or("");
    if !chosen.is_empty() && Path::new(chosen).is_dir() { chosen.into() } else { desktops.into() }
}

/// (folder, the site whose folder is missing or ""). `hosts`: the page's first,
/// then the file's own. A folder that was chosen is never made anew: it may be on
/// a disk that isn't there now.
pub fn place(settings: &Values, desktops: &Path, hosts: &[String], kind: &str) -> (PathBuf, String) {
    let mut missing = String::new();
    if let Some(site) = hosts.iter().map(|h| site_for(settings, h)).find(|s| !s.is_empty()) {
        let folder = PathBuf::from(&rules(settings)[&site]);
        if folder.is_dir() {
            return (folder, String::new());
        }
        missing = site;
    }
    let folder = general(settings, desktops);
    let sorted = settings.get("downloads_by_kind") == Some(&Value::Bool(true)) && !kind.is_empty();
    (if sorted { folder.join(kind) } else { folder }, missing)
}

pub fn short(folder: &str) -> String {
    let home = std::env::var("HOME").unwrap_or_default();
    match folder.strip_prefix(&home) {
        Some(rest) if !home.is_empty() && rest.starts_with('/') => format!("~{rest}"),
        _ => folder.into(),
    }
}
