//! Where everything Seek keeps is kept. With SEEK_PROFILE set to a folder,
//! every file goes under it: a test never touches the browser in use.

use crate::url::quote_plus;
use serde_json::{Map, Value};
use std::collections::{BTreeMap, HashSet};
use std::io::Write;
use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::thread::JoinHandle;
use std::{env, fs, io};

pub struct Folders {
    pub config: PathBuf,
    pub data: PathBuf,
    pub cache: PathBuf,
}

impl Folders {
    pub fn new() -> io::Result<Self> {
        let set = |name: &str| env::var_os(name).filter(|v| !v.is_empty()).map(PathBuf::from);
        let home = set("HOME").unwrap_or_default();
        let base = |env: &str, default: &str| match set("SEEK_PROFILE") {
            Some(root) => root.join(env),
            None => set(&format!("XDG_{}_HOME", env.to_uppercase())).unwrap_or_else(|| home.join(default)).join("seek"),
        };
        let all = Self {
            config: base("config", ".config"),
            data: base("data", ".local/share"),
            cache: base("cache", ".cache"),
        };
        for d in [&all.config, &all.data, &all.cache] {
            fs::DirBuilder::new().recursive(true).mode(0o700).create(d)?;
            // Sign-ins and history: nobody else's on this computer.
            let _ = fs::set_permissions(d, fs::Permissions::from_mode(0o700));
        }
        Ok(all)
    }
}

fn beside(path: &Path, what: &str) -> PathBuf {
    let mut name = path.as_os_str().to_owned();
    name.push(".");
    name.push(what);
    name.into()
}

pub fn set_aside(path: &Path) {
    let _ = fs::rename(path, beside(path, "damaged"));
    // A database's log would be taken for the next one's.
    for log in ["-wal", "-shm"] {
        let mut name = path.as_os_str().to_owned();
        name.push(log);
        let _ = fs::remove_file(name);
    }
}

/// Files of JSON, written whole or not at all.
#[derive(Default)]
pub struct Store {
    /// What the computers last agreed on (sync): gone once a file was damaged,
    /// or sync would take what is missing for deleted, on the others too.
    pub sync_base: Option<PathBuf>,
    /// Told once a file couldn't be written.
    pub on_trouble: Option<Box<dyn Fn(&str)>>,
    unsaved: BTreeMap<PathBuf, (Value, bool)>,
    copied: HashSet<PathBuf>,
    under_way: Option<JoinHandle<(PathBuf, Value, io::Result<()>)>>,
}

impl Store {
    /// What was kept in path. A damaged file is put aside as .damaged, never
    /// written over, and the copy `write` made (keep) is read instead.
    pub fn read(&self, path: &Path) -> Option<Value> {
        for (first, p) in [(true, path.to_path_buf()), (false, beside(path, "bak"))] {
            let error = match fs::read(&p) {
                Ok(bytes) => match serde_json::from_slice(&bytes) {
                    Ok(value) => return Some(value),
                    Err(e) => e.to_string(),
                },
                Err(e) if e.kind() == io::ErrorKind::NotFound => {
                    if first {
                        return None; // deleted, or never there
                    }
                    continue;
                }
                Err(e) => e.to_string(),
            };
            eprintln!("seek: {} can't be read: {error}", p.display());
            if first {
                set_aside(&p);
                if let Some(base) = &self.sync_base {
                    let _ = fs::remove_file(base);
                }
            }
        }
        None
    }

    /// As `write` with keep, without waiting for the disk, which can take longer than
    /// a frame. Whatever is written next waits for it.
    pub fn write_behind(&mut self, path: &Path, value: Value) {
        self.settle();
        if !self.unsaved.is_empty() {
            self.write(path, value, true);
            return;
        }
        let (path, copy) = (path.to_path_buf(), self.copied.insert(path.into()));
        self.under_way = Some(std::thread::spawn(move || {
            let done = write(&path, &value, copy, true);
            (path, value, done)
        }));
    }

    fn settle(&mut self) {
        let Some(Ok((path, value, done))) = self.under_way.take().map(JoinHandle::join) else { return };
        if let Err(e) = done {
            self.failed(&path, &e);
            self.unsaved.insert(path, (value, true));
        }
    }

    fn failed(&self, path: &Path, e: &io::Error) {
        eprintln!("seek: {} not saved: {e}", path.display());
        if let Some(tell) = &self.on_trouble {
            tell(&format!("Seek can't save: {e}"));
        }
    }

    /// Atomic, so a crash never leaves half a file. keep: it can't be had again,
    /// so it goes all the way to the disk, and the file as it was when Seek
    /// started stays beside it as .bak. A full disk loses nothing: false, and
    /// it's written with the next file that can be.
    pub fn write(&mut self, path: &Path, value: Value, keep: bool) -> bool {
        self.settle();
        self.unsaved.insert(path.into(), (value, keep));
        while let Some((p, (v, k))) = self.unsaved.pop_first() {
            if let Err(e) = write(&p, &v, k && self.copied.insert(p.clone()), k) {
                self.failed(&p, &e);
                self.unsaved.insert(p, (v, k));
                return false;
            }
        }
        true
    }
}

fn write(path: &Path, value: &Value, copy: bool, keep: bool) -> io::Result<()> {
    if copy {
        let bak = beside(path, "bak.tmp");
        let _ = fs::remove_file(&bak);
        // Nothing there yet, or a disk without links: no copy.
        let _ = fs::hard_link(path, &bak).and_then(|_| fs::rename(&bak, beside(path, "bak")));
    }
    let tmp = beside(path, "tmp");
    let mut out = Vec::new();
    let look = serde_json::ser::PrettyFormatter::with_indent(b" ");
    serde::Serialize::serialize(value, &mut serde_json::Serializer::with_formatter(&mut out, look))?;
    let mut f = fs::OpenOptions::new().write(true).create(true).truncate(true).mode(0o600).open(&tmp)?;
    f.write_all(&out)?;
    if keep {
        f.sync_all()?;
    }
    fs::rename(tmp, path)
}

/// 32 letters and digits nobody has had: a bookmark's name, a profile's folder.
pub fn fresh_id() -> String {
    let mut bytes = [0u8; 16];
    let read = fs::File::open("/dev/urandom").and_then(|mut f| io::Read::read_exact(&mut f, &mut bytes));
    assert!(read.is_ok(), "this computer gives no random numbers");
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

/// What was kept beside path goes too: it was cleared.
pub fn forget_copies(path: &Path) {
    for what in ["bak", "damaged", "tmp"] {
        let _ = fs::remove_file(beside(path, what));
    }
}

/// Whether a stored value is of the kind its default is.
pub fn like(value: &Value, default: &Value) -> bool {
    value.is_number() && default.is_number() || std::mem::discriminant(value) == std::mem::discriminant(default)
}

// -- each site's zoom ----------------------------------------------------------------

/// By host; a site at 100% isn't kept. A private window's is never written.
#[derive(Default)]
pub struct Zoom {
    pub levels: BTreeMap<String, f64>,
}

impl Zoom {
    pub fn parse(raw: Option<&Value>) -> Self {
        let all = raw.and_then(Value::as_object).into_iter().flatten();
        Self { levels: all.filter_map(|(h, z)| Some((h.clone(), Self::clamp(z.as_f64()?)))).collect() }
    }

    pub fn clamp(z: f64) -> f64 {
        // Through text, as Python rounds: 0.285 is a little less than it looks.
        format!("{:.2}", z.clamp(0.3, 3.0)).parse().unwrap_or(1.0)
    }

    pub fn get(&self, host: &str) -> f64 {
        self.levels.get(host).copied().unwrap_or(1.0)
    }

    /// (the level kept, whether there is something new to write)
    pub fn set(&mut self, host: &str, z: f64) -> (f64, bool) {
        let z = Self::clamp(z);
        if host.is_empty() {
            return (z, false);
        }
        if z == 1.0 {
            return (z, self.levels.remove(host).is_some());
        }
        (z, self.levels.insert(host.into(), z) != Some(z))
    }

    pub fn record(&self) -> Value {
        serde_json::json!(self.levels)
    }
}

// -- settings ------------------------------------------------------------------------

const ENGINES: [(&str, &str); 5] = [
    ("brave", "https://search.brave.com/search?q={}"),
    ("duckduckgo", "https://duckduckgo.com/?q={}"),
    ("google", "https://www.google.com/search?q={}"),
    ("startpage", "https://www.startpage.com/do/search?q={}"),
    ("kagi", "https://kagi.com/search?q={}"),
];

pub fn defaults() -> Map<String, Value> {
    match serde_json::from_str(include_str!("settings.json")) {
        Ok(Value::Object(all)) => all,
        _ => unreachable!("settings.json is part of Seek"),
    }
}

pub struct Settings {
    pub values: Map<String, Value>,
    pub first_run: bool,
}

/// One of the search engines Seek knows by name.
pub fn is_engine(name: &str) -> bool {
    ENGINES.iter().any(|e| e.0 == name)
}

impl Settings {
    /// A value of the wrong kind would stop Seek from starting: it's left out.
    pub fn parse(stored: Option<Value>) -> Self {
        let stored = match stored {
            Some(Value::Object(all)) => all,
            _ => Map::new(),
        };
        let (first_run, mut values) = (stored.is_empty(), defaults());
        for (key, value) in stored {
            if values.get(&key).is_none_or(|d| like(&value, d)) {
                values.insert(key, value);
            }
        }
        Self { values, first_run }
    }

    pub fn search_url(&self, words: &str) -> String {
        let engine = self.values.get("search_engine").and_then(Value::as_str).unwrap_or("brave");
        let template = ENGINES.iter().find(|e| e.0 == engine).map_or(engine, |e| e.1);
        let template = if template.contains("{}") { template } else { ENGINES[0].1 };
        template.replace("{}", &quote_plus(words))
    }
}

// -- downloads -----------------------------------------------------------------------

/// Characters that can't be seen (Unicode's Cc and Cf).
pub(crate) fn unseen(c: char) -> bool {
    c.is_control()
        || matches!(c as u32, 0xAD | 0x600..=0x605 | 0x61C | 0x6DD | 0x70F | 0x890..=0x891 | 0x8E2 | 0x180E
            | 0x200B..=0x200F | 0x202A..=0x202E | 0x2060..=0x2064 | 0x2066..=0x206F | 0xFEFF | 0xFFF9..=0xFFFB
            | 0x110BD | 0x110CD | 0x13430..=0x1343F | 0x1BCA0..=0x1BCA3 | 0x1D173..=0x1D17A | 0xE0001
            | 0xE0020..=0xE007F)
}

/// Where a download goes in folder: its own name, or "name (2).ext" and so on
/// if that is taken. Never outside folder. One character that turns the writing
/// round makes "gpj.desktop" read as a picture, and a leading dot would hide it.
pub fn download_path(folder: &Path, suggested: &str) -> PathBuf {
    let name: String = suggested.rsplit('/').next().unwrap_or("").chars().filter(|c| !unseen(*c)).collect();
    let name = match name.trim().trim_start_matches('.') {
        "" => "download",
        n => n,
    };
    let mut path = folder.join(name);
    let (stem, end) = match name.rfind('.') {
        Some(i) if i > 0 => name.split_at(i),
        _ => (name, ""),
    };
    let mut n = 2;
    while path.exists() {
        path = folder.join(format!("{stem} ({n}){end}"));
        n += 1;
    }
    path
}
