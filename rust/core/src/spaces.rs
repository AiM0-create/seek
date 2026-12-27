//! Spaces: rows of tabs that take turns in a window (spaces.json), and which
//! profile each uses. A profile is what sites know you by, and what is
//! remembered: cookies and sign-ins, site data, history, bookmarks and zoom.
//! Spaces may share one. Settings and passwords are the same everywhere.
//!
//! The first space and its profile (the one named "") are what there was
//! before spaces, left where it was.

use crate::storage::{fresh_id, Folders};
use serde_json::{json, Value};
use std::path::PathBuf;

const FOLDER: &str = "profiles"; // under the data and cache folders: one folder a profile
pub const HOME: &str = "home";
pub const COLOURS: [&str; 6] = ["None", "Blue", "Green", "Orange", "Red", "Violet"];
pub const ICONS: [&str; 18] = [
    "user-home", "x-office-document", "computer", "utilities-terminal", "applications-science", "x-office-calendar",
    "mail-unread", "accessories-dictionary", "applications-graphics", "camera-photo", "video-x-generic", "audio-x-generic",
    "applications-games", "emoji-food", "emoji-nature", "airplane-mode", "system-users", "starred",
];

fn is_key(key: &str) -> bool {
    key.len() == 32 && key.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
}

/// (data, cache) of a profile; None for a name that isn't one.
pub fn folders(base: &Folders, key: &str) -> Option<(PathBuf, PathBuf)> {
    if key.is_empty() {
        return Some((base.data.clone(), base.cache.clone()));
    }
    is_key(key).then(|| (base.data.join(FOLDER).join(key), base.cache.join(FOLDER).join(key)))
}

#[derive(Clone, Debug, PartialEq)]
pub struct Space {
    pub id: String,
    pub name: String,
    pub icon: String,
    pub colour: usize,
    pub profile: String,
}

pub struct Spaces {
    pub list: Vec<Space>,
    /// Profiles still to be cleared away: WebKit had them open when they went.
    pub gone: Vec<String>,
}

impl Spaces {
    /// Without trusting the file.
    pub fn parse(stored: Option<&Value>) -> Self {
        let list = |key| stored.and_then(|s| s.get(key)).and_then(Value::as_array).into_iter().flatten();
        let mut out: Vec<Space> = vec![];
        for r in list("spaces") {
            let text = |key| r.get(key).and_then(Value::as_str);
            let Some(id) = text("id").filter(|i| !i.is_empty()) else { continue };
            let profile = match r.get("profile") {
                None => "",
                Some(Value::String(p)) if p.is_empty() || is_key(p) => p,
                _ => continue, // whose sign-ins it had isn't known: not anyone else's
            };
            let name: String = text("name").unwrap_or("").trim().chars().take(40).collect();
            let new = Space {
                id: id.into(),
                name: if name.is_empty() { "Space".into() } else { name },
                icon: text("icon").filter(|i| ICONS.contains(i)).unwrap_or(ICONS[1]).into(),
                colour: r.get("colour").and_then(Value::as_u64).map(|c| c as usize).filter(|c| *c < COLOURS.len()).unwrap_or(0),
                profile: profile.into(),
            };
            match out.iter_mut().find(|s| s.id == id) {
                Some(s) => *s = new,
                None => out.push(new),
            }
        }
        if out.is_empty() {
            let (id, name, icon) = (HOME.into(), "Home".into(), ICONS[0].into());
            out.push(Space { id, name, icon, colour: 0, profile: String::new() });
        }
        let unused = |k: &&str| is_key(k) && !out.iter().any(|s| s.profile == **k);
        let gone = list("gone").filter_map(Value::as_str).filter(unused).map(String::from).collect();
        Self { list: out, gone }
    }

    pub fn record(&self) -> Value {
        let one = |s: &Space| json!({"id": s.id, "name": s.name, "icon": s.icon, "colour": s.colour, "profile": s.profile});
        json!({"spaces": self.list.iter().map(one).collect::<Vec<_>>(), "gone": self.gone})
    }

    pub fn several(&self) -> bool {
        self.list.len() > 1
    }

    pub fn get(&self, id: &str) -> Option<&Space> {
        self.list.iter().find(|s| s.id == id)
    }

    /// The spaces of a profile.
    pub fn using(&self, key: &str) -> Vec<&Space> {
        self.list.iter().filter(|s| s.profile == key).collect()
    }

    /// A new one at the end; with no profile given, one of its own.
    pub fn add(&mut self, name: &str, icon: &str, colour: usize, profile: Option<&str>) -> Space {
        let profile = profile.map_or_else(fresh_id, String::from);
        let s = Space { id: fresh_id(), name: name.into(), icon: icon.into(), colour, profile };
        self.list.push(s.clone());
        s
    }

    /// One place on, or back. False if there is nowhere to go.
    pub fn step(&mut self, id: &str, on: bool) -> bool {
        let Some(i) = self.list.iter().position(|s| s.id == id) else { return false };
        match if on { Some(i + 1) } else { i.checked_sub(1) } {
            Some(j) if j < self.list.len() => {
                self.list.swap(i, j);
                true
            }
            _ => false,
        }
    }

    /// Some(whether no other space uses its profile, which is then to be
    /// erased); None if it stays, being the last. The first profile's folder
    /// never goes: it is Seek's own.
    pub fn remove(&mut self, id: &str) -> Option<bool> {
        let at = self.list.iter().position(|s| s.id == id).filter(|_| self.several())?;
        let s = self.list.remove(at);
        let alone = self.using(&s.profile).is_empty();
        if alone && !s.profile.is_empty() {
            self.gone.push(s.profile);
        }
        Some(alone)
    }
}
