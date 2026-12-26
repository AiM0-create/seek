//! The session file: what each window had open, read back without trusting it.
//! Anything missing gets a default and anything malformed is dropped.

use crate::groups;
use serde_json::{json, Map, Value};
use std::collections::{HashMap, HashSet};

pub const VERSION: i64 = 1;
pub const DEFAULT_SIZE: [i64; 2] = [1280, 820];

fn text<'a>(record: &'a Value, key: &str) -> &'a str {
    record.get(key).and_then(Value::as_str).unwrap_or("")
}

/// A base64 back/forward history, or None if it isn't one.
fn state(value: &str) -> Option<&str> {
    let body = value.trim_end_matches('=');
    let plain = |b: u8| b.is_ascii_alphanumeric() || b == b'+' || b == b'/';
    (!body.is_empty() && value.len() % 4 == 0 && value.len() - body.len() <= 2 && body.bytes().all(plain)).then_some(value)
}

/// One tab record, or None if there is nothing to open.
pub fn parse_tab(td: &Value) -> Option<Value> {
    td.as_object()?;
    let pinned = td.get("pinned") == Some(&Value::Bool(true));
    let (home, state, mut url) = (text(td, "home"), state(text(td, "state")), text(td, "url"));
    if pinned && !home.is_empty() && state.is_none() {
        url = home; // a put-down pin goes home
    }
    if url.is_empty() && state.is_none() {
        return None;
    }
    // When it was last looked at; None if it isn't known.
    let left = td.get("left").filter(|l| l.as_f64().is_some_and(|l| 0.0 < l && l < 1e11));
    let some = |t: &str| if t.is_empty() { Value::Null } else { t.into() };
    Some(json!({"url": url, "title": text(td, "title"), "pinned": pinned, "home": some(home), "state": state,
                "left": left, "group": some(text(td, "group"))}))
}

fn size(value: Option<&Value>) -> Value {
    match value.and_then(Value::as_array) {
        Some(v) if v.len() == 2 && v.iter().all(|n| n.as_i64().is_some_and(|n| n > 0)) => json!(v),
        _ => json!(DEFAULT_SIZE),
    }
}

/// [first tab, second tab, the first's share of the width], by their places
/// among the tabs kept. A tab is in one split at most.
fn splits(value: Option<&Value>, places: &HashMap<i64, usize>) -> Vec<Value> {
    let (mut out, mut used) = (vec![], HashSet::new());
    for s in value.and_then(Value::as_array).into_iter().flatten() {
        let Some([a, b, share]) = s.as_array().map(Vec::as_slice) else { continue };
        let place = |v: &Value| v.as_i64().and_then(|i| places.get(&i)).copied();
        let (Some(a), Some(b)) = (place(a), place(b)) else { continue };
        if a == b || used.contains(&a) || used.contains(&b) || !share.as_f64().is_some_and(|s| 0.0 < s && s < 1.0) {
            continue;
        }
        used.extend([a, b]);
        out.push(json!([a, b, share]));
    }
    out
}

/// One window record with every key present, or None if it has no tabs.
/// `inner`: the row of a space out of sight, which has none inside it.
pub fn parse_window(wd: &Value, inner: bool) -> Option<Value> {
    wd.as_object()?;
    let list = |key| wd.get(key).and_then(Value::as_array).into_iter().flatten();
    let (mut tabs, mut places) = (vec![], HashMap::new());
    for (i, t) in list("tabs").map(parse_tab).enumerate() {
        if let Some(t) = t {
            places.insert(i as i64, tabs.len());
            tabs.push(t);
        }
    }
    let mut parked = vec![];
    if !inner {
        parked.extend(list("parked").filter_map(|p| parse_window(p, true)));
    }
    if tabs.is_empty() && parked.is_empty() {
        return None;
    }
    let known: Map<String, Value> = groups::parse(wd.get("groups"));
    for t in &mut tabs {
        let group = t["group"].as_str().and_then(|g| known.get(g));
        if group.is_none_or(|g| g["pinned"] != t["pinned"]) {
            t["group"] = Value::Null;
        }
    }
    let active = wd.get("active").and_then(Value::as_i64).unwrap_or(0).min(tabs.len() as i64 - 1).max(0);
    let sidebar = wd.get("sidebar") != Some(&Value::Bool(false));
    let folded = wd.get("folded").and_then(Value::as_bool).unwrap_or(!sidebar); // GTK 3 hid the column; GTK 4 folds it
    Some(json!({
        "tabs": tabs, "active": active, "sidebar": sidebar, "size": size(wd.get("size")), "folded": folded,
        "splits": splits(wd.get("splits"), &places), "space": text(wd, "space"), "parked": parked, "groups": known,
    }))
}

/// The windows to restore from a loaded session.json (any JSON value).
pub fn parse_session(data: &Value) -> Vec<Value> {
    let windows = data.get("windows").and_then(Value::as_array).into_iter().flatten();
    windows.filter_map(|w| parse_window(w, false)).collect()
}

pub fn session_record(windows: Vec<Value>) -> Value {
    json!({"version": VERSION, "windows": windows})
}
