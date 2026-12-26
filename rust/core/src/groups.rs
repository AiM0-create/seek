//! Groups: named runs of tabs in the column, under a heading that folds.
//! A group of pinned tabs is called a folder.

use serde_json::{json, Map, Value};

pub const MOST: usize = 40; // letters in a name
pub const COLOURS: i64 = 6;

/// The groups of a stored row, by id. What isn't one is dropped.
pub fn parse(value: Option<&Value>) -> Map<String, Value> {
    let mut out = Map::new();
    for g in value.and_then(Value::as_array).into_iter().flatten() {
        let Some(id) = g.get("id").and_then(Value::as_str).filter(|i| !i.is_empty()) else { continue };
        let name = g.get("name").and_then(Value::as_str).filter(|n| !n.trim().is_empty()).unwrap_or("Group");
        let colour = g.get("colour").and_then(Value::as_i64).filter(|c| (0..COLOURS).contains(c)).unwrap_or(0);
        let on = |key| g.get(key) == Some(&Value::Bool(true));
        out.insert(
            id.into(),
            json!({"id": id, "name": name.chars().take(MOST).collect::<String>(), "colour": colour,
                   "pinned": on("pinned"), "collapsed": on("collapsed")}),
        );
    }
    out
}
