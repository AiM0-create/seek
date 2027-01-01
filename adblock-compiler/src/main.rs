//! seek-adblock: turns Adblock Plus-style filter lists (EasyList, EasyPrivacy,
//! uBlock filters, Brave's lists) into WebKit content-blocker JSON. Brave's
//! own engine (the `adblock` crate, adblock-rust) reads each line; how the
//! lines fit together is decided here, because WebKit's rules only have an
//! order, not Adblock's exceptions:
//!
//! - rules-ads.json: requests. Blocks, then exceptions, then `$important`.
//! - rules-hides.json: elements to hide. A list of its own, because WebKit's
//!   `ignore-previous-rules` undoes every kind of rule before it in the same
//!   list, and a request exception must not bring back what is hidden.
//!   Hides for every site come first, then `$generichide`, then one site's.
//! - pages/hides.bin: of those for every site, the ones known by a class or an
//!   id (hides.rs).
//! - pages/pages.bin: scripts to run on one site (scripts.rs).
//!
//! `site#@#selector` ("don't hide this here") is taken out of the hiding
//! rule it is about. adblock-rust would turn it into "hide this everywhere
//! but there", which hid every `svg` on the web for the sake of one site.
//!
//! Usage: seek-adblock OUTDIR LIST.txt [LIST.txt ...]
//! `!#include X` in lists/NAME.txt is read from lists/NAME--X.

mod hides;
mod scripts;

use adblock::content_blocking::{
    ignore_previous_fp_documents, CbResourceType, CbRule, CbRuleEquivalent, CbType,
};
use adblock::lists::{parse_filter, ParseOptions, ParsedLine};
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};
use std::path::Path;
use std::{env, fs, process};

/// WebKit refuses a list with more than 150,000 rules.
const WEBKIT_MAX_RULES: usize = 150_000;
/// How adblock-rust begins a filter that starts with `||`.
const HOST: &str = "^[^:]+:(//)?([^/]+\\.)?";
/// What Adblock's `^` matches inside an address: anything but these.
const SEPARATOR: &str = "[^a-z0-9_.%-]";

/// The `!#if` names that hold here: like uBlock Origin Lite on Safari, a
/// WebKit engine with rules and scripts, but no way to change a page's HTML.
fn holds(token: &str) -> bool {
    matches!(token, "env_safari" | "env_mv3" | "ext_ubol" | "cap_user_stylesheet" | "true")
}

fn condition(text: &str) -> bool {
    text.split("||").any(|any| {
        any.split("&&").all(|t| {
            let t = t.trim().trim_matches(|c| c == '(' || c == ')');
            match t.strip_prefix('!') {
                Some(t) => !holds(t.trim()),
                None => holds(t),
            }
        })
    })
}

/// The list's filters, with `!#if` and `!#include` followed.
fn lines_of(path: &Path, depth: usize, out: &mut Vec<String>) {
    let text = match fs::read_to_string(path) {
        Ok(t) => t,
        Err(e) => {
            eprintln!("seek-adblock: skipping {}: {e}", path.display());
            return;
        }
    };
    let mut open: Vec<bool> = vec![];
    for line in text.lines().map(str::trim) {
        if let Some(c) = line.strip_prefix("!#if ") {
            open.push(condition(c));
        } else if line == "!#else" {
            if let Some(last) = open.last_mut() {
                *last = !*last;
            }
        } else if line == "!#endif" {
            open.pop();
        } else if !open.iter().all(|&o| o) || line.is_empty() {
        } else if let Some(name) = line.strip_prefix("!#include ") {
            let stem = path.file_stem().unwrap_or_default().to_string_lossy();
            let inner = path.with_file_name(format!("{stem}--{}", name.trim().replace('/', "_")));
            if depth < 3 && inner.is_file() {
                lines_of(&inner, depth + 1, out);
            }
        } else if !line.starts_with('!') && !line.starts_with('[') {
            out.push(line.to_string());
        }
    }
}

/// A request filter's pattern and options.
fn split_options(line: &str) -> (&str, Vec<&str>) {
    if let Some(i) = line.rfind('$') {
        let tail = &line[i + 1..];
        if tail.starts_with(|c: char| c.is_ascii_lowercase() || c == '~' || c.is_ascii_digit()) {
            return (&line[..i], tail.split(',').collect());
        }
    }
    (line, vec![])
}

fn under(host: &str, parent: &str) -> bool {
    host == parent || host.strip_suffix(parent).is_some_and(|h| h.ends_with('.'))
}

fn starred(hosts: &[String]) -> Vec<String> {
    hosts.iter().map(|h| format!("*{}", h.trim_start_matches('*'))).collect()
}

/// A whole kind of element (`svg`, `img`): no list means that for every site.
fn bare_tag(selector: &str) -> bool {
    selector == "*" || selector.chars().all(|c| c.is_ascii_alphanumeric())
}

/// A page's own address. WebKit tries a list's rules on each request a page makes, on
/// the page's main thread, and a hide that isn't only for pages costs there too.
fn page(filter: &str) -> Value {
    json!({"url-filter": filter, "resource-type": ["document"]})
}

/// The host and what is under it, in an address: found at once, where `if-domain` is
/// a rule to look at for every site.
fn site(host: &str) -> Option<String> {
    let host = host.trim_start_matches('*').trim_start_matches('.');
    let plain = !host.is_empty() && host.chars().all(|c| c.is_ascii_alphanumeric() || "._-".contains(c));
    plain.then(|| format!("{HOST}{}[/:]", host.to_lowercase().replace('.', "\\.")))
}

/// A filter with a wildcard is read by WebKit on its own, and to the end of the
/// address, which can be a thousand letters of query: four hundred of those took 4 ms a
/// request. What begins in the path, as nearly all do, needn't look past the `?`.
fn from_the_path(rule: &mut Value) {
    let Some(filter) = rule["trigger"]["url-filter"].as_str() else { return };
    let inner = filter.strip_prefix(".*").unwrap_or(filter);
    if inner.is_empty() || inner.starts_with(['^', '%', '&', '=']) || !(inner.contains(".*") || inner.contains(SEPARATOR)) {
        return;
    }
    let start = if inner.starts_with("://") { "^[^:]+" } else { "^[^?]*" };
    rule["trigger"]["url-filter"] = format!("{start}{inner}").into();
}

#[derive(Default)]
struct Hides {
    rules: Vec<(String, Vec<String>, Vec<String>)>, // selector, only on, not on
    shown: HashMap<String, Vec<String>>,            // selector -> sites that keep it (none: all)
    seen: HashSet<(String, Vec<String>, Vec<String>)>,
}

impl Hides {
    fn add(&mut self, line: &str, rule: CbRule) {
        let Some(selector) = rule.action.selector else { return };
        let on = rule.trigger.if_domain.unwrap_or_default();
        let off = rule.trigger.unless_domain.unwrap_or_default();
        if line.contains("#@#") {
            // Read as an exception, `off` holds the sites named.
            let sites = self.shown.entry(selector).or_default();
            if on.is_empty() && off.is_empty() {
                sites.push(String::new());
            }
            sites.extend(off);
        } else if self.seen.insert((selector.clone(), on.clone(), off.clone())) {
            self.rules.push((selector, on, off));
        }
    }

    /// (hides for every site, hides for some), the exceptions taken out. What `table`
    /// takes is in neither.
    fn finish(self, table: &mut hides::Table) -> (Vec<Value>, Vec<Value>) {
        let hide = |trigger: Value, selector: &str| {
            json!({"action": {"type": "css-display-none", "selector": selector}, "trigger": trigger})
        };
        let (mut plain, mut excepted, mut some) = (vec![], vec![], vec![]);
        for (selector, mut on, mut off) in self.rules {
            let keep = self.shown.get(&selector).map(Vec::as_slice).unwrap_or_default();
            if keep.iter().any(String::is_empty) {
                continue;
            }
            if on.is_empty() {
                if bare_tag(&selector) {
                    continue;
                }
                off.extend(keep.iter().cloned());
                off.sort();
                off.dedup();
                if off.is_empty() && table.add(&selector) {
                } else if off.is_empty() {
                    plain.push(hide(page(".*"), &selector));
                } else {
                    let mut on = page(".*");
                    on["unless-domain"] = json!(starred(&off));
                    excepted.push(hide(on, &selector));
                }
            } else {
                on.retain(|h| !keep.iter().any(|k| under(h, k)));
                some.extend(on.iter().filter_map(|h| Some(hide(page(&site(h)?), &selector))));
            }
        }
        plain.extend(excepted);
        (plain, some)
    }
}

#[derive(Default)]
struct Requests {
    blocks: Vec<Value>,
    exceptions: Vec<Value>,
    important: Vec<Value>,
}

fn push(rules: &mut Vec<Value>, rule: &CbRule) {
    rules.push(serde_json::to_value(rule).expect("a rule is always JSON"));
}

/// One request filter into the rules it stands for.
fn request(line: &str, equivalent: CbRuleEquivalent, out: &mut Requests) {
    let (pattern, options) = split_options(line);
    let whole_host = pattern
        .trim_start_matches("@@")
        .strip_prefix("||")
        .and_then(|p| p.strip_suffix('^'))
        .is_some_and(|h| h.chars().all(|c| c.is_ascii_alphanumeric() || c == '.' || c == '-'));
    for mut rule in equivalent {
        // Only kinds WebKit doesn't have (a popup): it would match them all.
        if rule.trigger.resource_type.as_ref().is_some_and(HashSet::is_empty) {
            continue;
        }
        rule.trigger.url_filter = rule.trigger.url_filter.replace("\\^", SEPARATOR);
        let exception = rule.action.typ == CbType::IgnorePreviousRules;
        let list = if exception {
            &mut out.exceptions
        } else if options.contains(&"important") {
            &mut out.important
        } else {
            &mut out.blocks
        };
        if whole_host {
            // Without an end, ||t.co^ would block t.company.com too.
            rule.trigger.url_filter += "[/:]";
        } else if pattern.ends_with('^') && !exception {
            // "A separator, or the end": WebKit has no "or", so two rules.
            let open = rule.trigger.url_filter.clone();
            rule.trigger.url_filter = format!("{open}$");
            push(list, &rule);
            rule.trigger.url_filter = open + SEPARATOR;
        }
        push(list, &rule);
    }
}

/// `@@page$generichide` and its kin: pages where hiding is off. Returns the
/// pages, and whether everything is off there or only the hides for every site.
fn hiding_off(line: &str) -> Option<(CbRule, bool)> {
    if !line.starts_with("@@") {
        return None;
    }
    let (pattern, options) = split_options(line);
    let everything = options.iter().any(|o| matches!(*o, "elemhide" | "ehide" | "document" | "doc" | "all"));
    if !everything && !options.iter().any(|o| matches!(*o, "generichide" | "ghide")) {
        return None;
    }
    let kept: Vec<&str> = options.iter().copied().filter(|o| o.starts_with("domain=")).collect();
    let plain = if kept.is_empty() { pattern.to_string() } else { format!("{pattern}${}", kept.join(",")) };
    let Ok(ParsedLine::Network(f)) = parse_filter(&plain, true, ParseOptions::default()) else { return None };
    let mut rule = CbRuleEquivalent::try_from(ParsedLine::Network(f)).ok()?.into_iter().next()?;
    rule.trigger.url_filter = rule.trigger.url_filter.replace("\\^", SEPARATOR);
    rule.trigger.resource_type = Some(HashSet::from([CbResourceType::Document]));
    rule.trigger.load_type = vec![];
    Some((rule, everything))
}

/// Rules no list has, from the macOS browser Search (MIT, Office Commun):
/// YouTube's and SoundCloud's own ads (YouTubeAds.swift, SoundCloudAds.swift).
fn own_rules() -> (Vec<Value>, Vec<Value>, Vec<Value>) {
    let block = |trigger: Value| json!({"action": {"type": "block"}, "trigger": trigger});
    let youtube = json!(["*youtube.com", "*youtube-nocookie.com"]);
    let soundcloud = json!(["*soundcloud.com"]);
    let mut blocks: Vec<Value> = [
        "/api/stats/ads", "/pagead/", "/ptracking", "/get_midroll_info", "/youtubei/v1/player/ad_break",
        "/pcs/activeview", "/api/stats/qoe\\?.*adformat=",
    ]
    .iter()
    .map(|p| block(json!({"url-filter": format!("^https?://([^/]+\\.)?youtube\\.com{p}")})))
    .collect();
    for f in ["^https?://([^/]+\\.)?google\\.com/pagead/", "^https?://imasdk\\.googleapis\\.com/"] {
        blocks.push(block(json!({"url-filter": f, "if-domain": youtube})));
    }
    blocks.push(block(json!({"url-filter": "^https?://api-v2\\.soundcloud\\.com(:[0-9]+)?/audio-ads"})));
    for host in ["adswizz", "htlbid"] {
        blocks.push(block(json!({"url-filter": format!("^https?://([^/]+\\.)?{host}\\.com[:/]"),
                                 "if-domain": soundcloud})));
    }
    // YouTube's test for a blocker: one line that sets a flag. Let through.
    let last = vec![json!({"action": {"type": "ignore-previous-rules"}, "trigger": {
        "url-filter": "^https?://static\\.doubleclick\\.net/instream/ad_status\\.js", "if-domain": youtube}})];
    let hides = [
        ("youtube.com", concat!(
            "ytd-rich-item-renderer:has(> #content > ytd-ad-slot-renderer), ",
            "ytd-rich-item-renderer:has(ytd-ad-slot-renderer), ",
            "ytd-rich-section-renderer:has(> #content > ytd-statement-banner-renderer), ",
            "ytd-ad-slot-renderer, ytd-in-feed-ad-layout-renderer, ytd-display-ad-renderer, ",
            "ytd-promoted-sparkles-web-renderer, ytd-promoted-video-renderer, ",
            "ytd-compact-promoted-video-renderer, ytd-search-pyv-renderer, ",
            "ytd-banner-promo-renderer, ytd-statement-banner-renderer, ",
            "ytd-video-masthead-ad-v3-renderer, #masthead-ad, ",
            "ytd-companion-slot-renderer, ytd-action-companion-ad-renderer, ",
            "ytd-player-legacy-desktop-watch-ads-renderer")),
        ("soundcloud.com", ".bannerAd"),
    ]
    .iter()
    .map(|(host, sel)| json!({"action": {"type": "css-display-none", "selector": sel}, "trigger": page(&site(host).unwrap())}))
    .collect();
    (blocks, last, hides)
}

/// The two rule lists for these filters, requests and elements to hide, and what
/// the pages look up themselves.
fn convert(lines: &[String]) -> (Vec<Value>, Vec<Value>, hides::Table) {
    let parse = |l| parse_filter(l, true, ParseOptions::default());
    let undone: HashSet<_> = lines
        .iter()
        .filter(|l| l.contains("badfilter"))
        .filter_map(|l| match parse(l) {
            Ok(ParsedLine::Network(f)) if f.is_badfilter() => Some(f.get_id()),
            _ => None,
        })
        .collect();
    let (mut hides, mut table) = (Hides::default(), hides::Table::default());
    let mut requests = Requests::default();
    let (mut generic_off, mut all_off) = (vec![], vec![]);
    let mut seen = HashSet::new();
    for line in lines {
        if !seen.insert(line.as_str()) {
            continue;
        }
        if let Some((rule, everything)) = hiding_off(line) {
            table.off(&rule);
            push(if everything { &mut all_off } else { &mut generic_off }, &rule);
            continue;
        }
        if let Some(selector) = line.strip_prefix("#@#") {
            // For every site: adblock-rust calls this an error.
            hides.shown.entry(selector.trim().to_string()).or_default().push(String::new());
            continue;
        }
        match parse(line) {
            Ok(ParsedLine::Network(f)) => {
                if f.is_badfilter() || undone.contains(&f.get_id()) {
                    continue;
                }
                if let Ok(eq) = CbRuleEquivalent::try_from(ParsedLine::Network(f)) {
                    request(line, eq, &mut requests);
                }
            }
            Ok(ParsedLine::Cosmetic(f)) => {
                if let Ok(rule) = CbRule::try_from(f) {
                    hides.add(line, rule);
                }
            }
            Err(_) => {}
        }
    }

    let (own_blocks, own_last, own_hides) = own_rules();
    let Requests { mut blocks, mut exceptions, important } = requests;
    exceptions.extend(important);
    exceptions.extend(own_last);
    push(&mut exceptions, &ignore_previous_fp_documents());
    // Over WebKit's limit, blocks go from the end; what keeps sites whole stays.
    let room = WEBKIT_MAX_RULES.saturating_sub(exceptions.len() + own_blocks.len());
    if blocks.len() > room {
        eprintln!("seek-adblock: over WebKit's limit, {} blocks left out", blocks.len() - room);
        blocks.truncate(room);
    }
    blocks.extend(own_blocks);
    blocks.extend(exceptions);
    blocks.iter_mut().for_each(from_the_path);

    let (mut every, some) = hides.finish(&mut table);
    let room = WEBKIT_MAX_RULES.saturating_sub(some.len() + own_hides.len() + generic_off.len() + all_off.len());
    every.truncate(room);
    every.extend(generic_off);
    every.extend(some);
    every.extend(own_hides);
    every.extend(all_off);
    (blocks, every, table)
}

/// All of it, or what was there before.
fn write(out: &str, bytes: &[u8]) {
    let tmp = format!("{out}.tmp");
    let made = Path::new(out).parent().map_or(Ok(()), fs::create_dir_all);
    if let Err(e) = made.and_then(|_| fs::write(&tmp, bytes)).and_then(|_| fs::rename(&tmp, out)) {
        eprintln!("seek-adblock: cannot write {out}: {e}");
        process::exit(1);
    }
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.len() < 2 {
        eprintln!("usage: seek-adblock OUTDIR LIST.txt [LIST.txt ...]");
        process::exit(2);
    }
    let mut lines = vec![];
    let mut scripts = scripts::Scripts::default();
    for path in &args[1..] {
        let from = lines.len();
        lines_of(Path::new(path), 0, &mut lines);
        let name = Path::new(path).file_stem().unwrap_or_default().to_string_lossy();
        // The cookie lists' scripts answer a site's question for you, some with yes.
        if !name.contains("cookie") {
            let trusted = name.starts_with("ublock-") || name.starts_with("brave-");
            lines[from..].iter().for_each(|l| scripts.add(l, trusted));
        }
    }
    let count = scripts.count();
    write(&format!("{}/pages/pages.bin", args[0]), &scripts.bytes());
    let (ads, hides, table) = convert(&lines);
    write(&format!("{}/pages/hides.bin", args[0]), &table.bytes());
    for (name, rules) in [("ads", &ads), ("hides", &hides)] {
        write(&format!("{}/rules-{name}.json", args[0]), serde_json::to_string(rules).expect("serialize").as_bytes());
    }
    println!("{} {} {count}", ads.len(), hides.len() + table.len());
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(lines: &[&str]) -> (Vec<Value>, Vec<Value>) {
        let (ads, hides, _) = all(lines);
        (ads, hides)
    }

    fn all(lines: &[&str]) -> (Vec<Value>, Vec<Value>, hides::Table) {
        convert(&lines.iter().map(|l| l.to_string()).collect::<Vec<_>>())
    }

    fn hide<'a>(rules: &'a [Value], selector: &str) -> Option<&'a Value> {
        rules.iter().find(|r| r["action"]["selector"] == selector)
    }

    #[test]
    fn an_exception_never_hides_anything() {
        let (_, h) = run(&["redtube.com#@#svg", "a.com,b.com#@#.logo"]);
        assert!(hide(&h, "svg").is_none() && hide(&h, ".logo").is_none());
    }

    #[test]
    fn an_exception_comes_out_of_the_rule_it_is_about() {
        let (_, h) = run(&["##.ad-slot", "news.com#@#.ad-slot", "x.com,sub.y.com##.promo", "y.com#@#.promo",
                           "##.gone", "#@#.gone", "z.com##.one", "z.com#@#.one"]);
        assert_eq!(hide(&h, ".ad-slot").unwrap()["trigger"]["unless-domain"], json!(["*news.com"]));
        let promo: Vec<_> = h.iter().filter(|r| r["action"]["selector"] == ".promo").collect();
        assert_eq!(promo.len(), 1);
        assert_eq!(promo[0]["trigger"], json!({"url-filter": "^[^:]+:(//)?([^/]+\\.)?x\\.com[/:]", "resource-type": ["document"]}));
        assert!(hide(&h, ".gone").is_none() && hide(&h, ".one").is_none());
    }

    #[test]
    fn what_has_a_class_is_looked_up_and_not_a_rule() {
        let (_, h, table) = all(&["##.ad", "##.ad > b", "##ad-tag", "##.gone", "#@#.gone", "##.some", "a.com#@#.some",
                                  "@@||news.com^$generichide", "@@||x.com/print^$generichide", "@@*$generichide,domain=z.com|y.*"]);
        assert!(hide(&h, ".ad").is_none() && hide(&h, "ad-tag").is_some() && hide(&h, ".some").is_some());
        assert_eq!(table.at(".ad"), [".ad", ".ad > b"]);
        assert!(table.at(".gone").is_empty() && table.at(".some").is_empty());
        assert!(table.has("@news.com") && table.has("@z.com") && table.at("/").len() == 2, "{:?}", table.at("/"));
    }

    #[test]
    fn no_list_hides_every_svg() {
        let (_, h) = run(&["##svg", "a.com##svg"]);
        assert_eq!(h.iter().filter(|r| r["action"]["selector"] == "svg").count(), 1);
    }

    #[test]
    fn a_host_ends_where_it_ends() {
        let (a, _) = run(&["||t.co^", "||x.com/ads^", "||y.com^*/pixel"]);
        assert_eq!(a[0]["trigger"]["url-filter"], "^[^:]+:(//)?([^/]+\\.)?t\\.co[/:]");
        assert!(a[1]["trigger"]["url-filter"].as_str().unwrap().ends_with("ads$"));
        assert!(a[2]["trigger"]["url-filter"].as_str().unwrap().ends_with(&format!("ads{SEPARATOR}")));
        assert!(!a[3]["trigger"]["url-filter"].as_str().unwrap().contains("\\^"));
    }

    #[test]
    fn exceptions_follow_blocks_and_important_follows_them() {
        let (a, _) = run(&["||a.com^$important", "@@||b.com/ok.js", "||b.com^", "||c.com^", "||c.com^$badfilter"]);
        let at = |s: &str| a.iter().position(|r| r["trigger"]["url-filter"].as_str().unwrap().contains(s));
        assert!(at("b\\.com[/:]") < at("ok\\.js") && at("ok\\.js") < at("a\\.com"));
        assert!(at("?c\\.com").is_none());
    }

    #[test]
    fn a_wildcard_stops_at_the_query() {
        let (a, h) = run(&["/stats/*/hit.gif", "://ads.*/spot.js", "&zone=*&rb=", "||x.com/*/ad", "/plain/ad.js", "a.com##.y", "##ad-tag"]);
        let has = |f: &str| a.iter().any(|r| r["trigger"]["url-filter"] == f);
        assert!(has("^[^?]*/stats/.*/hit\\.gif") && has("^[^:]+://ads\\..*/spot\\.js") && has("/plain/ad\\.js"), "{a:?}");
        assert!(has("^[^:]+:(//)?([^/]+\\.)?x\\.com/.*/ad") && has("&zone=.*&rb="), "{a:?}");
        assert!(h.iter().all(|r| r["trigger"]["resource-type"] == json!(["document"])));
    }

    #[test]
    fn popups_alone_block_nothing() {
        let (a, _) = run(&["||pop.com^$popup"]);
        assert!(!a.iter().any(|r| r["trigger"]["url-filter"].as_str().unwrap().contains("pop\\.com")));
    }

    #[test]
    fn generichide_sits_between_every_site_and_one_site() {
        let (a, h) = run(&["news.com##.x", "##ad-tag", "@@||news.com^$generichide"]);
        let kinds: Vec<_> = h[..3].iter().map(|r| r["action"]["type"].as_str().unwrap()).collect();
        assert_eq!(kinds, ["css-display-none", "ignore-previous-rules", "css-display-none"]);
        assert!(!a.iter().any(|r| r["trigger"]["url-filter"].as_str().unwrap().contains("news")));
    }

    #[test]
    fn conditions() {
        assert!(condition("env_safari") && condition("!env_firefox") && !condition("env_mobile"));
        assert!(condition("env_firefox || ext_ubol") && !condition("env_safari && cap_html_filtering"));
    }
}
