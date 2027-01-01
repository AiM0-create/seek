//! Every page visited, for the field's completions and seek://history.
//! Nothing leaves the machine.
//!
//! Ranked as Search does: how well an address fits what was typed, times the
//! logarithm of how often and how lately it, and everything under it, was
//! visited. So a visit deep in a site counts for its home page as well.

use crate::address::{nearly, Site};
use crate::{storage, url};
use rusqlite::{params, Connection, ErrorCode, OptionalExtension};
use std::collections::{HashMap, HashSet};
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

pub const KEEP: usize = 2000; // pages remembered
pub const SLACK: usize = 250; // more than that, before the least used are dropped
const FADE_DAYS: f64 = 30.0; // a visit counts e times less for each of these
pub const DAY: f64 = 86400.0;
const ENOUGH: usize = 3; // fewer found than this, and slips of the finger are forgiven

pub fn now() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map_or(0.0, |d| d.as_secs_f64())
}

/// The page an address is of: no user name, password or fragment, the scheme
/// and host in small letters. None for what isn't kept.
pub fn page_key(address: &str) -> Option<String> {
    let address: String = address
        .trim_start_matches(|c: char| c <= ' ')
        .chars()
        .filter(|c| !matches!(c, '\t' | '\r' | '\n'))
        .collect();
    let p = url::split(&address)?;
    let port = p.port().ok()?;
    if p.scheme == "file" {
        let slashes = if p.path.is_empty() || p.path.starts_with('/') { "//" } else { "" };
        return Some(format!("file:{slashes}{}", p.path));
    }
    if p.scheme != "http" && p.scheme != "https" {
        return None;
    }
    let mut out = format!("{}://", p.scheme);
    let host = p.host()?;
    if host.contains(':') {
        out += &format!("[{host}]");
    } else {
        out += &host;
    }
    if let Some(port) = port.filter(|&n| n != 0) {
        out += &format!(":{port}");
    }
    out += if p.path.is_empty() { "/" } else { p.path };
    if !p.query.is_empty() {
        out.push('?');
        out += p.query;
    }
    Some(out)
}

/// Without "https://www.".
pub fn bare(url: &str) -> &str {
    match url.split_once("://") {
        Some((s, rest)) if !s.is_empty() && s.bytes().all(|b| b.is_ascii_alphabetic()) => match rest.get(..4) {
            Some(w) if w.eq_ignore_ascii_case("www.") => &rest[4..],
            _ => rest,
        },
        _ => url,
    }
}

/// host, host/a, host/a/b, then the whole of it.
pub fn trails(address: &str) -> Vec<&str> {
    let path = address.split('?').next().unwrap_or("").trim_end_matches('/');
    let mut out: Vec<_> = path.match_indices('/').map(|(i, _)| &path[..i]).collect();
    out.push(path);
    let whole = address.trim_end_matches('/');
    if whole != path {
        out.push(whole);
    }
    out
}

fn words_of(text: &str) -> impl Iterator<Item = &str> {
    text.split(|c: char| !(c.is_alphanumeric() || c == '_'))
}

/// Whether every word is there but for a slip or two (address::nearly).
fn near(words: &[&str], address: &str, title: &str) -> bool {
    let any = |w: &str, text: &str| words_of(text).any(|s| !s.is_empty() && nearly(w, s));
    words.iter().all(|w| any(w, title) || any(w, address))
}

/// 4: the address starts with it; 3: a word of the host does; 2: every word
/// starts a word; 1: every word is somewhere; 0: no.
pub fn fit(typed: &str, words: &[&str], address: &str, title: &str) -> u8 {
    if address.starts_with(typed) {
        return 4;
    }
    let host = address.split('/').next().unwrap_or("");
    if host.split(['.', '-', ':']).any(|part| part.starts_with(typed)) {
        return 3;
    }
    if typed.chars().count() < 3 || !words.iter().all(|w| title.contains(w) || address.contains(w)) {
        return 0;
    }
    let starts = |w: &str| words_of(title).chain(words_of(address)).any(|s| s.starts_with(w));
    if words.iter().all(|w| starts(w)) { 2 } else { 1 }
}

struct Place {
    url: String,
    address: String,
    title: String,
    low: String,
    popularity: f64,
}

pub type Row = (String, String, i64, f64); // url, title, count, last

pub struct History {
    db: Connection,
    places: Option<Vec<Place>>, // made when asked for
    keep: usize,
    slack: usize,
    /// Told of the pages deleted here, or that all since a time are (sync).
    pub on_forget: Option<Forget>,
}

pub type Forget = Box<dyn Fn(Option<&[String]>, f64)>;

impl History {
    /// A damaged file is put aside; one that is locked, or a full disk, and
    /// this run's history is only remembered until Seek closes.
    pub fn open(path: &Path) -> rusqlite::Result<Self> {
        let db = Self::connect(path).or_else(|e| {
            eprintln!("seek: history can't be read: {e}");
            match e.sqlite_error_code() {
                Some(ErrorCode::NotADatabase | ErrorCode::DatabaseCorrupt) => {
                    storage::set_aside(path);
                    Self::connect(path)
                }
                _ => Self::connect(Path::new(":memory:")),
            }
        })?;
        Ok(Self { db, places: None, keep: KEEP, slack: SLACK, on_forget: None })
    }

    /// As small as a test wants it.
    pub fn keeping(mut self, keep: usize, slack: usize) -> Self {
        (self.keep, self.slack) = (keep, slack);
        self
    }

    fn connect(path: &Path) -> rusqlite::Result<Connection> {
        let db = Connection::open(path)?;
        // The window waits for these writes, two for each page: 0.1 ms this way and 10
        // the other. A power cut may take the last visits with it, never the file.
        let _ = db.execute_batch("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL");
        db.execute_batch(
            "CREATE TABLE IF NOT EXISTS visits (url TEXT PRIMARY KEY, title TEXT, count INTEGER, last REAL, typed INTEGER DEFAULT 0)",
        )?;
        db.query_row("SELECT url FROM visits ORDER BY last LIMIT 1", [], |_| Ok(())).optional()?; // reads all of it
        Ok(db)
    }

    /// All of the changes or none. A full disk costs a visit, not the page's own work.
    fn writing<T>(&mut self, work: impl FnOnce(&Connection) -> rusqlite::Result<T>) -> Option<T> {
        self.places = None;
        let done = self.db.transaction().and_then(|t| {
            let out = work(&t)?;
            t.commit()?;
            Ok(out)
        });
        done.map_err(|e| eprintln!("seek: history not written: {e}")).ok()
    }

    /// Deleted rows would stay readable in the file, and in the log beside it.
    fn scrub(&self) {
        if let Err(e) = self.db.execute_batch("VACUUM; PRAGMA wal_checkpoint(TRUNCATE)") {
            eprintln!("seek: history not written: {e}");
        }
    }

    pub fn visit(&mut self, url: &str, title: &str, typed: bool) {
        let Some(key) = page_key(url) else { return };
        let (keep, slack) = (self.keep, self.slack);
        self.writing(|db| {
            db.prepare_cached(
                "INSERT INTO visits(url, title, count, last, typed) VALUES(?1,?2,1,?3,?4) \
                 ON CONFLICT(url) DO UPDATE SET count=count+1, last=excluded.last, \
                 title=CASE WHEN excluded.title!='' THEN excluded.title ELSE title END, typed=typed+excluded.typed",
            )?
            .execute(params![key, title, now(), typed])?;
            let count: i64 = db.query_row("SELECT count(*) FROM visits", [], |r| r.get(0))?;
            if count as usize > keep + slack { prune(db, keep) } else { Ok(()) }
        });
    }

    /// true if it was another title.
    pub fn set_title(&mut self, url: &str, title: &str) -> bool {
        let Some(key) = page_key(url).filter(|_| !title.is_empty()) else { return false };
        self.writing(|db| db.execute("UPDATE visits SET title=?1 WHERE url=?2 AND title!=?1", [title, &key])) > Some(0)
    }

    /// Visits from another browser. The larger count is kept, not the sum, so
    /// bringing them twice changes nothing. -> how many pages are new.
    pub fn merge(&mut self, rows: &[Row]) -> usize {
        let keep = self.keep;
        let done = self.writing(|db| {
            let mut new = 0;
            for (url, title, count, when) in rows {
                let Some(key) = page_key(url) else { continue };
                let known = db.query_row("SELECT 1 FROM visits WHERE url=?", [&key], |_| Ok(())).optional()?;
                new += usize::from(known.is_none());
                db.prepare_cached(
                    "INSERT INTO visits(url, title, count, last, typed) VALUES(?,?,?,?,0) \
                     ON CONFLICT(url) DO UPDATE SET count=max(count, excluded.count), last=max(last, excluded.last), \
                     title=CASE WHEN title='' THEN excluded.title ELSE title END",
                )?
                .execute(params![key, title, (*count).max(1), when])?;
            }
            prune(db, keep)?;
            Ok(new)
        });
        done.unwrap_or(0)
    }

    // -- for the field -----------------------------------------------------------

    /// Every page, the last seen first.
    pub fn table(&self) -> Vec<Row> {
        self.rows("SELECT url, ifnull(title,''), count, last FROM visits ORDER BY last DESC")
    }

    fn rows(&self, sql: &str) -> Vec<Row> {
        let read = || -> rusqlite::Result<Vec<Row>> {
            let mut q = self.db.prepare(sql)?;
            let rows = q.query_map([], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)))?;
            rows.collect()
        };
        read().unwrap_or_else(|e| {
            eprintln!("seek: history can't be read: {e}");
            vec![]
        })
    }

    fn ranked(&mut self) -> &[Place] {
        if self.places.is_none() {
            let rows = self.rows("SELECT url, ifnull(title,''), count, last FROM visits");
            self.places = Some(rank(rows));
        }
        self.places.as_deref().unwrap_or_default()
    }

    /// (url, title) for what was typed, best first; the shorter address first
    /// where two are as good.
    pub fn search(&mut self, text: &str, limit: usize) -> Vec<(String, String)> {
        let typed = text.trim().to_lowercase();
        let typed = bare(&typed);
        let words: Vec<_> = typed.split_whitespace().collect();
        if words.is_empty() {
            return vec![];
        }
        let places = self.ranked();
        let score = |f: f64, p: &Place| -f * (2.0 + p.popularity).ln();
        let mut found: Vec<(f64, &Place)> = places
            .iter()
            .filter_map(|p| match fit(typed, &words, &p.address, &p.low) {
                0 => None,
                f => Some((score(f.into(), p), p)),
            })
            .collect();
        if found.len() < ENOUGH && typed.chars().count() >= 4 {
            let seen: HashSet<_> = found.iter().map(|f| f.1.url.as_str()).collect();
            let more: Vec<_> = places
                .iter()
                .filter(|p| !seen.contains(p.url.as_str()) && near(&words, &p.address, &p.low))
                .map(|p| (score(0.5, p), p))
                .collect();
            found.extend(more);
        }
        found.sort_by(|(a, p), (b, q)| {
            let len = |p: &Place| p.url.chars().count();
            a.total_cmp(b).then_with(|| len(p).cmp(&len(q))).then_with(|| p.url.cmp(&q.url))
        });
        found.into_iter().take(limit).map(|(_, p)| (p.url.clone(), p.title.clone())).collect()
    }

    /// How often a site was visited, lately counting for more.
    pub fn visits(&mut self, host: &str) -> f64 {
        self.ranked().iter().find(|p| p.address.trim_end_matches('/') == host).map_or(0.0, |p| p.popularity)
    }

    /// What was searched for on a site, latest first.
    pub fn searches(&self, site: &Site, text: &str, limit: usize) -> Vec<String> {
        let (mut out, low) = (vec![], text.to_lowercase());
        for (url, ..) in self.entries(site.host.split('.').next().unwrap_or(""), None) {
            let Some(words) = site.query_of(&url) else { continue };
            if !words.is_empty() && words.chars().count() <= 200 && !out.contains(&words) && words.to_lowercase().contains(&low) {
                out.push(words);
                if out.len() == limit {
                    break;
                }
            }
        }
        out
    }

    // -- for seek://history ---------------------------------------------------------

    /// (url, title, last), latest first, with every word of text.
    pub fn entries(&self, text: &str, limit: Option<usize>) -> Vec<(String, String, f64)> {
        let text = text.to_lowercase();
        let words: Vec<_> = text.split_whitespace().collect();
        self.table()
            .into_iter()
            .filter(|(u, t, ..)| {
                words.is_empty() || {
                    let all = format!("{t} {u}").to_lowercase();
                    words.iter().all(|w| all.contains(w))
                }
            })
            .map(|(u, t, _, last)| (u, t, last))
            .take(limit.unwrap_or(usize::MAX))
            .collect()
    }

    /// `here` false: another computer's doing, whose rows are scrubbed at once.
    pub fn delete(&mut self, urls: &[String], here: bool) {
        self.writing(|db| {
            let mut q = db.prepare("DELETE FROM visits WHERE url=?")?;
            urls.iter().try_for_each(|u| q.execute([u]).map(drop))
        });
        if !here {
            self.scrub();
        } else if let Some(tell) = &self.on_forget {
            tell(Some(urls), 0.0);
        }
    }

    /// Forget everything, or what was last visited after `since`.
    pub fn clear(&mut self, since: Option<f64>) {
        self.writing(|db| db.execute("DELETE FROM visits WHERE last>=?", [since.unwrap_or(0.0)]));
        self.scrub();
        if let Some(tell) = &self.on_forget {
            tell(None, since.unwrap_or(0.0));
        }
    }
}

fn faded(count: i64, ago: f64) -> f64 {
    count as f64 * (-ago / DAY / FADE_DAYS).exp()
}

fn prune(db: &Connection, keep: usize) -> rusqlite::Result<()> {
    let now = now();
    let mut q = db.prepare("SELECT url, count, last FROM visits")?;
    let rows = q.query_map([], |r| Ok((r.get::<_, String>(0)?, faded(r.get(1)?, now - r.get::<_, f64>(2)?))))?;
    let mut rows = rows.collect::<rusqlite::Result<Vec<_>>>()?;
    rows.sort_by(|a, b| b.1.total_cmp(&a.1));
    let mut gone = db.prepare("DELETE FROM visits WHERE url=?")?;
    rows.iter().skip(keep).try_for_each(|r| gone.execute([&r.0]).map(drop))
}

fn rank(rows: Vec<Row>) -> Vec<Place> {
    let now = now();
    let (mut popular, mut homes, mut known) = (HashMap::<String, f64>::new(), HashMap::new(), HashSet::new());
    for (url, _, count, last) in &rows {
        let address = bare(url).to_lowercase();
        let weight = faded(*count, (now - last).max(0.0));
        for trail in trails(&address) {
            match popular.get_mut(trail) {
                Some(p) => *p += weight,
                None => drop(popular.insert(trail.into(), weight)),
            }
        }
        let host = address.split('/').next().unwrap_or("");
        if address.trim_end_matches('/') == host {
            known.insert(host.to_string());
        } else if let Some((scheme, rest)) = url.split_once("://").filter(|_| url.starts_with("http")) {
            homes.insert(host.to_string(), format!("{scheme}://{}/", rest.split(['/', '?']).next().unwrap_or("")));
        }
    }
    let pages = rows.into_iter().map(|(u, t, ..)| (u, t));
    let homes = homes.into_iter().filter(|(h, _)| !known.contains(h)).map(|(_, u)| (u, String::new()));
    pages
        .chain(homes)
        .map(|(url, title)| {
            let address = bare(&url).to_lowercase();
            let popularity = popular.get(address.trim_end_matches('/')).copied().unwrap_or(0.0);
            Place { low: title.to_lowercase(), url, address, title, popularity }
        })
        .collect()
}

// -- the days it is shown under --------------------------------------------------------

fn local(when: f64) -> libc::tm {
    // SAFETY: localtime_r only fills in the tm it is given, for which all zeros is a value.
    unsafe {
        let (mut out, when) = (std::mem::zeroed(), when as libc::time_t);
        libc::localtime_r(&when, &mut out);
        out
    }
}

fn written(day: &libc::tm, format: &std::ffi::CStr) -> String {
    let mut out = [0u8; 128];
    // SAFETY: strftime writes at most out.len() bytes and says how many.
    let n = unsafe { libc::strftime(out.as_mut_ptr().cast(), out.len(), format.as_ptr(), day) };
    String::from_utf8_lossy(&out[..n]).into_owned()
}

/// Today, Yesterday, Monday, or Monday 14 December 2026.
pub fn day_name(when: f64, now: f64) -> String {
    let (day, today) = (local(when), local(now));
    let noon = |t: &libc::tm| {
        let mut t = *t;
        (t.tm_hour, t.tm_min, t.tm_sec, t.tm_isdst) = (12, 0, 0, -1);
        // SAFETY: mktime reads and tidies the tm it is given.
        unsafe { libc::mktime(&mut t) as f64 }
    };
    match ((noon(&today) - noon(&day)) / DAY).round() as i64 {
        ..=0 => "Today".into(),
        1 => "Yesterday".into(),
        2..=6 => written(&day, c"%A"),
        _ => {
            let year = if day.tm_year == today.tm_year { String::new() } else { format!(" {}", 1900 + day.tm_year) };
            format!("{} {} {}{year}", written(&day, c"%A"), day.tm_mday, written(&day, c"%B"))
        }
    }
}
