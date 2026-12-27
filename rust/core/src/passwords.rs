//! Accounts without their keyring: which fit a page, a new password, and the
//! file other managers export.

use crate::url;
use std::collections::HashMap;

const PLAIN: &[u8; 32] = b"abcdefghijkmnpqrstuvwxyz23456789"; // no l, o, 0 or 1

#[derive(Clone, Debug, PartialEq)]
pub struct Kept {
    pub host: String,
    pub user: String,
    pub scheme: String,
    pub when: i64,
}

/// One brought from elsewhere.
#[derive(Clone, PartialEq)]
pub struct Found {
    pub host: String,
    pub user: String,
    pub scheme: String,
    pub password: String,
    pub when: Option<f64>,
}

/// (host, scheme) a password for `url` is kept under, or None: websites only.
pub fn place(address: &str) -> Option<(String, String)> {
    let parts = url::split(address.trim())?;
    let host = url::host_of(address.trim());
    (matches!(parts.scheme.as_str(), "http" | "https") && !host.is_empty()).then_some((host, parts.scheme))
}

/// So many letters and digits nobody could guess.
fn plain(n: usize) -> Vec<u8> {
    let mut bytes = vec![0u8; n];
    let read = std::fs::File::open("/dev/urandom").and_then(|mut f| std::io::Read::read_exact(&mut f, &mut bytes));
    assert!(read.is_ok(), "this computer gives no random numbers");
    bytes.iter().map(|b| PLAIN[usize::from(b % 32)]).collect()
}

/// `text` in parts of six.
pub fn in_sixes(text: &[u8]) -> String {
    text.chunks(6).map(String::from_utf8_lossy).collect::<Vec<_>>().join("-")
}

/// 24 letters and digits, 120 bits: nobody guesses it, however long they have the
/// files. That is why Seek makes it and doesn't ask for one.
pub fn new_phrase() -> String {
    in_sixes(&plain(24))
}

/// A phrase as it was made, however it was typed.
pub fn bare_phrase(phrase: &str) -> String {
    phrase.to_lowercase().chars().filter(|c| c.is_ascii() && PLAIN.contains(&(*c as u8))).collect()
}

/// A new password: 18 letters and digits in threes of six, about 85 bits, with none
/// that look alike and one of each kind sites ask for.
pub fn strong() -> String {
    loop {
        let mut text = plain(18);
        let letters: Vec<_> = (0..18).filter(|i| text[*i].is_ascii_alphabetic()).collect();
        if letters.len() < 18 && letters.len() > 1 {
            let mut byte = [0u8; 4];
            let read = std::fs::File::open("/dev/urandom").and_then(|mut f| std::io::Read::read_exact(&mut f, &mut byte));
            assert!(read.is_ok(), "this computer gives no random numbers");
            text[letters[u32::from_ne_bytes(byte) as usize % letters.len()]].make_ascii_uppercase();
            return in_sixes(&text);
        }
    }
}

/// The accounts for a page: its own host's, then the same site's others, each the
/// latest first. `wide` false: its own host's only.
pub fn matching(rows: &[Kept], host: &str, scheme: &str, wide: bool, site_of: impl Fn(&str) -> String) -> Vec<Kept> {
    let site = site_of(host);
    let fit = |r: &&Kept| scheme == "https" || r.scheme == "http";
    let latest = |mut all: Vec<Kept>| {
        all.sort_by_key(|r| -r.when);
        all
    };
    let own = rows.iter().filter(fit).filter(|r| r.host == host).cloned().collect();
    let others = rows.iter().filter(fit).filter(|r| wide && r.host != host && site_of(&r.host) == site).cloned().collect();
    [latest(own), latest(others)].concat()
}

/// A CSV file's rows, as Python's csv module reads them.
fn rows_of(text: &str) -> Vec<Vec<String>> {
    let (mut rows, mut row, mut cell) = (vec![], vec![], String::new());
    let (mut quoted, mut fresh, mut any) = (false, true, false); // any: something in this row
    let mut chars = text.chars().peekable();
    while let Some(c) = chars.next() {
        if quoted {
            if c != '"' {
                cell.push(c);
            } else if chars.peek() == Some(&'"') {
                cell.push('"');
                chars.next();
            } else {
                quoted = false;
            }
            continue;
        }
        match c {
            '"' if fresh => (quoted, any) = (true, true),
            ',' => {
                row.push(std::mem::take(&mut cell));
                (fresh, any) = (true, true);
                continue;
            }
            '\r' | '\n' => {
                if any {
                    row.push(std::mem::take(&mut cell));
                }
                rows.push(std::mem::take(&mut row));
                (fresh, any) = (true, false);
                continue;
            }
            c => {
                cell.push(c);
                any = true;
            }
        }
        fresh = false;
    }
    if any {
        row.push(cell);
        rows.push(row);
    }
    rows.retain(|r| r.iter().any(|c| !c.is_empty()));
    rows
}

/// The accounts of another manager's export, and how many lines were left out; None
/// if it isn't one.
pub fn from_csv(text: &str) -> Option<(Vec<Found>, usize)> {
    let rows = rows_of(text.strip_prefix('\u{feff}').unwrap_or(text));
    let head: Vec<_> = rows.first()?.iter().map(|h| h.trim().to_lowercase()).collect();
    let column = |names: &[&str]| head.iter().position(|h| names.contains(&h.as_str()));
    let site = column(&["url", "login_uri", "website", "site"])?;
    let user = column(&["username", "login_username", "user", "email"])?;
    let word = column(&["password", "login_password"])?;
    let (mut out, mut skipped) = (vec![], 0);
    for row in &rows[1..] {
        let there = row.len() > site.max(user).max(word) && !row[word].is_empty();
        match place(row.get(site).map_or("", String::as_str)).filter(|_| there) {
            Some((host, scheme)) => out.push(Found { host, user: row[user].trim().into(), scheme, password: row[word].clone(), when: None }),
            None => skipped += 1,
        }
    }
    Some((out, skipped))
}

/// The same account over http and https is one, the https one's.
pub fn one_each(mut items: Vec<Found>) -> Vec<Found> {
    items.sort_by(|a, b| a.scheme.cmp(&b.scheme));
    let (mut at, mut out) = (HashMap::new(), Vec::<Found>::new());
    for i in items {
        match at.get(&(i.host.clone(), i.user.clone())) {
            Some(&n) => out[n] = i,
            None => {
                at.insert((i.host.clone(), i.user.clone()), out.len());
                out.push(i);
            }
        }
    }
    out
}
