//! Session cookies, kept from one run to the next: a sign-in without an expiry
//! lives in memory only, so each restart signed you out of the sites that keep
//! it that way while their tabs came back.
//!
//! The file is good for two weeks. A cookie is not set back if the jar has one
//! of that name which would go out with it: that one is newer, and a site shown
//! an old sign-in beside a new one may end both.

use rusqlite::{Connection, OpenFlags};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::io::Write;
use std::os::unix::fs::OpenOptionsExt;
use std::path::Path;
use std::time::Duration;

const KEEP_S: f64 = 14.0 * 24.0 * 3600.0;

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Cookie {
    pub name: String,
    pub value: String,
    pub domain: String,
    pub path: String,
    pub secure: bool,
    pub http_only: bool,
    pub same_site: i64,
}

/// (name, domain, path)
pub type There = (String, String, String);

/// The cookies of a stored file: none from one too old, or from the future.
pub fn parse(data: Option<&Value>, now: f64) -> Vec<Cookie> {
    let saved = data.and_then(|d| d.get("saved")).and_then(Value::as_f64);
    let all = data.and_then(|d| d.get("cookies")).and_then(Value::as_array);
    let (Some(saved), Some(all)) = (saved, all) else { return vec![] };
    if !(-60.0..=KEEP_S).contains(&(now - saved)) {
        return vec![];
    }
    let good = |c: &Cookie| !c.name.is_empty() && !c.domain.is_empty() && (0..=2).contains(&c.same_site);
    all.iter().filter_map(|c| Cookie::deserialize(c).ok()).filter(good).collect()
}

/// Whether one page could be sent both, going by (domain, path): wider than the
/// rule is, as one too few is only a sign-in to do again.
pub fn together(a: (&str, &str), b: (&str, &str)) -> bool {
    let host = |d: &str| {
        let d = d.to_lowercase();
        d.strip_prefix('.').map(String::from).unwrap_or(d)
    };
    let under = |a: &str, b: &str| a == b || a.strip_suffix(b).is_some_and(|rest| rest.ends_with('.'));
    let path = |p: &str| format!("{}/", p.trim_end_matches('/'));
    let ((ha, hb), (pa, pb)) = ((host(a.0), host(b.0)), (path(a.1), path(b.1)));
    (under(&ha, &hb) || under(&hb, &ha)) && (pa.starts_with(&pb) || pb.starts_with(&pa))
}

/// Those of `back` that the jar has nothing like.
pub fn missing(back: Vec<Cookie>, there: &[There]) -> Vec<Cookie> {
    let like = |c: &Cookie, t: &There| t.0 == c.name && together((&c.domain, &c.path), (&t.1, &t.2));
    back.into_iter().filter(|c| !there.iter().any(|t| like(c, t))).collect()
}

/// The cookies with an expiry, from WebKit's own file, before it is opened
/// there. None if it can't be read.
pub fn lasting(path: &Path, now: f64) -> Option<Vec<There>> {
    if !path.exists() {
        return Some(vec![]);
    }
    let read = || -> rusqlite::Result<Vec<There>> {
        let db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
        db.busy_timeout(Duration::from_millis(200))?;
        let mut all = db.prepare("SELECT name, host, path FROM moz_cookies WHERE expiry > ?")?;
        let rows = all.query_map([now as i64], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))?;
        rows.collect()
    };
    read().ok()
}

/// Nobody else can read it at any moment.
pub fn write(path: &Path, cookies: &[Cookie], now: f64) -> std::io::Result<()> {
    let tmp = path.with_extension("json.tmp");
    let _ = std::fs::remove_file(&tmp);
    let mut file = std::fs::OpenOptions::new().write(true).create_new(true).mode(0o600).open(&tmp)?;
    file.write_all(json!({"saved": now as i64, "cookies": cookies}).to_string().as_bytes())?;
    std::fs::rename(&tmp, path)
}
