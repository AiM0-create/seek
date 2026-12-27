//! Which addresses are a video call.

use crate::url::split;

/// Whether `url` is a call: of a host and those under it, the paths that are one.
pub fn is_call(url: &str) -> bool {
    let Some(a) = split(url).filter(|a| a.scheme == "https") else { return false };
    let host = a.host().unwrap_or_default().to_lowercase();
    let on = |h: &str| host == h || host.strip_suffix(h).is_some_and(|before| before.ends_with('.'));
    let path = a.path.strip_prefix('/').unwrap_or("");
    let (first, rest) = path.split_once('/').map_or((path, None), |(f, r)| (f, Some(r)));
    let under = rest.is_some_and(|r| !r.is_empty());
    if on("meet.google.com") {
        let code = |c: &str| {
            let parts: Vec<&str> = c.split('-').collect();
            parts.iter().map(|p| p.len()).eq([3, 4, 3]) && c.bytes().all(|b| b == b'-' || b.is_ascii_lowercase())
        };
        return (first == "new" || code(first)) && rest.is_none_or(str::is_empty) || first == "lookup" && under;
    }
    if on("zoom.us") {
        return ["j", "s", "w", "wc", "my"].contains(&first) && under;
    }
    if on("teams.microsoft.com") {
        return first == "meet" && under || ["l/meetup-join/", "v2/meetup-join/"].iter().any(|p| path.strip_prefix(p).is_some_and(|r| !r.is_empty()));
    }
    if on("teams.live.com") {
        return first == "meet" && under || path.strip_prefix("l/meetup-join/").is_some_and(|r| !r.is_empty());
    }
    if on("webex.com") {
        return ["meet", "join", "wbxmjs"].iter().any(|p| path.starts_with(p)) || !first.is_empty() && rest.is_some_and(|r| r.starts_with("j.php"));
    }
    if on("meet.jit.si") {
        return !first.is_empty() && rest.is_none();
    }
    on("whereby.com") && !first.is_empty() && rest.is_none() && !["information", "user", "blog", "signup"].iter().any(|p| first.starts_with(p))
}

#[cfg(test)]
mod tests {
    use super::is_call;

    #[test]
    fn calls_and_not() {
        for yes in ["https://meet.google.com/abc-defg-hij", "https://meet.google.com/new", "https://meet.google.com/lookup/x", "https://us02web.zoom.us/j/123?pwd=x",
                    "https://teams.microsoft.com/l/meetup-join/19%3a", "https://teams.live.com/meet/93", "https://a.webex.com/a/j.php?MTID=1",
                    "https://meet.jit.si/Room", "https://whereby.com/room"] {
            assert!(is_call(yes), "{yes}");
        }
        for no in ["https://meet.google.com/", "http://meet.google.com/abc-defg-hij", "https://notzoom.us/j/1", "https://zoom.us/pricing", "https://zoom.us/j/",
                   "https://teams.microsoft.com/", "https://meet.jit.si/", "https://whereby.com/information", "https://example.com/meet/x"] {
            assert!(!is_call(no), "{no}");
        }
    }
}
