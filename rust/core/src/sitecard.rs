//! The words on the site's card.

use crate::url::{split, unquote};

const SAFE: &str = "Private connection: what you send can't be read on the way";
const UNSAFE: &str = "Not secure: anyone on the network can see what you send";
const BAD_CERT: &str = "Not secure: this site couldn't prove who it is, so someone could read what you send";
const OWN_FILE: &str = "Your own file";

/// (kind, words, icon) for a page's connection: kind is "safe", "unsafe" or
/// "file". None for a page that has none to speak of (about:blank).
pub fn connection(url: &str, bad_cert: bool) -> Option<(&'static str, &'static str, &'static str)> {
    match url.split_once(':')?.0.to_lowercase().as_str() {
        "https" if bad_cert => Some(("unsafe", BAD_CERT, "channel-insecure-symbolic")),
        "https" => Some(("safe", SAFE, "channel-secure-symbolic")),
        "http" => Some(("unsafe", UNSAFE, "channel-insecure-symbolic")),
        "file" => Some(("file", OWN_FILE, "x-office-document-symbolic")),
        _ => None,
    }
}

/// (name, under): the card's first line, and the dim one under it. A site is
/// named by its page's title over its host; a file by its name over its folder.
pub fn heading(url: &str, title: &str) -> (String, String) {
    let parts = split(url);
    if let Some(p) = parts.as_ref().filter(|p| p.scheme == "file") {
        let path = unquote(p.path);
        let path = if path.is_empty() { "/".to_string() } else { path };
        let (folder, name) = path.trim_end_matches('/').rsplit_once('/').unwrap_or(("", path.trim_end_matches('/')));
        let folder = match folder.trim_end_matches('/') {
            // Nothing but slashes stays as it is, as Python's dirname has it.
            "" if path.trim_end_matches('/').contains('/') => format!("{folder}/"),
            "" => "/".into(),
            f => f.into(),
        };
        return (if name.is_empty() { path.clone() } else { name.into() }, folder);
    }
    let netloc = parts.as_ref().map_or("", |p| p.netloc.rsplit_once('@').map_or(p.netloc, |x| x.1));
    let host = netloc.strip_prefix("www.").unwrap_or(netloc);
    let under = if host.is_empty() { url } else { host }.to_string();
    let plain = parts.and_then(|p| p.host()).unwrap_or_default();
    let plain = plain.strip_prefix("www.").unwrap_or(&plain);
    let name = [title.trim(), plain, &under].into_iter().find(|n| !n.is_empty()).unwrap_or("").to_string();
    (name, under)
}

pub fn hidden_count(n: usize) -> String {
    format!("{n} thing{} hidden on this site", if n == 1 { "" } else { "s" })
}

/// 140123 as 140,123.
pub fn thousands(n: u64) -> String {
    let digits = n.to_string();
    let mut out = String::new();
    for (i, c) in digits.chars().enumerate() {
        if i > 0 && (digits.len() - i) % 3 == 0 {
            out.push(',');
        }
        out.push(c);
    }
    out
}

fn tag_word(tag: &str) -> Option<&'static str> {
    Some(match tag {
        "div" => "Box",
        "span" => "Text",
        "p" => "Paragraph",
        "a" => "Link",
        "img" | "picture" => "Image",
        "video" => "Video",
        "audio" => "Audio",
        "iframe" => "Embedded frame",
        "aside" => "Side panel",
        "nav" => "Navigation",
        "header" => "Header",
        "footer" => "Footer",
        "section" => "Section",
        "article" => "Article",
        "main" => "Main content",
        "ul" | "ol" => "List",
        "li" => "List item",
        "button" => "Button",
        "form" => "Form",
        "input" => "Field",
        "table" => "Table",
        "figure" => "Figure",
        "svg" => "Drawing",
        "dialog" => "Dialog",
        "ins" => "Inserted box",
        "blockquote" => "Quote",
        "h1" | "h2" | "h3" | "h4" | "h5" | "h6" => "Heading",
        _ => return None,
    })
}

/// A CSS escape by its code after the backslash, and how long it is.
fn escape(rest: &[char]) -> Option<(u32, usize)> {
    let digits = rest.iter().take(6).take_while(|c| c.is_ascii_hexdigit()).count();
    let code = u32::from_str_radix(&rest[..digits].iter().collect::<String>(), 16).ok()?;
    Some((code, digits + usize::from(rest.get(digits) == Some(&' '))))
}

/// The CSS identifier starting at text[i], unescaped, and where it ends.
fn identifier(text: &[char], mut i: usize) -> (String, usize) {
    let mut out = String::new();
    while let Some(&c) = text.get(i) {
        if c == '\\' && i + 1 < text.len() {
            if let Some((code, long)) = escape(&text[i + 1..]) {
                out.push(char::from_u32(code).filter(|c| *c != '\0').unwrap_or('\u{fffd}'));
                i += 1 + long;
            } else {
                out.push(text[i + 1]);
                i += 2;
            }
        } else if c.is_alphanumeric() || c == '-' || c == '_' || c as u32 > 127 {
            out.push(c);
            i += 1;
        } else {
            break;
        }
    }
    (out, i)
}

/// The last compound selector (what the element itself is), leaving escapes,
/// brackets and parentheses whole.
fn last_compound(sel: &[char]) -> Vec<char> {
    let (mut start, mut depth, mut i) = (0, 0usize, 0);
    while let Some(&c) = sel.get(i) {
        match c {
            '\\' => {
                i += 1 + escape(&sel[i + 1..]).map_or(1, |e| e.1);
                continue;
            }
            '(' | '[' => depth += 1,
            ')' | ']' => depth = depth.saturating_sub(1),
            _ if depth == 0 && (c.is_whitespace() || ">+~".contains(c)) => start = i + 1,
            _ => {}
        }
        i += 1;
    }
    let last: String = sel[start..].iter().collect();
    last.trim().chars().collect()
}

/// The paths a hidden thing's selector is for; none: the whole site. page.js says
/// where something without a name stands from the body down. It used to say only the
/// last steps ("div:nth-of-type(9) > div"), which fit something on most pages: Maps
/// lost its side bar to what was hidden among Google's results. Those count on a
/// site's first page and its search.
pub fn hidden_where(sel: &str) -> &'static [&'static str] {
    let plain = |part: &str| !part.split(':').next().unwrap_or("").contains('-');
    let loose = sel.contains(":nth-of-type") && !sel.starts_with("body") && !sel.contains(['#', '.', '[']) && sel.split(" > ").all(plain);
    if loose { &["/", "/search", "/search/*"] } else { &["/*"] }
}

/// A hidden element named in plain words: what its tag is, and its first class or
/// id. "div.promo-box:nth-of-type(2)" is Box “promo-box”.
pub fn describe_selector(sel: &str) -> String {
    let sel: Vec<char> = sel.trim().chars().collect();
    let compound = last_compound(&sel);
    let none = compound.first().is_some_and(|c| "#.[:*".contains(*c));
    let (tag, mut i) = if none { (String::new(), 0) } else { identifier(&compound, 0) };
    let mut name = String::new();
    while i < compound.len() && name.is_empty() {
        match compound[i] {
            '#' | '.' if i + 1 < compound.len() => (name, i) = identifier(&compound, i + 1),
            c @ ('[' | '(') => {
                let close = if c == '[' { ']' } else { ')' };
                i = compound[i..].iter().position(|x| *x == close).map_or(compound.len(), |j| i + j + 1);
            }
            _ => i += 1,
        }
    }
    let tag = tag.to_lowercase();
    let word = match tag_word(&tag) {
        Some(word) => word.into(),
        None if tag.is_empty() => "Element".into(),
        None => format!("{tag} element"),
    };
    if name.is_empty() { word } else { format!("{word} “{name}”") }
}
