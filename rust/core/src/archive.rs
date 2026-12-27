//! The tabs Seek closed by itself, kept for a while (archive.json).

use serde_json::{json, Value};

const MOST: usize = 500;
const DAYS: f64 = 30.0;

/// (address, title, when), the newest first.
pub type Closed = (String, String, f64);

pub fn parse(stored: Option<&Value>) -> Vec<Closed> {
    let row = |r: &Value| match r.as_array()?.as_slice() {
        [url, title, when] => Some((url.as_str()?.into(), title.as_str()?.into(), when.as_f64()?)),
        _ => None,
    };
    stored.and_then(Value::as_array).into_iter().flatten().filter_map(row).collect()
}

/// Without those kept too long.
pub fn fresh(all: &[Closed], now: f64) -> Vec<Closed> {
    all.iter().filter(|r| r.2 >= now - DAYS * 86400.0).take(MOST).cloned().collect()
}

pub fn record(all: &[Closed]) -> Value {
    json!(all)
}
