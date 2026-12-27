//! Addresses taken apart and escaped as Python's urllib.parse does it.

pub struct Split<'a> {
    pub scheme: String,
    pub netloc: &'a str,
    pub path: &'a str,
    pub query: &'a str,
    pub fragment: &'a str,
}

/// None where Python raises: brackets that don't close.
pub fn split(url: &str) -> Option<Split<'_>> {
    let (mut scheme, mut rest) = (String::new(), url);
    if let Some((head, tail)) = url.split_once(':') {
        if head.starts_with(|c: char| c.is_ascii_alphabetic())
            && head.chars().all(|c| c.is_ascii_alphanumeric() || "+-.".contains(c))
        {
            scheme = head.to_ascii_lowercase();
            rest = tail;
        }
    }
    let mut netloc = "";
    if let Some(after) = rest.strip_prefix("//") {
        let end = after.find(['/', '?', '#']).unwrap_or(after.len());
        (netloc, rest) = after.split_at(end);
        if netloc.contains('[') != netloc.contains(']') {
            return None;
        }
        if netloc.contains('[') && !bracketed(netloc) {
            return None;
        }
    }
    let (rest, fragment) = rest.split_once('#').unwrap_or((rest, ""));
    let (path, query) = rest.split_once('?').unwrap_or((rest, ""));
    Some(Split { scheme, netloc, path, query, fragment })
}

fn bracketed(netloc: &str) -> bool {
    let host = netloc.rsplit_once('@').map_or(netloc, |x| x.1);
    let Some((before, inside)) = host.split_once('[') else { return false };
    let Some((name, after)) = inside.split_once(']') else { return false };
    before.is_empty()
        && (after.is_empty() || after.starts_with(':'))
        && name.split('%').next().unwrap_or("").parse::<std::net::Ipv6Addr>().is_ok()
}

impl Split<'_> {
    fn host_port(&self) -> (&str, Option<&str>) {
        let at = self.netloc.rsplit_once('@').map_or(self.netloc, |x| x.1);
        if let Some((_, inside)) = at.split_once('[') {
            let (host, after) = inside.split_once(']').unwrap_or((inside, ""));
            return (host, after.split_once(':').map(|x| x.1));
        }
        at.split_once(':').map_or((at, None), |(h, p)| (h, Some(p)))
    }

    pub fn host(&self) -> Option<String> {
        let (host, _) = self.host_port();
        (!host.is_empty()).then(|| host.to_lowercase())
    }

    /// Err for a port that is no port.
    pub fn port(&self) -> Result<Option<u16>, ()> {
        match self.host_port().1 {
            None | Some("") => Ok(None),
            Some(p) if p.bytes().all(|b| b.is_ascii_digit()) => p.parse().map(Some).map_err(|_| ()),
            Some(_) => Err(()),
        }
    }
}

pub fn host_of(address: &str) -> String {
    let host = split(address).and_then(|s| s.host()).unwrap_or_default();
    host.strip_prefix("www.").map(Into::into).unwrap_or(host)
}

pub fn quote(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for b in text.bytes() {
        if b.is_ascii_alphanumeric() || b"-._~".contains(&b) {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    out
}

pub fn quote_plus(text: &str) -> String {
    quote(text).replace("%20", "+")
}

pub fn unquote(text: &str) -> String {
    let (bytes, mut out, mut i) = (text.as_bytes(), Vec::with_capacity(text.len()), 0);
    while i < bytes.len() {
        let hex = |n: usize| bytes.get(i + n).and_then(|&b| (b as char).to_digit(16));
        if let (b'%', Some(a), Some(b)) = (bytes[i], hex(1), hex(2)) {
            out.push((a * 16 + b) as u8);
            i += 3;
        } else {
            out.push(bytes[i]);
            i += 1;
        }
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// The names and values of a query; what has no value is left out.
pub fn pairs(query: &str) -> impl Iterator<Item = (String, String)> + '_ {
    query.split('&').filter_map(|p| {
        let (k, v) = p.split_once('=')?;
        (!v.is_empty()).then(|| (unquote(&k.replace('+', " ")), unquote(&v.replace('+', " "))))
    })
}
