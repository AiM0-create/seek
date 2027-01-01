//! What to hide on every site, by the class or id it is known by: hides.bin,
//! that the helper in each page's process (page-helper) looks the page's own
//! classes and ids up in. In WebKit's rules each of these costs every page and
//! every frame, whether it has such a thing or not; seek/hides.js has more.
//!
//! hides.bin, numbers little-endian u32:
//!   "SEEKHID1", how many
//!   by hash:  hash, name at, its length, text at, its length
//!   the rest. Names: `.class` and `#id` (text: selectors, one on a line),
//!   `@a.com` (none of it there), `/` (a pattern of the addresses it isn't for),
//!   `!` (the script).

use adblock::content_blocking::CbRule;
use std::collections::BTreeMap;

use crate::scripts::bare;

/// What adblock-rust makes of `||`.
const ANY_HOST: &str = "^[^:]+:(//)?([^/]+\\.)?";

#[derive(Default)]
pub struct Table(BTreeMap<String, Vec<String>>);

/// FNV-1a: page-helper has the same.
fn hash(name: &str) -> u32 {
    name.bytes().fold(0x811c9dc5, |h, b| (h ^ b as u32).wrapping_mul(0x01000193))
}

/// A class or id that anything this selector hides has, or is in something that
/// has. None for what has to stay a rule of WebKit's.
fn key(selector: &str) -> Option<&str> {
    if selector.contains(['\\', ',', '\n']) || selector.contains("::") {
        return None;
    }
    let (mut square, mut round) = (0, 0);
    for (i, c) in selector.char_indices() {
        match c {
            '[' => square += 1,
            ']' => square -= 1,
            '(' => round += 1,
            ')' => round -= 1,
            '.' | '#' if square == 0 && round == 0 => {
                let rest = &selector[i + 1..];
                let end = rest.find(|c: char| !(c.is_alphanumeric() || c == '-' || c == '_' || !c.is_ascii())).unwrap_or(rest.len());
                return (end > 0).then(|| &selector[i..i + 1 + end]);
            }
            _ => {}
        }
    }
    None
}

impl Table {
    /// Whether it took it.
    pub fn add(&mut self, selector: &str) -> bool {
        let Some(key) = key(selector) else { return false };
        self.0.entry(key.into()).or_default().push(selector.into());
        true
    }

    /// A page where the hides for every site are off.
    pub fn off(&mut self, rule: &CbRule) {
        let trigger = &rule.trigger;
        let host = trigger.url_filter.strip_prefix(ANY_HOST).map(|h| h.trim_end_matches('*').replace("\\.", "."));
        let names: Vec<String> = match &trigger.if_domain {
            Some(sites) => sites.iter().map(|s| s.trim_start_matches('*').to_ascii_lowercase()).collect(),
            None => vec![host.unwrap_or_default()],
        };
        for name in names {
            let fine = name.contains('.') && !name.ends_with('.') && name.chars().all(|c| c.is_ascii_alphanumeric() || c == '.' || c == '-');
            if fine {
                self.0.insert(format!("@{name}"), vec![]);
            } else {
                // `a.*`, any ending; or only some of a site's pages.
                let any_end = name.strip_suffix(".*").map(|n| format!("^https?://([^/]+\\.)?{}\\.[^/]+/", n.replace('.', "\\.")));
                let pattern = any_end.filter(|_| trigger.if_domain.is_some()).unwrap_or_else(|| trigger.url_filter.clone());
                self.0.entry("/".into()).or_default().push(format!("(?:{pattern})"));
            }
        }
    }

    /// How many selectors.
    pub fn len(&self) -> usize {
        self.0.iter().filter(|(name, _)| name.starts_with(['.', '#'])).map(|(_, texts)| texts.len()).sum()
    }

    pub fn bytes(&self) -> Vec<u8> {
        let (script, text) = ("!".to_string(), bare(include_str!("../../seek/hides.js")));
        let mut all: Vec<_> = self.0.iter().map(|(name, texts)| (hash(name), name, texts.join(if name == "/" { "|" } else { "\n" }))).collect();
        all.push((hash(&script), &script, text));
        all.sort();
        let head = 12 + all.len() * 20;
        let (mut out, mut rest) = (b"SEEKHID1".to_vec(), Vec::<u8>::new());
        out.extend((all.len() as u32).to_le_bytes());
        for (hash, name, text) in &all {
            out.extend(hash.to_le_bytes());
            for part in [name.as_bytes(), text.as_bytes()] {
                out.extend(((head + rest.len()) as u32).to_le_bytes());
                out.extend((part.len() as u32).to_le_bytes());
                rest.extend(part);
            }
        }
        out.extend(rest);
        out
    }
}

#[cfg(test)]
impl Table {
    pub fn at(&self, name: &str) -> &[String] {
        self.0.get(name).map_or(&[], |t| t)
    }

    pub fn has(&self, name: &str) -> bool {
        self.0.contains_key(name)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_selector_is_known_by_its_first_class_or_id() {
        for (selector, known) in [
            (".ad", Some(".ad")), ("#a-b_c", Some("#a-b_c")), ("div.ad.big", Some(".ad")), (".wrap > .ad", Some(".wrap")),
            ("a[href=\".x\"] .ad", Some(".ad")), ("a[href^=\"https://x.com/\"]", None), ("ad-tag", None),
            ("img:not(.ok)", None), (".a\\:b", None), (".a, .b", None), (".ad::before", None),
        ] {
            assert_eq!(key(selector), known, "{selector}");
        }
    }
}
