//! Sync, through a folder that something else already carries between your computers
//! (Drive, Dropbox, Nextcloud, Syncthing, a stick). No account and no server of ours.
//! Each computer writes only its own two files in it, encrypted with a key made from a
//! phrase that never leaves your computers: whoever carries the folder sees how big the
//! files are and when they change.
//!
//! syncing.rs decides what wins.

use crate::bookmarks::Node;
use crate::passwords::{bare_phrase, in_sixes, new_phrase};
use crate::storage;
use crate::syncing::{self, Items, Of};
use aes_gcm::aead::{Aead, KeyInit, Payload};
use aes_gcm::Aes256Gcm;
use hmac::{Hmac, Mac};
use serde_json::{json, Map, Value};
use std::fs::{self, OpenOptions};
use std::io::{ErrorKind, Read, Write};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};

pub type Key = [u8; 32];

pub const FOLDER: &str = "Seek Sync";
pub const KEY_FILE: &str = "key.json";
const MAGIC: &[u8] = b"SEEKSYNC1\n";
const NONCE: usize = 12;
const PAD: usize = 64 * 1024; // sizes are rounded up to this
const MOST: u64 = 64 << 20;
pub const HISTORY_S: f64 = 10.0 * 60.0; // history is a big file, and changes with every page
const FORGET_S: f64 = 365.0 * 86400.0;
pub const SHARED: [&str; 25] = [
    "search_engine", "theme", "darken_pages", "darken_sites", "smooth_wheel", "sidebar_side", "fold_to_icons", "float_by_itself", "translate_offer", "translate_to", "translate_always",
    "translate_never", "show_address", "bookmarks_bar",
    "group_links", "peek", "status_line", "https_first", "block_ads", "block_third_party_cookies", "little_window", "fill_passwords",
    "save_passwords", "suggest_passwords", "passwords_never",
];

fn random<const N: usize>() -> [u8; N] {
    let mut bytes = [0; N];
    let read = fs::File::open("/dev/urandom").and_then(|mut f| f.read_exact(&mut bytes));
    assert!(read.is_ok(), "this computer gives no random numbers");
    bytes
}

pub fn new_device() -> String {
    random::<8>().iter().map(|b| format!("{b:02x}")).collect()
}

// -- the key ---------------------------------------------------------------------------

/// PBKDF2-HMAC-SHA256 with one round, all that scrypt asks of it.
fn stretch(password: &[u8], salt: &[u8], out: &mut [u8]) {
    for (i, part) in out.chunks_mut(32).enumerate() {
        let mut mac = <Hmac<sha2::Sha256> as KeyInit>::new_from_slice(password).expect("any length is a key");
        mac.update(salt);
        mac.update(&(i as u32 + 1).to_be_bytes());
        part.copy_from_slice(&mac.finalize().into_bytes()[..part.len()]);
    }
}

/// Salsa20 with 8 rounds, over `x`.
fn salsa(x: &mut [u32; 16]) {
    let was = *x;
    for _ in 0..4 {
        for [a, b, c, d] in [
            [0, 4, 8, 12], [5, 9, 13, 1], [10, 14, 2, 6], [15, 3, 7, 11], // columns
            [0, 1, 2, 3], [5, 6, 7, 4], [10, 11, 8, 9], [15, 12, 13, 14], // rows
        ] {
            x[b] ^= x[a].wrapping_add(x[d]).rotate_left(7);
            x[c] ^= x[b].wrapping_add(x[a]).rotate_left(9);
            x[d] ^= x[c].wrapping_add(x[b]).rotate_left(13);
            x[a] ^= x[d].wrapping_add(x[c]).rotate_left(18);
        }
    }
    x.iter_mut().zip(was).for_each(|(a, b)| *a = a.wrapping_add(b));
}

/// scrypt (RFC 7914) with p = 1: slow, and wanting 128 * n * r bytes, on purpose.
pub fn scrypt(password: &[u8], salt: &[u8], n: usize, r: usize) -> Key {
    let mut bytes = vec![0; 128 * r];
    stretch(password, salt, &mut bytes);
    let wide = 32 * r; // in words
    let mut x: Vec<u32> = bytes.chunks_exact(4).map(|b| u32::from_le_bytes([b[0], b[1], b[2], b[3]])).collect();
    let mut y = vec![0u32; wide];
    let mix = |x: &mut Vec<u32>, y: &mut Vec<u32>| {
        let mut last: [u32; 16] = x[wide - 16..].try_into().expect("sixteen words");
        for i in 0..2 * r {
            last.iter_mut().zip(&x[i * 16..]).for_each(|(a, b)| *a ^= b);
            salsa(&mut last);
            let to = (i / 2 + (i % 2) * r) * 16;
            y[to..to + 16].copy_from_slice(&last);
        }
        std::mem::swap(x, y);
    };
    let mut kept = vec![0u32; wide * n];
    for i in 0..n {
        kept[i * wide..(i + 1) * wide].copy_from_slice(&x);
        mix(&mut x, &mut y);
    }
    for _ in 0..n {
        let j = x[wide - 16] as usize & (n - 1);
        x.iter_mut().zip(&kept[j * wide..(j + 1) * wide]).for_each(|(a, b)| *a ^= b);
        mix(&mut x, &mut y);
    }
    let bytes: Vec<u8> = x.iter().flat_map(|w| w.to_le_bytes()).collect();
    let mut key = [0; 32];
    stretch(password, &bytes, &mut key);
    key
}

pub fn derive(phrase: &str, salt: &[u8]) -> Key {
    scrypt(bare_phrase(phrase).as_bytes(), salt, 1 << 15, 8)
}

// -- the files --------------------------------------------------------------------------

/// `value` as a file's bytes; `name` is tied in, so one file can't pass for another.
pub fn seal(key: &Key, value: &Value, name: &str) -> Vec<u8> {
    seal_in(key, value, name, PAD)
}

fn seal_in(key: &Key, value: &Value, name: &str, pad: usize) -> Vec<u8> {
    let text = value.to_string();
    let mut data = (text.len() as u64).to_be_bytes().to_vec();
    data.extend(text.as_bytes());
    data.resize(data.len().next_multiple_of(pad), 0);
    let (nonce, tied) = (random::<NONCE>(), [MAGIC, name.as_bytes()].concat());
    let sealed = Aes256Gcm::new(key.into()).encrypt(&nonce.into(), Payload { msg: &data, aad: &tied });
    [MAGIC, &nonce, &sealed.expect("a file is not that big")].concat()
}

/// None: another key's, another file's, changed on the way.
pub fn unseal(key: &Key, data: &[u8], name: &str) -> Option<Value> {
    let (nonce, sealed) = data.strip_prefix(MAGIC)?.split_first_chunk::<NONCE>()?;
    let tied = [MAGIC, name.as_bytes()].concat();
    let plain = Aes256Gcm::new(key.into()).decrypt(&(*nonce).into(), Payload { msg: sealed, aad: &tied }).ok()?;
    let (length, text) = plain.split_first_chunk::<8>()?;
    serde_json::from_slice(text.get(..usize::try_from(u64::from_be_bytes(*length)).ok()?)?).ok()
}

/// A file's bytes; None if it isn't there, or isn't an ordinary file.
pub fn read(path: &Path) -> Option<Vec<u8>> {
    let mut file = OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK).open(path).ok()?;
    let about = file.metadata().ok()?;
    if !about.is_file() || about.len() > MOST {
        return None;
    }
    let mut data = vec![];
    Read::take(&mut file, MOST).read_to_end(&mut data).ok()?;
    Some(data)
}

pub fn write(path: &Path, data: &[u8]) -> std::io::Result<()> {
    let name = path.file_name().unwrap_or_default().to_string_lossy();
    let tmp = path.with_file_name(format!(".{name}.tmp"));
    let mut file = OpenOptions::new().write(true).create(true).truncate(true).mode(0o600).open(&tmp)?;
    file.write_all(data)?;
    file.sync_all()?;
    fs::rename(tmp, path)
}

/// Something to say in the page, in its own words.
fn trouble(e: std::io::Error) -> String {
    if e.kind() == ErrorKind::AlreadyExists {
        return "Another computer has just started here. Try again to join it".into();
    }
    let said = e.to_string();
    format!("The folder can't be used: {}", said.split(" (os error").next().unwrap_or(&said))
}

/// (salt, check) of a folder that syncs already, or None.
pub fn key_file(folder: &Path) -> Result<Option<([u8; 16], Vec<u8>)>, String> {
    let Some(data) = read(&folder.join(KEY_FILE)) else { return Ok(None) };
    let found: Value = serde_json::from_slice(&data).unwrap_or_default();
    let part = |k: &str| found[k].as_str().and_then(unbase64);
    let (Some(salt), Some(check)) = (part("salt"), part("check")) else { return Err("The folder's key file is damaged".into()) };
    match salt.try_into() {
        Ok(salt) if found["format"] == 1 => Ok(Some((salt, check))),
        _ => Err("This folder was made by a newer Seek. Update this one first".into()),
    }
}

const LETTERS: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

fn base64(data: &[u8]) -> String {
    let part = |p: &[u8]| {
        let n = p.iter().chain(&[0, 0]).take(3).fold(0, |n, b| n << 8 | usize::from(*b));
        (0..4).map(|i| if i <= p.len() { LETTERS[n >> (18 - 6 * i) & 63] as char } else { '=' }).collect::<String>()
    };
    data.chunks(3).map(part).collect()
}

fn unbase64(text: &str) -> Option<Vec<u8>> {
    let bare = text.trim_end_matches('=');
    if text.len() % 4 != 0 || text.len() - bare.len() > 2 {
        return None;
    }
    let (mut out, mut bits, mut n) = (vec![], 0u32, 0);
    for b in bare.bytes() {
        bits = bits << 6 | LETTERS.iter().position(|l| *l == b)? as u32;
        n += 6;
        if n >= 8 {
            n -= 8;
            out.push((bits >> n) as u8);
        }
    }
    Some(out)
}

pub struct Begun {
    pub folder: PathBuf,
    pub phrase: String,
    pub key: Key,
}

/// Seek's own folder in the one that was chosen.
pub fn inside(parent: &Path) -> PathBuf {
    if parent.file_name().is_some_and(|n| n == FOLDER) { parent.into() } else { parent.join(FOLDER) }
}

/// Start in a folder, or with a phrase join what is there.
pub fn set_up(parent: &Path, phrase: Option<&str>) -> Result<Begun, String> {
    let folder = inside(parent);
    let Some(phrase) = phrase else {
        if !folder.is_dir() {
            fs::DirBuilder::new().mode(0o700).create(&folder).map_err(trouble)?;
        }
        let (phrase, salt) = (new_phrase(), random::<16>());
        let key = derive(&phrase, &salt);
        let made = json!({"format": 1, "salt": base64(&salt), "check": base64(&seal_in(&key, &json!("seek"), KEY_FILE, 64))});
        // Never over another computer's.
        let file = OpenOptions::new().write(true).create_new(true).open(folder.join(KEY_FILE));
        file.and_then(|mut f| f.write_all(made.to_string().as_bytes())).map_err(trouble)?;
        return Ok(Begun { folder, phrase, key });
    };
    let (salt, check) = key_file(&folder)?.ok_or("Nothing syncs in this folder yet")?;
    let key = derive(phrase, &salt);
    if unseal(&key, &check, KEY_FILE) != Some(json!("seek")) {
        return Err("That isn't this folder's phrase".into());
    }
    Ok(Begun { folder, phrase: in_sixes(bare_phrase(phrase).as_bytes()), key })
}

/// (the computer, whether it is its history) of one of the folder's files.
fn whose(name: &str) -> Option<(&str, bool)> {
    let bare = name.strip_suffix(".seek")?;
    let (id, history) = bare.strip_suffix(".history").map_or((bare, false), |id| (id, true));
    (id.len() == 16 && id.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))).then_some((id, history))
}

fn names(folder: &Path) -> std::io::Result<Vec<String>> {
    let mut all: Vec<_> = fs::read_dir(folder)?.flatten().filter_map(|e| e.file_name().into_string().ok()).collect();
    all.sort();
    Ok(all)
}

pub type Signature = Option<Vec<(String, i64, i64, u64)>>;

/// What changes when any file in the folder does.
pub fn signature(folder: &Path) -> Signature {
    let seen = |name: String| {
        let about = fs::symlink_metadata(folder.join(&name)).ok()?;
        Some((name, about.mtime(), about.mtime_nsec(), about.len()))
    };
    Some(names(folder).ok()?.into_iter().filter(|n| whose(n).is_some()).filter_map(seen).collect())
}

// -- a pass -------------------------------------------------------------------------------

/// What is on this computer.
pub struct Here {
    pub name: String,
    pub tree: Vec<Node>,
    /// The kinds that go, but for bookmarks, which always do.
    pub current: Vec<(Of, Items)>,
    /// {url: [title, count, last]}, where history goes too.
    pub history: Option<Map<String, Value>>,
}

pub struct Agreed {
    /// What is kept for the next pass.
    pub state: Map<String, Value>,
    pub items: Items,
    pub visits: Map<String, Value>,
    /// Pages deleted elsewhere.
    pub drop: Vec<String>,
}

/// One pass over the folder: read the others' files, agree, write ours.
pub fn exchange(folder: &Path, key: &Key, me: &str, mut here: Here, state: &Map<String, Value>, now: f64, history_due: bool) -> Result<Agreed, String> {
    let gone = if folder.is_dir() { "The folder is empty: is it still being copied?" } else { "The folder isn't there" };
    let (_, check) = key_file(folder)?.ok_or(gone)?;
    if unseal(key, &check, KEY_FILE) != Some(json!("seek")) {
        return Err("Sync was started again in this folder. Stop it here, then join with the new phrase".into());
    }
    let open = |name: &str| unseal(key, &read(&folder.join(name))?, name).filter(Value::is_object);
    let (mut theirs, mut histories, mut computers, mut unread) = (vec![], vec![], vec![], 0);
    for name in names(folder).map_err(trouble)? {
        let Some((_, history)) = whose(&name).filter(|w| w.0 != me) else { continue };
        match open(&name).filter(|v| v["format"] == 1) {
            None => unread += 1,
            Some(mut v) if history => histories.push(v["history"].take()),
            Some(v) => {
                theirs.push(syncing::valid(&v["items"]));
                let called = v["name"].as_str().filter(|n| !n.is_empty()).unwrap_or("A computer");
                computers.push(json!([called.chars().take(60).collect::<String>(), v["written"]]));
            }
        }
    }
    let nothing = Map::new();
    let part = |k: &str| state.get(k).and_then(Value::as_object).unwrap_or(&nothing);
    let joined: Vec<Of> = state.get("joined").and_then(Value::as_array).into_iter().flatten().filter_map(Value::as_str).filter_map(Of::named).collect();
    if !joined.contains(&Of::Bookmarks) && !theirs.is_empty() {
        let all = syncing::merge(theirs.iter().cloned());
        syncing::adopt(&mut here.tree, &syncing::grown(&syncing::live(&all, Of::Bookmarks)));
    }
    here.current.push((Of::Bookmarks, syncing::flat(&here.tree)));
    let items = syncing::agree(&here.current, part("items"), &joined, &theirs, me, now);
    let ours = format!("{me}.seek");
    let same = |v: &Value| v["items"].as_object() == Some(&items) && v["name"] == here.name.as_str();
    if !open(&ours).is_some_and(|v| same(&v)) {
        let value = json!({"format": 1, "name": here.name, "written": now, "items": items});
        write(&folder.join(&ours), &seal(key, &value, &ours)).map_err(trouble)?;
    }
    let (mut history, mut drop) = (Value::Null, vec![]);
    let mut wrote = state.get("history_written").cloned().unwrap_or(json!(0));
    let ours = format!("{me}.history.seek");
    let mine = folder.join(&ours);
    if let Some(visits) = here.history {
        let known = part("history");
        let mut own = known.clone();
        own.insert("visits".into(), Value::Object(visits.clone()));
        history = syncing::visits(&[vec![Value::Object(own)], histories].concat());
        let cleared: Vec<_> = history["cleared"].as_array().into_iter().flatten().filter_map(|c| Some((c[0].as_f64()?, c[1].as_f64()?))).collect();
        drop = syncing::dropped(&visits, history["gone"].as_object().unwrap_or(&nothing), &cleared);
        if let Some(gone) = history["gone"].as_object_mut() {
            gone.retain(|_, when| when.as_f64().is_some_and(|w| w >= now - FORGET_S));
        }
        let changed = known.get("gone") != Some(&history["gone"]) || known.get("cleared") != Some(&history["cleared"]);
        if history_due || changed || now - wrote.as_f64().unwrap_or(0.0) >= HISTORY_S || !mine.exists() {
            if !open(&ours).is_some_and(|v| v["history"] == history) {
                write(&mine, &seal(key, &json!({"format": 1, "history": history}), &ours)).map_err(trouble)?;
            }
            wrote = json!(now);
        }
    } else if mine.exists() {
        fs::remove_file(&mine).map_err(trouble)?;
    }
    let kept = if history.is_null() { json!({}) } else { json!({"gone": history["gone"], "cleared": history["cleared"]}) };
    let joined: Vec<_> = here.current.iter().map(|(of, _)| of.name()).collect();
    let new = json!({"items": items, "joined": joined, "history_written": wrote, "computers": computers, "unread": unread, "history": kept});
    let visits = history["visits"].as_object().cloned().unwrap_or_default();
    let Value::Object(state) = new else { unreachable!() };
    Ok(Agreed { state, items, visits, drop })
}

/// The files this computer had in the folder.
pub fn leave(folder: &Path, me: &str) {
    for name in [format!("{me}.seek"), format!("{me}.history.seek")] {
        let _ = fs::remove_file(folder.join(name));
    }
}

/// Whether a setting from elsewhere is one this Seek can take.
pub fn fits(name: &str, value: &Value) -> bool {
    let defaults = storage::defaults();
    let Some(usual) = defaults.get(name) else { return false };
    let text = value.as_str().unwrap_or("");
    std::mem::discriminant(usual) == std::mem::discriminant(value)
        && usual.is_i64() == value.is_i64()
        && match name {
            "search_engine" => storage::is_engine(text) || text.starts_with("https://") && text.contains("{}"),
            "theme" => ["system", "light", "dark"].contains(&text),
            "sidebar_side" => ["left", "right", "top", "bottom"].contains(&text),
            "passwords_never" => value.as_array().is_some_and(|all| all.iter().all(Value::is_string)),
            "darken_sites" => value.as_object().is_some_and(|all| all.values().all(Value::is_boolean)),
            _ => true,
        }
}

/// The name of an account among the items: as Python's json writes [host, user].
pub fn account(host: &str, user: &str) -> String {
    let text = json!([host, user]).to_string().replacen("\",\"", "\", \"", 1);
    let mut out = String::from("pw:");
    for c in text.chars() {
        if c.is_ascii() && c != '\x7f' {
            out.push(c);
        } else {
            c.encode_utf16(&mut [0; 2]).iter().for_each(|u| out += &format!("\\u{u:04x}"));
        }
    }
    out
}
