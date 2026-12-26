//! Host names as they're safe to show.
//!
//! A name in another alphabet is shown in its own letters only when none of its
//! labels can pass for a Latin one, by Search's rules; otherwise as the punycode
//! it really is: xn--80ak6aa92e.com, not "apple.com" in Cyrillic letters.

use unicode_normalization::UnicodeNormalization;

/// Passes for a plain letter.
const CONFUSED: [u32; 8] = [0xF0, 0xFE, 0x131, 0x138, 0x13F, 0x140, 0x149, 0x17F];
/// A stroke, a slash or a ring, which beside Latin read as - / l or o.
const STROKES: [u32; 7] = [0x30FC, 0x30CE, 0x4E00, 0x4E28, 0x4E36, 0x30FD, 0x30FE];

#[derive(Clone, Copy, PartialEq)]
enum Script {
    Latin,
    Cjk,
    Hangul,
    Arabic,
    Hebrew,
    Thai,
    Devanagari,
}

fn script(v: u32) -> Option<Script> {
    Some(match v {
        0x61..=0x7A | 0xDF..=0xF6 | 0xF8..=0x17F => Script::Latin,
        0x3041..=0x3096 | 0x309D..=0x309F | 0x30A1..=0x30FF | 0x3400..=0x4DBF | 0x4E00..=0x9FFF => Script::Cjk,
        0xAC00..=0xD7A3 => Script::Hangul,
        0x620..=0x64A | 0x660..=0x669 | 0x671..=0x6D3 | 0x6F0..=0x6FF => Script::Arabic,
        0x5D0..=0x5EA => Script::Hebrew,
        0xE01..=0xE3A | 0xE40..=0xE4E | 0xE50..=0xE59 => Script::Thai,
        0x901..=0x939 | 0x93C..=0x94D | 0x950 | 0x966..=0x96F => Script::Devanagari,
        _ => return None,
    })
}

pub fn safe(label: &str) -> bool {
    let (mut latin, mut other, mut strokes) = (false, None, false);
    for c in label.chars().filter(|c| !c.is_ascii_digit() && *c != '-') {
        let v = c as u32;
        if CONFUSED.contains(&v) {
            return false;
        }
        match script(v) {
            None => return false,
            Some(Script::Latin) => latin = true,
            Some(s) if other.is_some_and(|o| o != s) => return false,
            Some(s) => other = Some(s),
        }
        strokes |= STROKES.contains(&v);
    }
    !latin || other.is_none_or(|o| !strokes && matches!(o, Script::Cjk | Script::Hangul))
}

/// The host as it's looked up: other alphabets as punycode.
pub fn ascii_of(host: &str) -> String {
    if host.is_ascii() {
        return host.to_ascii_lowercase();
    }
    let host: String = host.to_lowercase().nfkc().collect();
    let label = |l: &str| if l.is_ascii() { l.into() } else { format!("xn--{}", encode(l)) };
    host.split('.').map(label).collect::<Vec<_>>().join(".")
}

/// The host as it's shown. One unsafe label, and it's all punycode.
pub fn display(host: &str) -> String {
    let host = ascii_of(host);
    let mut shown = vec![];
    for label in host.split('.') {
        match label.strip_prefix("xn--") {
            None => shown.push(label.to_string()),
            Some(code) => match decode(code) {
                Some(text) if !text.is_ascii() && safe(&text) => shown.push(text),
                _ => return host,
            },
        }
    }
    shown.join(".")
}

/// The whole address with its host as it's safe to show.
pub fn address(url: &str) -> String {
    let Some((scheme, rest)) = url.split_once("://") else { return url.into() };
    if !scheme.starts_with(|c: char| c.is_ascii_alphabetic())
        || !scheme.chars().all(|c| c.is_ascii_alphanumeric() || "+.-".contains(c))
    {
        return url.into();
    }
    let user = match rest.find(['/', '?', '#', '@']) {
        Some(i) if rest[i..].starts_with('@') => i + 1,
        _ => 0,
    };
    let after = &rest[user..];
    let host = &after[..after.find(['/', '?', '#', ':', '@', '[', ']']).unwrap_or(after.len())];
    if host.is_empty() {
        return url.into();
    }
    format!("{scheme}://{}{}{}", &rest[..user], display(host), &after[host.len()..])
}

// -- punycode (RFC 3492) -----------------------------------------------------------

fn adapt(delta: u32, points: u32, first: bool) -> u32 {
    let mut delta = if first { delta / 700 } else { delta / 2 };
    delta += delta / points;
    let mut k = 0;
    while delta > 455 {
        delta /= 35;
        k += 36;
    }
    k + 36 * delta / (delta + 38)
}

fn threshold(k: u32, bias: u32) -> u32 {
    k.saturating_sub(bias).clamp(1, 26)
}

pub fn encode(text: &str) -> String {
    let chars: Vec<u32> = text.chars().map(|c| c as u32).collect();
    let mut out: String = text.chars().filter(char::is_ascii).collect();
    let basic = out.len() as u32;
    if basic > 0 {
        out.push('-');
    }
    let digit = |d: u32| char::from(if d < 26 { b'a' + d as u8 } else { b'0' + d as u8 - 26 });
    let (mut n, mut delta, mut bias, mut done) = (128, 0u32, 72, basic);
    while (done as usize) < chars.len() {
        let next = chars.iter().copied().filter(|&c| c >= n).min().unwrap_or(n);
        delta = delta.wrapping_add((next - n).wrapping_mul(done + 1));
        n = next;
        for &c in &chars {
            if c < n {
                delta = delta.wrapping_add(1);
            } else if c == n {
                let (mut q, mut k) = (delta, 36);
                loop {
                    let t = threshold(k, bias);
                    if q < t {
                        break;
                    }
                    out.push(digit(t + (q - t) % (36 - t)));
                    q = (q - t) / (36 - t);
                    k += 36;
                }
                out.push(digit(q));
                bias = adapt(delta, done + 1, done == basic);
                delta = 0;
                done += 1;
            }
        }
        delta = delta.wrapping_add(1);
        n += 1;
    }
    out
}

pub fn decode(code: &str) -> Option<String> {
    if !code.is_ascii() {
        return None;
    }
    let (basic, rest) = code.rsplit_once('-').unwrap_or(("", code));
    let mut out: Vec<char> = basic.chars().collect();
    let (mut n, mut i, mut bias, mut digits) = (128u32, 0u32, 72, rest.bytes().peekable());
    while digits.peek().is_some() {
        let (start, mut w, mut k) = (i, 1u32, 36);
        loop {
            let d = match digits.next()? {
                b @ b'a'..=b'z' => b - b'a',
                b @ b'A'..=b'Z' => b - b'A',
                b @ b'0'..=b'9' => b - b'0' + 26,
                _ => return None,
            } as u32;
            i = i.checked_add(d.checked_mul(w)?)?;
            let t = threshold(k, bias);
            if d < t {
                break;
            }
            w = w.checked_mul(36 - t)?;
            k += 36;
        }
        let len = out.len() as u32 + 1;
        bias = adapt(i - start, len, start == 0 && out.len() == basic.len());
        n = n.checked_add(i / len)?;
        i %= len;
        out.insert(i as usize, char::from_u32(n)?);
        i += 1;
    }
    Some(out.into_iter().collect())
}
