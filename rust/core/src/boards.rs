//! Boards: links, videos, pictures and notes kept for a project.
//!
//! boards.json has the boards; the pictures are files of their own beside it,
//! each as it was and once more, small, for the board. All of it stays on this
//! computer.

use crate::storage::fresh_id;
use crate::url;
use serde_json::{json, Value};
use std::path::{Path, PathBuf};

pub const KINDS: [&str; 4] = ["link", "video", "picture", "note"];
pub const SMALL: &str = ".small";
/// A folder's colours and patterns, with their names. "": Seek's own grey, plain.
pub const COLOURS: [(&str, &str); 9] = [
    ("", "Grey"), ("blue", "Blue"), ("indigo", "Indigo"), ("purple", "Purple"), ("pink", "Pink"), ("red", "Red"),
    ("orange", "Orange"), ("green", "Green"), ("teal", "Teal"),
];
pub const PATTERNS: [(&str, &str); 5] = [("", "Plain"), ("dots", "Dots"), ("stripes", "Stripes"), ("grid", "Grid"), ("waves", "Waves")];

/// The id of the YouTube video at `address`.
pub fn youtube(address: &str) -> Option<String> {
    let parts = url::split(address)?;
    let host = parts.host().unwrap_or_default();
    let cut = |h: &str, p: &str| h.strip_prefix(p).unwrap_or(h).to_string();
    let host = cut(&cut(&cut(&host, "www."), "m."), "music.");
    let path = parts.path.strip_prefix('/').unwrap_or(parts.path);
    let found = match host.as_str() {
        "youtu.be" => path.split('/').next()?.to_string(),
        "youtube.com" | "youtube-nocookie.com" => {
            let (first, rest) = path.split_once('/').unwrap_or((path, ""));
            match first {
                "watch" => url::pairs(parts.query).find(|(k, v)| k == "v" && !v.is_empty())?.1,
                "shorts" | "embed" | "live" => rest.split('/').next()?.to_string(),
                _ => return None,
            }
        }
        _ => return None,
    };
    let plain = found.chars().all(|c| c.is_alphanumeric() || c == '_' || c == '-');
    (plain && (6..=20).contains(&found.chars().count())).then_some(found)
}

pub fn kind_of(address: &str) -> &'static str {
    let vimeo = url::split(address).is_some_and(|p| {
        let host = p.host().unwrap_or_default();
        host.strip_prefix("www.").unwrap_or(&host) == "vimeo.com"
            && p.path.strip_prefix('/').is_some_and(|r| r.starts_with(|c: char| c.is_ascii_digit()))
    });
    if vimeo || youtube(address).is_some() { "video" } else { "link" }
}

fn is_picture(name: &str) -> bool {
    let (stem, end) = name.split_at_checked(32).unwrap_or((name, ""));
    let end_fits = end.is_empty()
        || end.strip_prefix('.').is_some_and(|e| {
            (1..=5).contains(&e.len()) && e.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit())
        });
    stem.len() == 32 && stem.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f')) && end_fits
}

/// A stored skin, without trusting it: (colour, pattern).
pub fn skin(raw: Option<&Value>) -> (String, String) {
    let Some([c, p]) = raw.and_then(Value::as_array).map(Vec::as_slice) else { return Default::default() };
    let known = |v: &Value, all: &[(&str, &str)]| v.as_str().filter(|v| all.iter().any(|a| a.0 == *v)).unwrap_or("").to_string();
    (known(c, &COLOURS), known(p, &PATTERNS))
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Item {
    pub id: String,
    pub kind: String,
    pub url: String,
    pub title: String,
    pub note: String,
    pub pic: String,
    pub size: (i64, i64),
    pub when: i64,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Board {
    pub id: String,
    pub title: String,
    pub items: Vec<Item>,
    pub skin: (String, String),
}

fn text(d: &Value, key: &str) -> String {
    d.get(key).and_then(Value::as_str).unwrap_or("").into()
}

fn size(d: &Value, key: &str) -> i64 {
    d.get(key).and_then(Value::as_i64).filter(|v| (1..100_000).contains(v)).unwrap_or(0)
}

/// What is stored, read back without trusting it.
pub fn parse(raw: Option<&Value>) -> Vec<Board> {
    let mut out = vec![];
    for b in raw.and_then(Value::as_array).into_iter().flatten().filter(|b| !text(b, "id").is_empty()) {
        let title = Some(text(b, "title")).filter(|t| !t.is_empty()).unwrap_or("Board".into());
        let mut board = Board { id: text(b, "id"), title, items: vec![], skin: skin(b.get("skin")) };
        for i in b.get("items").and_then(Value::as_array).into_iter().flatten() {
            let kind = text(i, "kind");
            if !KINDS.contains(&kind.as_str()) || text(i, "id").is_empty() {
                continue;
            }
            let web = |u: &String| ["http://", "https://", "file://"].iter().any(|s| u.starts_with(s));
            let url = Some(text(i, "url")).filter(web).unwrap_or_default();
            let pic = Some(text(i, "pic")).filter(|p| is_picture(p)).unwrap_or_default();
            if url.is_empty() && (kind == "link" || kind == "video") || pic.is_empty() && kind == "picture" {
                continue;
            }
            let when = i.get("when").and_then(Value::as_i64).unwrap_or(0);
            let (title, note) = (text(i, "title"), text(i, "note"));
            board.items.push(Item { id: text(i, "id"), kind, url, title, note, pic, size: (size(i, "w"), size(i, "h")), when });
        }
        out.push(board);
    }
    out
}

pub fn record(all: &[Board]) -> Value {
    let item = |i: &Item| {
        json!({"id": i.id, "kind": i.kind, "url": i.url, "title": i.title, "note": i.note, "pic": i.pic,
               "w": i.size.0, "h": i.size.1, "when": i.when})
    };
    let one = |b: &Board| {
        json!({"id": b.id, "title": b.title, "items": b.items.iter().map(item).collect::<Vec<_>>(), "skin": [b.skin.0, b.skin.1]})
    };
    all.iter().map(one).collect()
}

fn named(title: &str) -> String {
    title.trim().chars().take(80).collect()
}

pub struct Boards {
    pub folder: PathBuf,
    pub list: Vec<Board>,
    /// The board used last: offered first.
    pub last: Option<String>,
}

impl Boards {
    pub fn new(stored: Option<&Value>, folder: &Path) -> Self {
        Self { folder: folder.into(), list: parse(stored), last: None }
    }

    pub fn get(&self, id: &str) -> Option<&Board> {
        self.list.iter().find(|b| b.id == id)
    }

    fn board(&mut self, id: &str) -> Option<&mut Board> {
        self.list.iter_mut().find(|b| b.id == id)
    }

    pub fn find(&self, item: &str) -> Option<(&Board, &Item)> {
        self.list.iter().find_map(|b| Some((b, b.items.iter().find(|i| i.id == item)?)))
    }

    /// The boards to save to, the one used last in front.
    pub fn offered(&self) -> Vec<&Board> {
        let mut all: Vec<_> = self.list.iter().collect();
        all.sort_by_key(|b| Some(&b.id) != self.last.as_ref());
        all
    }

    /// The file of its picture, small.
    pub fn small(&self, item: &Item) -> Option<PathBuf> {
        (!item.pic.is_empty()).then(|| self.folder.join(format!("{}{SMALL}", item.pic)))
    }

    pub fn whole(&self, item: &Item) -> Option<PathBuf> {
        (!item.pic.is_empty()).then(|| self.folder.join(&item.pic))
    }

    /// The new board's id.
    pub fn add_board(&mut self, title: &str) -> String {
        let title = Some(named(title)).filter(|t| !t.is_empty()).unwrap_or("Board".into());
        let id = fresh_id();
        self.list.insert(0, Board { id: id.clone(), title, ..Default::default() });
        self.last = Some(id.clone());
        id
    }

    pub fn rename(&mut self, id: &str, title: &str) -> bool {
        let title = named(title);
        match self.board(id).filter(|_| !title.is_empty()) {
            Some(b) => {
                b.title = title;
                true
            }
            None => false,
        }
    }

    pub fn dress(&mut self, id: &str, skin: (String, String)) {
        if let Some(b) = self.board(id) {
            b.skin = skin;
        }
    }

    pub fn remove(&mut self, id: &str) {
        let Some(at) = self.list.iter().position(|b| b.id == id) else { return };
        for i in self.list.remove(at).items {
            self.delete(&i.pic);
        }
    }

    /// Its id, in front. The one that is there, for an address the board has.
    pub fn add(&mut self, board: &str, new: Item) -> Option<String> {
        let b = self.board(board)?;
        let same = |i: &&mut Item| !new.url.is_empty() && i.url == new.url && i.kind == new.kind && new.kind != "picture";
        if let Some(there) = b.items.iter_mut().find(same) {
            if !new.note.is_empty() {
                there.note = format!("{}\n{}", there.note, new.note).trim().into();
            }
            return Some(there.id.clone());
        }
        let id = fresh_id();
        b.items.insert(0, Item { id: id.clone(), when: crate::history::now() as i64, ..new });
        self.last = Some(board.into());
        Some(id)
    }

    pub fn edit(&mut self, item: &str, change: impl FnOnce(&mut Item)) {
        let Some(i) = self.list.iter_mut().flat_map(|b| &mut b.items).find(|i| i.id == item) else { return };
        let old = i.pic.clone();
        change(i);
        if old != i.pic {
            self.delete(&old);
        }
    }

    fn lift(&mut self, item: &str) -> Option<Item> {
        self.list.iter_mut().find_map(|b| Some(b.items.remove(b.items.iter().position(|i| i.id == item)?)))
    }

    pub fn take_out(&mut self, item: &str) {
        if let Some(i) = self.lift(item) {
            self.delete(&i.pic);
        }
    }

    /// To `board`, in front of the item `before` or first.
    pub fn shift(&mut self, item: &str, board: &str, before: Option<&str>) {
        if before == Some(item) || self.get(board).is_none() {
            return;
        }
        let Some(moving) = self.lift(item) else { return };
        if let Some(b) = self.board(board) {
            let at = before.map_or(0, |id| b.items.iter().position(|i| i.id == id).unwrap_or(b.items.len()));
            b.items.insert(at, moving);
        }
    }

    fn delete(&self, pic: &str) {
        if is_picture(pic) {
            for name in [pic.to_string(), format!("{pic}{SMALL}")] {
                let _ = std::fs::remove_file(self.folder.join(name));
            }
        }
    }
}
