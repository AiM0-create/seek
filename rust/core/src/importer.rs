//! Bringing things over from Brave, and from Chrome, Edge and Chromium, which keep
//! theirs the same way.
//!
//! Nothing here writes to the other browser's folder or follows a link out of it.
//! Passwords are counted without their key, and read only when they're asked for. A
//! database is copied, with what was written last still in its -wal file, and the
//! copy is read.

use crate::bookmarks::Node;
use crate::history::{now, page_key, Row};
use crate::passwords::{place, Found};
use crate::storage::fresh_id;
use aes::cipher::{Block, BlockCipherDecrypt, KeyInit};
use hmac::{Hmac, Mac};
use rusqlite::{types::ValueRef, Connection};
use serde_json::Value;
use std::collections::{BTreeMap, HashMap, HashSet};
use std::fs;
use std::os::unix::fs::DirBuilderExt;
use std::path::{Path, PathBuf};

const BROWSERS: [(&str, &[&str]); 4] = [
    ("Brave", &[
        ".config/BraveSoftware/Brave-Browser",
        ".var/app/com.brave.Browser/config/BraveSoftware/Brave-Browser",
        "snap/brave/current/.config/BraveSoftware/Brave-Browser",
    ]),
    ("Chrome", &[".config/google-chrome", ".var/app/com.google.Chrome/config/google-chrome"]),
    ("Edge", &[".config/microsoft-edge", ".var/app/com.microsoft.Edge/config/microsoft-edge"]),
    ("Chromium", &[".config/chromium", "snap/chromium/common/chromium", ".var/app/org.chromium.Chromium/config/chromium"]),
];
const JSON_MOST: u64 = 64 << 20;
const HISTORY_MOST: i64 = 3000;
const TABS_MOST: usize = 300;
const SINCE_1601: f64 = 11644473600.0;

#[derive(Clone, Debug, PartialEq)]
pub struct Profile {
    pub browser: &'static str,
    root: PathBuf,
    path: PathBuf,
    pub name: String,
    /// What was brought from it is remembered by.
    pub key: String,
}

/// `path` if it's an ordinary file inside `root`.
fn safe(root: &Path, path: &Path, most: Option<u64>) -> Option<PathBuf> {
    let info = fs::symlink_metadata(path).ok()?;
    let fits = info.is_file() && most.is_none_or(|m| info.len() <= m);
    (fits && path.canonicalize().ok()?.starts_with(root.canonicalize().ok()?)).then(|| path.into())
}

fn json(root: &Path, path: &Path) -> Option<Value> {
    serde_json::from_slice(&fs::read(safe(root, path, Some(JSON_MOST))?).ok()?).ok()
}

/// Every profile of every browser there is, the usual one of each first.
pub fn profiles(home: &Path) -> Vec<Profile> {
    let mut out: Vec<Profile> = vec![];
    for (browser, places) in BROWSERS {
        // Every place it may be: a snap or Flatpak browser can leave an empty folder
        // where the ordinary one would keep its profiles.
        for root in places.iter().map(|p| home.join(p)).filter(|p| p.is_dir()) {
            let taken: HashSet<_> = out.iter().map(|p| p.key.clone()).collect();
            out.extend(profiles_in(browser, &root, &taken));
        }
    }
    out
}

fn profiles_in(browser: &'static str, root: &Path, taken: &HashSet<String>) -> Vec<Profile> {
    let state = json(root, &root.join("Local State")).unwrap_or_default();
    let info = &state["profile"];
    let Ok(inside) = fs::read_dir(root) else { return vec![] };
    let mut folders: Vec<_> = inside.flatten().filter(|e| e.file_type().is_ok_and(|t| t.is_dir())).map(|e| e.path()).collect();
    folders.sort();
    let mut found = vec![];
    for path in folders {
        let Some(base) = path.file_name().and_then(|n| n.to_str()).map(String::from) else { continue };
        if base == "Guest Profile" || base == "System Profile" || !["Bookmarks", "History"].iter().any(|f| path.join(f).exists()) {
            continue;
        }
        let name = info["info_cache"][&base]["name"].as_str().filter(|n| !n.is_empty()).unwrap_or(&base).to_string();
        let mut key = format!("{browser}/{base}");
        if taken.contains(&key) {
            key += &format!(" ({})", root.display()); // the same browser, installed twice
        }
        found.push((Some(base.as_str()) != info["last_used"].as_str(), Profile { browser, root: root.into(), path, name, key }));
    }
    found.sort_by_key(|p| p.0);
    found.into_iter().map(|p| p.1).collect()
}

/// The bar's bookmarks at the top, then Other and Mobile as folders.
pub fn read_bookmarks(profile: &Profile) -> Vec<Node> {
    fn read(nodes: &Value, depth: usize) -> Vec<Node> {
        let mut out = vec![];
        for n in nodes.as_array().filter(|_| depth < 64).into_iter().flatten() {
            let name = n["name"].as_str().unwrap_or("");
            if n["type"] == "folder" {
                out.push(Node::folder(name, read(&n["children"], depth + 1)));
            } else if let Some(url) = n["url"].as_str().filter(|u| is_web(u)) {
                out.push(Node::page(name, url));
            }
        }
        out
    }
    let data = json(&profile.root, &profile.path.join("Bookmarks")).unwrap_or_default();
    let under = |key: &str| read(&data["roots"][key]["children"], 0);
    let mut out = under("bookmark_bar");
    for (key, name) in [("other", "Other"), ("synced", "Mobile")] {
        let children = under(key);
        if !children.is_empty() {
            out.push(Node::folder(name, children));
        }
    }
    out
}

fn is_web(url: &str) -> bool {
    url.starts_with("http://") || url.starts_with("https://")
}

pub fn count_bookmarks(nodes: &[Node]) -> usize {
    nodes.iter().map(|n| if n.is_folder() { count_bookmarks(n.children()) } else { 1 }).sum()
}

struct Temporary(PathBuf);

impl Drop for Temporary {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

/// ask(db) of a copy of one of the profile's databases; the empty answer if it can't
/// be read.
fn rows<T: Default>(profile: &Profile, name: &str, ask: impl FnOnce(&Connection) -> rusqlite::Result<T>) -> T {
    let Some(source) = safe(&profile.root, &profile.path.join(name), None) else { return T::default() };
    let read = || -> Option<T> {
        let tmp = Temporary(std::env::temp_dir().join(format!("seek-import-{}", fresh_id())));
        fs::DirBuilder::new().mode(0o700).create(&tmp.0).ok()?;
        let copy = tmp.0.join("copy");
        fs::copy(&source, &copy).ok()?;
        for end in ["-wal", "-shm"] {
            let beside = |p: &Path| PathBuf::from(format!("{}{end}", p.display()));
            if let Some(extra) = safe(&profile.root, &beside(&source), None) {
                fs::copy(extra, beside(&copy)).ok()?;
            }
        }
        ask(&Connection::open(copy).ok()?).ok()
    };
    read().unwrap_or_default()
}

/// What was visited, the latest first.
pub fn read_history(profile: &Profile) -> Vec<Row> {
    let found: Vec<(Option<String>, Option<String>, i64, i64)> = rows(profile, "History", |db| {
        let mut ask = db.prepare(
            "SELECT url, title, visit_count, last_visit_time FROM urls WHERE hidden=0 AND visit_count>0 \
             ORDER BY last_visit_time DESC LIMIT ?",
        )?;
        let all = ask.query_map([HISTORY_MOST], |r| Ok((text(r.get_ref(0)?), text(r.get_ref(1)?), r.get(2)?, r.get(3)?)))?;
        Ok(all.flatten().collect())
    });
    let now = now();
    let when = |w: i64| (w as f64 / 1e6 - SINCE_1601).max(0.0).min(now);
    found.into_iter().filter_map(|(u, t, n, w)| Some((u.filter(|u| is_web(u) && page_key(u).is_some())?, t.unwrap_or_default(), n, when(w)))).collect()
}

fn text(value: ValueRef) -> Option<String> {
    value.as_str().ok().map(String::from)
}

// -- passwords ----------------------------------------------------------------------

const LOGINS: [&str; 2] = ["Login Data", "Login Data For Account"];
const LOGIN_ROWS: &str = "FROM logins WHERE blacklisted_by_user = 0 AND length(password_value) > 0";

/// How many there are. Needs no key, and reads none of them.
pub fn count_passwords(profile: &Profile) -> usize {
    let count = |name: &&str| rows(profile, name, |db| db.query_row(&format!("SELECT COUNT(*) {LOGIN_ROWS}"), [], |r| r.get::<_, i64>(0)));
    LOGINS.iter().map(count).sum::<i64>() as usize
}

/// What a browser's keyring entry is found by.
pub fn keyring_name(browser: &str) -> Option<&'static str> {
    [("Brave", "brave"), ("Chrome", "chrome"), ("Edge", "microsoft-edge"), ("Chromium", "chromium")].iter().find(|k| k.0 == browser).map(|k| k.1)
}

/// PBKDF2 with SHA-1, once round, 16 bytes: Chromium's.
fn key(passphrase: &str) -> [u8; 16] {
    let mut mac = <Hmac<sha1::Sha1> as KeyInit>::new_from_slice(passphrase.as_bytes()).expect("any length is a key");
    mac.update(b"saltysalt\0\0\0\x01");
    let mut out = [0; 16];
    out.copy_from_slice(&mac.finalize().into_bytes()[..16]);
    out
}

/// The password in Chromium's wrapping. One that isn't wrapped is refused: only
/// another program would have put it there.
fn open(blob: &[u8], key: [u8; 16]) -> Option<String> {
    if blob.len() < 19 || (blob.len() - 3) % 16 != 0 {
        return None;
    }
    let (cipher, mut before, mut plain) = (aes::Aes128::new(&key.into()), [b' '; 16], vec![]);
    for part in blob[3..].chunks_exact(16) {
        let part: [u8; 16] = part.try_into().ok()?;
        let mut block = Block::<aes::Aes128>::from(part);
        cipher.decrypt_block(&mut block);
        plain.extend(block.iter().zip(before).map(|(a, b)| a ^ b));
        before = part;
    }
    let pad = *plain.last()?;
    let words = plain.len().checked_sub(pad.into()).filter(|_| (1..=16).contains(&pad))?;
    if plain[words..].iter().any(|b| *b != pad) {
        return None;
    }
    let plain = &plain[..words];
    // Newer ones put a hash of the site before it.
    let text = std::str::from_utf8(plain).ok().or_else(|| std::str::from_utf8(plain.get(32..)?).ok())?;
    (!text.is_empty()).then(|| text.into())
}

/// The accounts, and how many couldn't be read. `phrase`: what the browser keeps in
/// the keyring, which may ask.
pub fn read_passwords(profile: &Profile, phrase: impl Fn() -> Option<String>) -> (Vec<Found>, usize) {
    let mut keys: HashMap<Vec<u8>, Option<[u8; 16]>> = HashMap::new();
    let (mut out, mut missed) = (vec![], 0);
    for name in LOGINS {
        type Login = (Option<String>, Option<String>, Option<Vec<u8>>, Option<f64>);
        let all: Vec<Login> = rows(profile, name, |db| {
            let dated = db.prepare("SELECT date_password_modified FROM logins LIMIT 0").is_ok();
            let when = if dated { "MAX(date_created, date_password_modified)" } else { "date_created" };
            let mut ask = db.prepare(&format!("SELECT origin_url, username_value, password_value, {when} {LOGIN_ROWS}"))?;
            let all = ask.query_map([], |r| {
                Ok((text(r.get_ref(0)?), text(r.get_ref(1)?), r.get_ref(2)?.as_blob().ok().map(Vec::from), r.get::<_, Option<i64>>(3)?.map(|w| w as f64)))
            })?;
            Ok(all.flatten().collect())
        });
        for (url, user, blob, when) in all {
            let one = (|| {
                let ((host, scheme), blob) = (place(&url?)?, blob?);
                let version = blob.get(..3)?;
                let key = *keys.entry(version.into()).or_insert_with(|| match version {
                    b"v10" => Some(key("peanuts")),
                    b"v11" => phrase().filter(|p| !p.is_empty()).map(|p| key(&p)),
                    _ => None,
                });
                let when = Some((when.unwrap_or(0.0) / 1e6 - SINCE_1601).max(0.0));
                Some(Found { host, user: user.unwrap_or_default(), scheme, password: open(&blob, key?)?, when })
            })();
            match one {
                Some(one) => out.push(one),
                None => missed += 1,
            }
        }
    }
    (out, missed)
}

// -- open tabs --------------------------------------------------------------------

/// (address, title, pinned)
pub type Open = (String, String, bool);

/// The windows' tabs in their order, from a Chromium session file (SNSS): a log of
/// commands, replayed.
pub fn parse_session(data: &[u8]) -> Vec<Open> {
    fn number(body: &[u8], at: usize) -> Option<i32> {
        Some(i32::from_le_bytes(body.get(at..at + 4)?.try_into().ok()?))
    }
    if data.len() < 8 || &data[..4] != b"SNSS" {
        return vec![];
    }
    let mut pages: Vec<(i32, BTreeMap<i32, (String, String)>)> = vec![];
    let [mut window_of, mut place, mut chosen, mut kinds] = [(); 4].map(|_| HashMap::<i32, i32>::new());
    let mut pinned = HashMap::<i32, bool>::new();
    let mut at = 8;
    while at + 3 <= data.len() {
        let size = usize::from(u16::from_le_bytes([data[at], data[at + 1]]));
        let command = data[at + 2];
        let Some(body) = data.get(at + 3..at + 2 + size).filter(|_| size > 0) else { break }; // cut short: it was being written
        at += 2 + size;
        let pair = || Some((number(body, 0)?, number(body, 4)?));
        match command {
            0 | 2 | 7 | 9 => {
                let Some((a, b)) = pair() else { continue };
                match command {
                    0 => window_of.insert(b, a),
                    2 => place.insert(a, b),
                    7 => chosen.insert(a, b),
                    _ => kinds.insert(a, b),
                };
            }
            6 => {
                let (Some(t), Some(i), Some(n)) = (number(body, 4), number(body, 8), number(body, 12)) else { continue };
                let Some(url) = usize::try_from(n).ok().and_then(|n| body.get(16..16 + n)) else { continue };
                let p = 16 + ((url.len() + 3) & !3);
                let title = number(body, p).and_then(|m| body.get(p + 4..p + 4 + usize::try_from(m).ok()? * 2));
                let units: Vec<_> = title.unwrap_or(&[]).chunks_exact(2).map(|c| u16::from_le_bytes([c[0], c[1]])).collect();
                let page = (String::from_utf8_lossy(url).into_owned(), String::from_utf16_lossy(&units));
                let there = pages.iter().position(|x| x.0 == t).unwrap_or_else(|| {
                    pages.push((t, BTreeMap::new()));
                    pages.len() - 1
                });
                pages[there].1.insert(i, page);
            }
            12 => {
                if let (Some(t), Some(on)) = (number(body, 0), body.get(4)) {
                    pinned.insert(t, *on != 0);
                }
            }
            16 => {
                if let Some(t) = number(body, 0) {
                    pages.retain(|x| x.0 != t);
                }
            }
            17 => {
                if let Some(w) = number(body, 0) {
                    pages.retain(|x| window_of.get(&x.0) != Some(&w));
                }
            }
            _ => {}
        }
    }
    let window = |t: &i32| window_of.get(t).copied();
    pages.sort_by_key(|(t, _)| (window(t).unwrap_or(0), place.get(t).copied().unwrap_or(0)));
    let mut out = vec![];
    for (t, all) in &pages {
        if window(t).and_then(|w| kinds.get(&w)).is_some_and(|k| *k != 0) {
            continue;
        }
        let Some((url, title)) = chosen.get(t).and_then(|i| all.get(i)).or_else(|| all.values().next_back()) else { continue };
        if is_web(url) {
            out.push((url.clone(), title.clone(), pinned.get(t).copied().unwrap_or(false)));
        }
    }
    out.truncate(TABS_MOST);
    out
}

pub fn read_tabs(profile: &Profile) -> Vec<Open> {
    let inside = fs::read_dir(profile.path.join("Sessions")).into_iter().flatten().flatten();
    let mut found: Vec<_> = inside.filter(|e| e.file_name().to_string_lossy().starts_with("Session_")).map(|e| e.path()).collect();
    found.sort_by_key(|p| std::cmp::Reverse(fs::metadata(p).and_then(|m| m.modified()).ok()));
    found.push(profile.path.join("Current Session"));
    let file = found.iter().find_map(|p| safe(&profile.root, p, Some(JSON_MOST)));
    file.and_then(|p| fs::read(p).ok()).map_or(vec![], |data| parse_session(&data))
}

pub struct Survey {
    pub bookmarks: Vec<Node>,
    pub history: Vec<Row>,
    pub tabs: Vec<Open>,
    pub passwords: usize,
}

/// What there is to bring. Only reads.
pub fn survey(profile: &Profile) -> Survey {
    Survey { bookmarks: read_bookmarks(profile), history: read_history(profile), tabs: read_tabs(profile), passwords: count_passwords(profile) }
}
