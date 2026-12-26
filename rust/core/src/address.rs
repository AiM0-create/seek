//! What was typed: an address, words for a site, or a search.
//! The rules are Search's (Address.swift, SiteSearch.swift, Fuzzy.swift).

use crate::url::{pairs, quote, split, unquote};

const SCHEMES: [&str; 7] = ["http", "https", "file", "about", "data", "seek", "view-source"];
const LOCAL_ENDS: [&str; 7] = [".localhost", ".local", ".lan", ".home", ".home.arpa", ".localdomain", ".internal"];

fn ipv4(host: &str) -> Option<[u32; 4]> {
    let mut out = [0; 4];
    let mut parts = host.split('.');
    for n in &mut out {
        let p = parts.next()?;
        if p.is_empty() || !p.bytes().all(|b| b.is_ascii_digit()) {
            return None;
        }
        *n = p.parse().ok().filter(|&n| n <= 255)?;
    }
    parts.next().is_none().then_some(out)
}

fn is_label(text: &str) -> bool {
    text.chars().all(|c| c.is_alphanumeric() || c == '_' || c == '-')
        && text.starts_with(char::is_alphanumeric)
        && text.ends_with(char::is_alphanumeric)
}

/// This computer or its own network, where https is rarely to be had.
pub fn is_local(host: &str) -> bool {
    let host = host.to_lowercase();
    let host = host.trim_matches(['[', ']']);
    if !host.contains('.') || host.contains(':') || LOCAL_ENDS.iter().any(|e| host.ends_with(e)) {
        return true;
    }
    matches!(ipv4(host), Some([0 | 10 | 127, ..] | [192, 168, ..] | [172, 16..=31, ..]))
}

pub fn is_host(host: &str) -> bool {
    if host.eq_ignore_ascii_case("localhost") || ipv4(host).is_some() {
        return true;
    }
    let labels: Vec<_> = host.split('.').collect();
    let last = labels[labels.len() - 1];
    labels.len() >= 2
        && labels.iter().all(|l| is_label(l))
        && last.chars().count() >= 2
        && !last.strip_prefix("xn--").unwrap_or(last).starts_with(|c: char| c.is_numeric())
}

fn starts(text: &str, start: &str) -> bool {
    text.get(..start.len()).is_some_and(|s| s.eq_ignore_ascii_case(start))
}

/// The address `text` is, or None when it's words to search for.
pub fn parse(text: &str) -> Option<String> {
    let text = text.trim();
    if text.is_empty() || text.contains(char::is_whitespace) && !starts(text, "data:") {
        return None;
    }
    if ["about:", "data:", "view-source:"].iter().any(|s| starts(text, s)) {
        return Some(text.into());
    }
    if let Some((scheme, rest)) = text.split_once("://") {
        if rest.is_empty() || !SCHEMES.contains(&scheme.to_lowercase().as_str()) {
            return None;
        }
        if let (true, Some(after)) = (starts(scheme, "http"), rest.strip_prefix("0.0.0.0")) {
            if after.is_empty() || after.starts_with([':', '/', '?', '#']) {
                return Some(format!("{scheme}://localhost{after}"));
            }
        }
        return Some(text.into());
    }
    let (head, rest) = text.split_at(text.find(['/', '?', '#']).unwrap_or(text.len()));
    if head.contains('@') {
        return None; // an email address
    }
    let is_port = |p: &str| !p.is_empty() && p.bytes().all(|b| b.is_ascii_digit());
    if let Some((v6, after)) = head.strip_prefix('[').and_then(|h| h.split_once(']')) {
        if !v6.is_empty()
            && v6.bytes().all(|b| b.is_ascii_hexdigit() || b == b':' || b == b'.')
            && (after.is_empty() || after.strip_prefix(':').is_some_and(|p| is_port(p) && p.len() <= 5))
        {
            return Some(format!("http://{text}"));
        }
    }
    let (host, port) = head.split_once(':').map_or((head, None), |(h, p)| (h, Some(p)));
    if port.is_some_and(|p| !is_port(p) || p.trim_start_matches('0').parse::<u16>().is_err() && p.bytes().any(|b| b != b'0')) {
        return None;
    }
    if !is_host(host) && !(port.is_some() && is_label(host)) {
        return None;
    }
    let host = if host == "0.0.0.0" { "localhost" } else { host };
    let port = port.map(|p| format!(":{p}")).unwrap_or_default();
    Some(format!("{}{host}{port}{rest}", if is_local(host) { "http://" } else { "https://" }))
}

// -- sites that can be searched ------------------------------------------------------

#[derive(Debug, PartialEq)]
pub struct Site {
    pub name: &'static str,
    pub host: &'static str,
    pub template: &'static str,
    pub aliases: &'static [&'static str],
}

impl Site {
    pub fn url(&self, words: &str) -> String {
        self.template.replace("%s", &quote(words))
    }

    /// The words searched for, if `url` is one of this site's results.
    pub fn query_of(&self, url: &str) -> Option<String> {
        let (want, got) = (split(self.template)?, split(url)?);
        let plain = |h: Option<String>| h.map(|h| h.strip_prefix("www.").map(Into::into).unwrap_or(h));
        if plain(got.host()) != plain(want.host()) {
            return None;
        }
        if let Some((before, after)) = want.path.split_once("%s") {
            let words = got.path.strip_prefix(before)?.strip_suffix(after).filter(|w| !w.is_empty())?;
            return unquote(words).split('/').next().map(Into::into);
        }
        if got.path.trim_end_matches('/') != want.path.trim_end_matches('/') {
            return None;
        }
        // The template's own "%s" is no escape, so it comes through as it is.
        let key = pairs(want.query).find(|(_, v)| v.contains("%s"))?.0;
        let found = pairs(got.query).filter(|(k, _)| *k == key).map(|(_, v)| v.trim().to_string()).find(|v| !v.is_empty());
        found
    }

    fn names(&self) -> impl Iterator<Item = String> + '_ {
        [self.name.to_lowercase(), self.host.into()].into_iter().chain(self.aliases.iter().map(|a| a.to_string()))
    }
}

macro_rules! sites {
    ($($name:literal, $host:literal, $template:literal $(, $alias:literal)*;)*) => {
        &[$(Site { name: $name, host: $host, template: $template, aliases: &[$($alias),*] }),*]
    };
}

pub static SITES: &[Site] = sites! {
    "Google", "google.com", "https://www.google.com/search?q=%s", "g";
    "YouTube", "youtube.com", "https://www.youtube.com/results?search_query=%s", "yt";
    "Reddit", "reddit.com", "https://www.reddit.com/search/?q=%s";
    "Wikipedia", "wikipedia.org", "https://en.wikipedia.org/w/index.php?search=%s", "wiki";
    "GitHub", "github.com", "https://github.com/search?q=%s", "gh";
    "Stack Overflow", "stackoverflow.com", "https://stackoverflow.com/search?q=%s", "so";
    "MDN", "developer.mozilla.org", "https://developer.mozilla.org/en-US/search?q=%s";
    "Amazon", "amazon.com", "https://www.amazon.com/s?k=%s";
    "Maps", "maps.google.com", "https://www.google.com/maps/search/%s";
    "X", "x.com", "https://x.com/search?q=%s", "twitter";
    "ChatGPT", "chatgpt.com", "https://chatgpt.com/?q=%s", "gpt";
    "Claude", "claude.ai", "https://claude.ai/new?q=%s";
    "Perplexity", "perplexity.ai", "https://www.perplexity.ai/search?q=%s";
    "IMDb", "imdb.com", "https://www.imdb.com/find/?q=%s";
    "Spotify", "open.spotify.com", "https://open.spotify.com/search/%s";
    "Figma Community", "figma.com", "https://www.figma.com/community/search?query=%s", "figma";
};

/// The site Tab would search, for the start of its name, host or alias.
pub fn site_for(text: &str, visits: impl Fn(&str) -> f64) -> Option<&'static Site> {
    let typed = text.trim().to_lowercase();
    if typed.chars().count() < 2 || typed.contains('/') {
        return None;
    }
    let mut found: Vec<_> = SITES.iter().filter(|s| s.names().any(|n| n.starts_with(&typed))).collect();
    if let Some(s) = found.iter().find(|s| s.names().any(|n| n == typed)) {
        return Some(s);
    }
    found.sort_by(|a, b| a.name.len().cmp(&b.name.len()).then(visits(b.host).total_cmp(&visits(a.host))));
    let first = *found.first()?;
    let most = found.iter().fold(first, |m, s| if visits(s.host) > visits(m.host) { s } else { m });
    Some(if visits(most.host) >= (3.0 * visits(first.host)).max(10.0) { most } else { first })
}

/// (site, words) for "yt cats": an alias or a one-word name, then words.
pub fn keyword(text: &str) -> Option<(&'static Site, String)> {
    let (first, words) = text.trim().split_once(' ')?;
    let (first, words) = (first.to_lowercase(), words.trim());
    let named = |s: &&Site| {
        s.aliases.contains(&first.as_str())
            || s.aliases.is_empty() && first == s.name.to_lowercase() && first.len() > 3 && first != "claude"
    };
    (!words.is_empty()).then(|| SITES.iter().find(named))?.map(|s| (s, words.into()))
}

// -- typing mistakes -----------------------------------------------------------------

/// Whether `typed` is the start of `word` but for a slip or two. The first
/// letter must be right, or the first two swapped.
pub fn nearly(typed: &str, word: &str) -> bool {
    if word.starts_with(typed) {
        return true;
    }
    let (typed, mut word): (Vec<char>, Vec<char>) = (typed.chars().collect(), word.chars().collect());
    let allowed = match typed.len() {
        0..=3 => return false,
        4..=7 => 1,
        _ => 2,
    };
    if word.len() < 2 || typed[0] != word[0] && (typed[0], typed[1]) != (word[1], word[0]) {
        return false;
    }
    // Damerau distance to every start of the word; only the best counts.
    word.truncate(typed.len() + allowed);
    let (mut before, mut row): (Vec<usize>, Vec<usize>) = (vec![], (0..=word.len()).collect());
    for i in 1..=typed.len() {
        let mut new = vec![i];
        for j in 1..=word.len() {
            let mut cost = (row[j] + 1).min(new[j - 1] + 1).min(row[j - 1] + usize::from(typed[i - 1] != word[j - 1]));
            if i > 1 && j > 1 && typed[i - 1] == word[j - 2] && typed[i - 2] == word[j - 1] {
                cost = cost.min(before[j - 2] + 1);
            }
            new.push(cost);
        }
        if new.iter().all(|&n| n > allowed) {
            return false;
        }
        (before, row) = (row, new);
    }
    row.iter().any(|&n| n <= allowed)
}

// -- an address without its trackers ---------------------------------------------------

const TRACKERS: [&str; 15] = [
    "fbclid", "gclid", "dclid", "gbraid", "wbraid", "msclkid", "yclid", "twclid", "ttclid", "mc_eid", "igshid", "igsh",
    "_hsenc", "_hsmi", "mkt_tok",
];
const SIGNED: [&str; 4] = ["x-amz-signature", "x-goog-signature", "signature", "sig"];

/// The address without what only tells the site who shared it. The rest keeps
/// its order and spelling; a signed address is left alone.
pub fn clean(url: &str) -> String {
    let (head, fragment) = url.split_at(url.find('#').unwrap_or(url.len()));
    let Some((base, query)) = head.split_once('?') else { return url.into() };
    let name = |p: &str| p.split('=').next().unwrap_or("").to_lowercase();
    if query.split('&').any(|p| SIGNED.contains(&name(p).as_str())) {
        return url.into();
    }
    let host = split(url).and_then(|s| s.host()).unwrap_or_default();
    let shares = ["youtube.com", "youtu.be", "spotify.com"].iter().any(|e| host.ends_with(e));
    let kept: Vec<_> = query
        .split('&')
        .filter(|p| {
            let n = name(p);
            !(TRACKERS.contains(&n.as_str()) || shares && n == "si" || n.starts_with("utm_"))
        })
        .collect();
    let mark = if kept.is_empty() { "" } else { "?" };
    format!("{base}{mark}{}{fragment}", kept.join("&"))
}
