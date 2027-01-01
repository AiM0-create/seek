//! `site.com##+js(name, args)`: scripts to run on one site, before its own.
//! WebKit's rules have nothing like it, so these go in a file of their own,
//! pages.bin, that the helper in each page's process (page-helper) looks its
//! site up in. The scripts are Seek's own, seek/scriptlets.js; a list only
//! says which, and with what.
//!
//! pages.bin, numbers little-endian u32:
//!   "SEEKJS1\n", sites, rules, where the script is, its length
//!   sites, by name:  name at, length, its rules at, how many
//!   rules:           text at, length
//!   the rest. In a site's rules the top bit is "not this one here"; OFF is
//!   "none here". Names: `a.com` (and what is under it), `a.*` (any ending),
//!   `>>a.com` (every frame of a page there).

use std::collections::{BTreeMap, HashMap, HashSet};

const SCRIPT: &str = include_str!("../../seek/scriptlets.js");
const NOT: u32 = 1 << 31;
const OFF: u32 = u32::MAX;
/// seek/youtube.js does YouTube's: two at once would trip over each other.
const OWN: [&str; 2] = ["youtube.com", "youtube-nocookie.com"];

/// A script without its comments and indents.
pub fn bare(script: &str) -> String {
    script.lines().map(str::trim).filter(|l| !l.is_empty() && !l.starts_with("//")).flat_map(|l| [l, "\n"]).collect()
}

/// A script by any name the lists have for it.
fn name_of(name: &str) -> Option<&'static str> {
    Some(match name.trim_end_matches(".js") {
        "set" | "set-constant" => "set",
        "aopr" | "abort-on-property-read" => "aopr",
        "aopw" | "abort-on-property-write" => "aopw",
        "acs" | "acis" | "abort-current-script" | "abort-current-inline-script" => "acs",
        "aost" | "abort-on-stack-trace" => "aost",
        "nowoif" | "window.open-defuser" | "no-window-open-if" | "prevent-window-open" => "nowoif",
        "nostif" | "no-setTimeout-if" | "prevent-setTimeout" | "setTimeout-defuser" => "nostif",
        "nosiif" | "no-setInterval-if" | "prevent-setInterval" | "setInterval-defuser" => "nosiif",
        "nano-stb" | "nano-setTimeout-booster" | "adjust-setTimeout" => "nano-stb",
        "nano-sib" | "nano-setInterval-booster" | "adjust-setInterval" => "nano-sib",
        "aeld" | "addEventListener-defuser" | "prevent-addEventListener" => "aeld",
        "noeval" => "noeval",
        "noeval-if" | "prevent-eval-if" => "noeval-if",
        "no-fetch-if" | "prevent-fetch" => "no-fetch-if",
        "no-xhr-if" | "prevent-xhr" => "no-xhr-if",
        "json-prune" => "json-prune",
        "json-prune-fetch-response" => "json-prune-fetch-response",
        "json-prune-xhr-response" => "json-prune-xhr-response",
        "rmnt" | "remove-node-text" => "rmnt",
        "rpnt" | "replace-node-text" | "trusted-rpnt" | "trusted-replace-node-text" => "rpnt",
        "ra" | "remove-attr" => "ra",
        "rc" | "remove-class" => "rc",
        "nowebrtc" => "nowebrtc",
        "popads-dummy" => "popads-dummy",
        _ => return None,
    })
}

/// `a, 'b, c', d\, e`: apart, without the quotes round one or the \ before a comma.
fn arguments(text: &str) -> Vec<String> {
    let mut out = vec![];
    let mut rest = text;
    loop {
        rest = rest.trim_start();
        let quote = rest.chars().next().filter(|c| matches!(c, '\'' | '"' | '`'));
        let closed = quote.and_then(|q| {
            let inner = &rest[1..];
            let end = inner.char_indices().find(|&(i, c)| {
                if c != q || inner[..i].ends_with('\\') {
                    return false;
                }
                let after = inner[i + 1..].trim_start();
                after.is_empty() || after.starts_with(',')
            })?.0;
            Some((inner[..end].replace(&format!("\\{q}"), &q.to_string()), inner[end + 1..].trim_start()))
        });
        let after = match closed {
            // Two quotes with nothing between them are how a list writes "": set's own word for it.
            Some((arg, after)) => {
                out.push(if arg.is_empty() { "''".into() } else { arg });
                after
            }
            None => {
                let mut end = rest.len();
                let mut was = ' ';
                for (i, c) in rest.char_indices() {
                    if c == ',' && was != '\\' {
                        end = i;
                        break;
                    }
                    was = c;
                }
                out.push(rest[..end].trim_end().replace("\\,", ","));
                &rest[end..]
            }
        };
        match after.strip_prefix(',') {
            Some(more) => rest = more,
            None => return out,
        }
    }
}

/// `sites`, whether an exception, and what is between the brackets.
fn split(line: &str) -> Option<(&str, bool, &str)> {
    let inside = line.strip_suffix(')')?;
    if let Some((sites, call)) = inside.split_once("#@#+js(") {
        return Some((sites, true, call));
    }
    inside.split_once("##+js(").map(|(sites, call)| (sites, false, call))
}

/// A name the file can hold, or None for one written as a pattern or a path.
fn site(name: &str) -> Option<String> {
    let (within, host) = match name.strip_suffix(">>") {
        Some(h) => (">>", h),
        None => ("", name),
    };
    let fine = !host.is_empty() && host.len() < 250
        && host.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '-' | '_' | '*'))
        && !host.trim_end_matches(".*").contains('*');
    fine.then(|| format!("{within}{}", host.to_ascii_lowercase()))
}

fn ours(site: &str) -> bool {
    let host = site.trim_start_matches(">>");
    OWN.iter().any(|o| host == *o || host.ends_with(&format!(".{o}"))) || host.ends_with("youtube.*")
}

#[derive(Default)]
pub struct Scripts {
    calls: Vec<String>,
    ids: HashMap<String, u32>,
    sites: BTreeMap<String, Vec<u32>>,
    nowhere: HashSet<u32>,
}

impl Scripts {
    fn id(&mut self, call: String) -> u32 {
        let next = self.calls.len() as u32;
        *self.ids.entry(call).or_insert_with_key(|c| {
            self.calls.push(c.clone());
            next
        })
    }

    /// One line of a list. `trusted`: from a list that may put words of its own in a page.
    pub fn add(&mut self, line: &str, trusted: bool) {
        let Some((sites, exception, inside)) = split(line) else { return };
        let mut args = arguments(inside);
        let rule = if exception && inside.trim().is_empty() {
            OFF
        } else {
            let Some(name) = name_of(&args.remove(0)) else { return };
            if name == "rpnt" && !trusted {
                return;
            }
            while args.last().is_some_and(String::is_empty) {
                args.pop();
            }
            let all: Vec<&str> = std::iter::once(name).chain(args.iter().map(|a| {
                if a == "''" && name != "set" { "" } else { a.as_str() }
            })).collect();
            self.id(serde_json::to_string(&all).expect("words are JSON"))
        };
        if sites.is_empty() {
            if exception && rule != OFF {
                self.nowhere.insert(rule);
            }
            return; // for every site: no list we use asks for it, and none may
        }
        let named: Vec<(bool, String)> = sites.split(',').filter_map(|s| {
            let s = s.trim();
            let (not, s) = s.strip_prefix('~').map_or((false, s), |s| (true, s));
            site(s).map(|s| (not, s))
        }).collect();
        for (not, name) in named {
            if ours(&name) {
                continue;
            }
            let mark = if rule == OFF { OFF } else if not != exception { rule | NOT } else { rule };
            let list = self.sites.entry(name).or_default();
            if !list.contains(&mark) {
                list.push(mark);
            }
        }
    }

    pub fn count(&self) -> usize {
        self.calls.len()
    }

    pub fn bytes(mut self) -> Vec<u8> {
        for list in self.sites.values_mut() {
            list.retain(|r| *r == OFF || !self.nowhere.contains(&(r & !NOT)));
        }
        self.sites.retain(|_, list| !list.is_empty());
        let head = 24 + self.sites.len() * 16 + self.calls.len() * 8;
        let (mut table, mut rest) = (vec![], vec![]);
        let put = |rest: &mut Vec<u8>, bytes: &[u8]| {
            let at = head + rest.len();
            rest.extend(bytes);
            [at as u32, bytes.len() as u32]
        };
        for (name, list) in &self.sites {
            table.extend(put(&mut rest, name.as_bytes()));
            let marks: Vec<u8> = list.iter().flat_map(|r| r.to_le_bytes()).collect();
            table.extend([put(&mut rest, &marks)[0], list.len() as u32]);
        }
        for call in &self.calls {
            table.extend(put(&mut rest, format!("run(...{call});\n").as_bytes()));
        }
        let script = put(&mut rest, bare(SCRIPT).as_bytes());
        let mut out = b"SEEKJS1\n".to_vec();
        for n in [self.sites.len() as u32, self.calls.len() as u32, script[0], script[1]].iter().chain(&table) {
            out.extend(n.to_le_bytes());
        }
        out.extend(rest);
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn made(lines: &[&str]) -> Scripts {
        let mut s = Scripts::default();
        for l in lines {
            s.add(l, true);
        }
        s
    }

    #[test]
    fn arguments_come_apart_at_their_own_commas() {
        assert_eq!(arguments(r"set, a.b, false"), ["set", "a.b", "false"]);
        assert_eq!(arguments(r#"rpnt, script, a\, b, 'x("y", z)'"#), ["rpnt", "script", "a, b", r#"x("y", z)"#]);
        assert_eq!(arguments(r"aeld, , ads"), ["aeld", "", "ads"]);
        assert_eq!(arguments(r"set, a, ''"), ["set", "a", "''"]);
        assert_eq!(arguments(r"nostif, 'it"), ["nostif", "'it"]);
        assert_eq!(arguments("nowoif"), ["nowoif"]);
        assert_eq!(arguments("rmnt, script, 'é'"), ["rmnt", "script", "é"]);
    }

    #[test]
    fn sites_and_the_ones_left_out() {
        let s = made(&["a.com,~b.a.com,c.*,d.com>>,/x[0-9]/,e.com/path##+js(set, ads, false)", "f.com#@#+js(set-constant, ads, false)",
                       "g.com#@#+js()", "h.com##+js(trusted-click-element, .accept)", "www.youtube.com##+js(set, ads, false)",
                       "##+js(set, all, true)"]);
        assert_eq!(s.calls, [r#"["set","ads","false"]"#, r#"["set","all","true"]"#]);
        let names: Vec<_> = s.sites.iter().map(|(n, l)| (n.as_str(), l[0])).collect();
        assert_eq!(names, [(">>d.com", 0), ("a.com", 0), ("b.a.com", NOT), ("c.*", 0), ("f.com", NOT), ("g.com", OFF)]);
    }

    #[test]
    fn an_exception_for_every_site_takes_it_away() {
        let s = made(&["a.com##+js(noeval)", "#@#+js(noeval)", "b.com##+js(aopr, x)"]).bytes();
        assert_eq!(&s[..12], b"SEEKJS1\n\x01\0\0\0");
    }

    #[test]
    fn only_a_trusted_list_puts_words_in_a_page() {
        let mut s = Scripts::default();
        s.add("a.com##+js(rpnt, script, a, b)", false);
        assert_eq!(s.count(), 0);
    }
}
