//! What two computers agree on: bookmarks, passwords and settings as a flat
//! map of items, history beside it. Plain values in and out, nothing read or
//! written here (the rules are Search's SyncMerge.swift, MIT).
//!
//! An item is key -> [value, when, who]; a value of null marks one deleted.
//! Each computer keeps the map it last agreed on. What differs from it was
//! changed here since; the latest change wins everywhere, whatever order files
//! are read. A computer with the Python Seek must come to the same answer.

use crate::bookmarks::{Kind, Node};
use serde_json::{json, Map, Value};
use std::cmp::Ordering;
use std::collections::{HashMap, HashSet};

pub type Items = Map<String, Value>;

const FORGET_S: f64 = 365.0 * 86400.0; // a deletion is remembered this long
const FLOOR: usize = 5; // this many of a kind gone at once is a file that didn't read, not a choice
const ROOT: &str = "root";
const VISITS: usize = 2000; // as many as a history keeps
const CLEARED: usize = 200;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Of {
    Bookmarks,
    Passwords,
    Settings,
}

impl Of {
    pub const ALL: [Of; 3] = [Of::Bookmarks, Of::Passwords, Of::Settings];

    pub fn named(name: &str) -> Option<Self> {
        Self::ALL.into_iter().find(|o| o.name() == name)
    }

    pub fn name(self) -> &'static str {
        match self {
            Of::Bookmarks => "bookmarks",
            Of::Passwords => "passwords",
            Of::Settings => "settings",
        }
    }

    fn prefixes(self) -> &'static [&'static str] {
        match self {
            Of::Bookmarks => &["bm:", "order:"],
            Of::Passwords => &["pw:"],
            Of::Settings => &["set:"],
        }
    }

    fn has(self, key: &str) -> bool {
        self.prefixes().iter().any(|p| key.starts_with(p))
    }
}

fn when(item: &Value) -> f64 {
    item[1].as_f64().unwrap_or(0.0)
}

/// How Python writes a value (repr): what two changes at one moment are told
/// apart by, on every computer alike.
fn repr(v: &Value, out: &mut String) {
    match v {
        Value::Null => *out += "None",
        Value::Bool(b) => *out += if *b { "True" } else { "False" },
        Value::Number(n) => match n.as_f64().filter(|_| n.is_f64()) {
            Some(f) => *out += &float(f),
            None => *out += &n.to_string(),
        },
        Value::String(s) => {
            let quote = if s.contains('\'') && !s.contains('"') { '"' } else { '\'' };
            out.push(quote);
            for c in s.chars() {
                match c {
                    '\\' => *out += "\\\\",
                    '\n' => *out += "\\n",
                    '\r' => *out += "\\r",
                    '\t' => *out += "\\t",
                    c if c == quote => {
                        out.push('\\');
                        out.push(c);
                    }
                    c if hidden(c) => {
                        *out += &match c as u32 {
                            n @ 0..=0xFF => format!("\\x{n:02x}"),
                            n @ 0x100..=0xFFFF => format!("\\u{n:04x}"),
                            n => format!("\\U{n:08x}"),
                        }
                    }
                    c => out.push(c),
                }
            }
            out.push(quote);
        }
        Value::Array(all) => {
            out.push('[');
            for (i, x) in all.iter().enumerate() {
                *out += if i > 0 { ", " } else { "" };
                repr(x, out);
            }
            out.push(']');
        }
        Value::Object(all) => {
            out.push('{');
            for (i, (k, x)) in all.iter().enumerate() {
                *out += if i > 0 { ", " } else { "" };
                repr(&json!(k), out);
                *out += ": ";
                repr(x, out);
            }
            out.push('}');
        }
    }
}

/// What Python writes by its number.
fn hidden(c: char) -> bool {
    crate::storage::unseen(c) || c != ' ' && c.is_whitespace() || matches!(c as u32, 0xE000..=0xF8FF | 0xF0000..)
}

fn float(f: f64) -> String {
    let sci = format!("{f:e}");
    let (digits, power) = sci.split_once('e').unwrap_or((&sci, "0"));
    let power: i32 = power.parse().unwrap_or(0);
    if (-4..16).contains(&power) {
        let plain = f.to_string();
        return if plain.contains('.') { plain } else { plain + ".0" };
    }
    format!("{digits}e{}{:02}", if power < 0 { '-' } else { '+' }, power.abs())
}

/// Python's ==, where 1 and 1.0 are the same.
fn equal(a: &Value, b: &Value) -> bool {
    let number = |v: &Value| v.as_f64().or(v.as_bool().map(|b| b as u8 as f64));
    match (a, b) {
        (Value::Array(x), Value::Array(y)) => x.len() == y.len() && x.iter().zip(y).all(|(x, y)| equal(x, y)),
        (Value::Object(x), Value::Object(y)) => {
            x.len() == y.len() && x.iter().all(|(k, v)| y.get(k).is_some_and(|w| equal(v, w)))
        }
        _ => match (number(a), number(b)) {
            (Some(x), Some(y)) => x == y,
            _ => a == b,
        },
    }
}

/// Whether item a wins over b: the same answer on every computer.
pub fn beats(a: &Value, b: &Value) -> bool {
    let said = |v: &Value| {
        let mut out = String::new();
        if !v.is_null() {
            repr(v, &mut out);
        }
        out
    };
    let order = when(a).partial_cmp(&when(b)).unwrap_or(Ordering::Equal);
    let order = order.then_with(|| a[2].as_str().cmp(&b[2].as_str()));
    let order = order.then_with(|| a[0].is_null().cmp(&b[0].is_null()));
    order.then_with(|| said(&a[0]).cmp(&said(&b[0]))) == Ordering::Greater
}

/// Another computer's items without those that make no sense.
pub fn valid(items: &Value) -> Items {
    let makes_sense = |i: &Value| {
        i.as_array().is_some_and(|i| i.len() == 3 && i[1].as_f64().is_some_and(|w| w >= 0.0) && i[2].as_str().is_some_and(|w| !w.is_empty()))
    };
    items.as_object().into_iter().flatten().filter(|(_, i)| makes_sense(i)).map(|(k, i)| (k.clone(), i.clone())).collect()
}

pub fn merge(maps: impl IntoIterator<Item = Items>) -> Items {
    let mut out = Items::new();
    for (key, i) in maps.into_iter().flatten() {
        if out.get(&key).is_none_or(|old| beats(&i, old)) {
            out.insert(key, i);
        }
    }
    out
}

/// The items of one kind as they are here (`current`, key -> value) over what
/// was last agreed. Joining, they are stamped 0: what is already in the folder
/// wins, and nothing only this computer has is lost.
fn stamp(current: &Items, base: &Items, me: &str, now: f64, of: Of, joining: bool) -> Items {
    let mut out: Items = base.iter().filter(|(k, _)| of.has(k)).map(|(k, i)| (k.clone(), i.clone())).collect();
    // Later than anything seen: a clock that runs behind still wins over a value it saw.
    let late = out.values().map(|i| when(i) + 0.001).fold(now, f64::max);
    let late = if joining { json!(0) } else { json!(late) };
    let there: Vec<String> = out.iter().filter(|(k, i)| !i[0].is_null() && !current.contains_key(*k)).map(|(k, _)| k.clone()).collect();
    for (key, value) in current {
        if out.get(key).is_none_or(|i| !equal(&i[0], value)) {
            out.insert(key.clone(), json!([value, late, me]));
        }
    }
    let begins = |keys: &mut dyn Iterator<Item = &String>, p: &str| keys.filter(|k| k.starts_with(p)).count();
    let lost = of.prefixes().iter().any(|p| begins(&mut there.iter(), p) >= FLOOR && begins(&mut current.keys(), p) == 0);
    // A setting not known here is a newer Seek's.
    if !joining && !lost && of != Of::Settings {
        for key in there {
            out.insert(key, json!([null, late, me]));
        }
    }
    out
}

/// One pass. `current`: the kinds switched on here with what is here now,
/// `joined`: those that were at the last pass. -> the map all agree on.
pub fn agree(current: &[(Of, Items)], base: &Items, joined: &[Of], theirs: &[Items], me: &str, now: f64) -> Items {
    let (mut out, nothing) = (Items::new(), Items::new());
    for (of, here) in current {
        let only = |m: &Items| m.iter().filter(|(k, _)| of.has(k)).map(|(k, i)| (k.clone(), i.clone())).collect::<Items>();
        let others: Vec<Items> = theirs.iter().map(only).collect();
        let new = !joined.contains(of);
        let mine = stamp(here, if new { &nothing } else { base }, me, now, *of, new && others.iter().any(|o| !o.is_empty()));
        out.extend(merge([mine].into_iter().chain(others)));
    }
    out.retain(|_, i| !i[0].is_null() || when(i) >= now - FORGET_S);
    out
}

pub fn live(items: &Items, of: Of) -> Items {
    items.iter().filter(|(k, i)| !i[0].is_null() && of.has(k)).map(|(k, i)| (k.clone(), i[0].clone())).collect()
}

// -- bookmarks -----------------------------------------------------------------------

/// A bookmark tree as items. Each says which folder it is in: one added here
/// while its folder was put in another order there is still in it.
pub fn flat(tree: &[Node]) -> Items {
    fn walk(nodes: &[Node], parent: &str, out: &mut Items) {
        out.insert(format!("order:{parent}"), nodes.iter().map(|n| n.id.as_str()).collect());
        for n in nodes {
            let mut value = json!({"title": n.title, "in": parent});
            if let Some(url) = n.url() {
                value["url"] = json!(url);
            }
            if let Some(from) = &n.from {
                value["from"] = json!(from);
            }
            out.insert(format!("bm:{}", n.id), value);
            if let Kind::Folder(all) = &n.kind {
                walk(all, &n.id, out);
            }
        }
    }
    let mut out = Items::new();
    walk(tree, ROOT, &mut out);
    out
}

/// The tree of flat()'s items. What has lost its folder, or is in a circle of
/// folders moved into each other, is at the top.
pub fn grown(items: &Items) -> Vec<Node> {
    let mut orders: HashMap<&str, HashMap<&str, usize>> = HashMap::new();
    let (mut ids, mut nodes) = (vec![], HashMap::<&str, (Node, Option<&str>)>::new());
    for (key, v) in items {
        if let (Some(folder), Some(all)) = (key.strip_prefix("order:"), v.as_array()) {
            let places = all.iter().enumerate().rev().filter_map(|(i, k)| Some((k.as_str()?, i)));
            orders.insert(folder, places.collect());
        } else if let (Some(id), Some(all)) = (key.strip_prefix("bm:"), v.as_object()) {
            let text = |k: &str| all.get(k).and_then(Value::as_str);
            let kind = match (all.get("url"), text("url")) {
                (None, _) => Kind::Folder(vec![]),
                (_, Some(u)) if ["http://", "https://", "file://"].iter().any(|s| u.starts_with(s)) => Kind::Page(u.into()),
                _ => continue,
            };
            let node = Node { id: id.into(), title: text("title").unwrap_or("").into(), kind, from: text("from").map(String::from) };
            ids.push(id);
            nodes.insert(id, (node, text("in")));
        }
    }
    let folder = |id: Option<&str>| id.and_then(|i| nodes.get(i)).filter(|n| n.0.is_folder());
    let mut kids: HashMap<&str, Vec<&str>> = HashMap::new();
    for id in ids {
        let parent = nodes[id].1;
        let (mut up, mut seen) = (parent, HashSet::from([id]));
        while let (Some(u), Some(n)) = (up, folder(up)) {
            if !seen.insert(u) {
                break;
            }
            up = n.1;
        }
        let circle = up.is_some_and(|u| seen.contains(u)) && seen.iter().min() == Some(&id);
        let place = parent.filter(|_| !circle && folder(parent).is_some()).unwrap_or(ROOT);
        kids.entry(place).or_default().push(id);
    }
    for (parent, ids) in &mut kids {
        let order = orders.get(parent);
        let place = |id: &str| order.and_then(|o| o.get(id)).copied().unwrap_or(order.map_or(0, HashMap::len));
        ids.sort_by_key(|id| (place(id), *id));
    }
    fn build<'a>(parent: &str, kids: &HashMap<&str, Vec<&'a str>>, nodes: &mut HashMap<&'a str, (Node, Option<&'a str>)>) -> Vec<Node> {
        let mut out = vec![];
        for id in kids.get(parent).into_iter().flatten() {
            if let Some((mut n, _)) = nodes.remove(id) {
                if let Kind::Folder(all) = &mut n.kind {
                    *all = build(id, kids, nodes);
                }
                out.push(n);
            }
        }
        out
    }
    build(ROOT, &kids, &mut nodes)
}

/// Joining: a bookmark both have, in the same folder, is one. The tree here
/// takes the ids of theirs.
pub fn adopt(tree: &mut [Node], theirs: &[Node]) {
    let key = |n: &Node| (n.is_folder().then(|| n.title.clone()), n.url().map(String::from));
    let mut free: Vec<&Node> = theirs.iter().collect();
    for n in tree {
        let Some(at) = free.iter().position(|o| key(o) == key(n)) else { continue };
        let other = free.remove(at);
        n.id = other.id.clone();
        if let Kind::Folder(all) = &mut n.kind {
            adopt(all, other.children());
        }
    }
}

// -- history ---------------------------------------------------------------------------

/// Those of `visits` that were deleted or cleared somewhere.
pub fn dropped(visits: &Map<String, Value>, gone: &Map<String, Value>, cleared: &[(f64, f64)]) -> Vec<String> {
    let last = |v: &Value| v[2].as_f64().unwrap_or(0.0);
    let deleted = |u: &str, v: &Value| last(v) <= gone.get(u).and_then(Value::as_f64).unwrap_or(-1.0);
    let wiped = |v: &Value| cleared.iter().any(|(a, b)| *a <= last(v) && last(v) <= *b);
    visits.iter().filter(|(u, v)| deleted(u, v) || wiped(v)).map(|(u, _)| u.clone()).collect()
}

/// Every computer's history as one: {"visits": {url: [title, count, last]},
/// "gone": {url: when it was deleted}, "cleared": [[from, to]]}.
pub fn visits(maps: &[Value]) -> Value {
    let (mut out, mut gone, mut cleared) = (Map::new(), Map::new(), vec![]);
    let num = |v: &Value| v.as_f64().unwrap_or(0.0);
    for m in maps {
        for (url, when) in m.get("gone").and_then(Value::as_object).into_iter().flatten().filter(|g| g.1.is_number()) {
            let old = gone.get(url).cloned().unwrap_or(json!(0));
            gone.insert(url.clone(), if num(&old) > num(when) { old } else { when.clone() });
        }
        for c in m.get("cleared").and_then(Value::as_array).into_iter().flatten() {
            if let Some([a, b]) = c.as_array().map(Vec::as_slice).filter(|c| c.iter().all(Value::is_number)) {
                if !cleared.iter().any(|(x, y): &(Value, Value)| num(x) == num(a) && num(y) == num(b)) {
                    cleared.push((a.clone(), b.clone()));
                }
            }
        }
        for (url, v) in m.get("visits").and_then(Value::as_object).into_iter().flatten() {
            let Some([Value::String(title), count, last]) = v.as_array().map(Vec::as_slice) else { continue };
            if !count.is_number() || !last.is_number() {
                continue;
            }
            let old = out.get(url).map(|o: &Value| (o[0].as_str().unwrap_or("").to_string(), num(&o[1]), o[2].clone()));
            let later = old.as_ref().is_none_or(|o| (num(last), title.as_str()) > (num(&o.2), o.0.as_str()));
            let was = old.unwrap_or((String::new(), 0.0, json!(0)));
            let (first, end) = if later { (title, last.clone()) } else { (&was.0, was.2.clone()) };
            let name = [first, title, &was.0].into_iter().find(|t| !t.is_empty()).cloned().unwrap_or_default();
            out.insert(url.clone(), json!([name, (num(count).max(was.1) as i64).max(1), end]));
        }
    }
    let spans: Vec<(f64, f64)> = cleared.iter().map(|(a, b)| (num(a), num(b))).collect();
    for u in dropped(&out, &gone, &spans) {
        out.shift_remove(&u);
    }
    let mut latest: Vec<(String, Value)> = out.into_iter().collect();
    latest.sort_by(|a, b| num(&b.1[2]).total_cmp(&num(&a.1[2])).then_with(|| a.0.cmp(&b.0)));
    latest.truncate(VISITS);
    cleared.sort_by(|a, b| num(&a.1).total_cmp(&num(&b.1)).then_with(|| num(&a.0).total_cmp(&num(&b.0))));
    let cleared = cleared.split_off(cleared.len().saturating_sub(CLEARED));
    json!({"visits": latest.into_iter().collect::<Map<_, _>>(), "gone": gone,
           "cleared": cleared.into_iter().map(|(a, b)| json!([a, b])).collect::<Vec<_>>()})
}
