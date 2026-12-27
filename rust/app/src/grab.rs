//! What a board keeps of an address: its title and a picture, fetched once with no
//! cookies, and the files its pictures are kept in.

use gtk::{gdk_pixbuf as pixbuf, gio, glib};
use seek_core::boards::{youtube, SMALL};
use seek_core::bookmarks::{tag_end, unescape};
use seek_core::{address::is_local, url};
use soup::prelude::*;
use std::cell::OnceCell;
use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt};
use std::path::PathBuf;
use std::rc::Rc;

use crate::boards::Shelf;
use crate::engine::host_of;

const WAIT_S: u32 = 20;
const PAGE_MOST: usize = 2 << 20; // of a page: what is looked for is near its top
pub const PICTURE_MOST: usize = 30 << 20;
const DOTS_MOST: i64 = 80_000_000; // a small file can unpack to more than the memory there is
const WIDE: i32 = 480; // the small one

fn is_web(url: &str) -> bool {
    url.starts_with("https://") || url.starts_with("http://")
}

/// The value of one of a tag's attributes, its name in lower case.
fn attributes(tag: &str) -> Vec<(String, String)> {
    let (mut rest, mut out) = (tag, vec![]);
    while let Some(eq) = rest.find('=') {
        let name = rest[..eq].split_whitespace().last().unwrap_or("").to_ascii_lowercase();
        let after = rest[eq + 1..].trim_start();
        let (value, next) = match after.chars().next() {
            Some(q @ ('"' | '\'')) => after[1..].split_once(q).unwrap_or((&after[1..], "")),
            _ => after.split_at(after.find(char::is_whitespace).unwrap_or(after.len())),
        };
        out.push((name, unescape(value)));
        rest = next;
    }
    out
}

/// (title, the address of its picture or "") of a page's HTML.
pub fn about(text: &str, page: &str) -> (String, String) {
    let (mut found, mut title) = (std::collections::HashMap::<String, String>::new(), String::new());
    let mut rest = text;
    while let Some(i) = rest.find('<') {
        rest = &rest[i + 1..];
        if let Some(comment) = rest.strip_prefix("!--") {
            rest = comment.split_once("-->").map_or("", |x| x.1);
            continue;
        }
        if !rest.starts_with(|c: char| c.is_ascii_alphabetic() || c == '/') {
            continue;
        }
        let Some(end) = tag_end(rest) else { break };
        let (tag, next) = (&rest[..end], &rest[end + 1..]);
        rest = next;
        let word = tag.split(|c: char| c.is_whitespace() || c == '/').next().unwrap_or("").to_ascii_lowercase();
        // What is inside these isn't the page's own HTML.
        let until = |what: &str| next.to_ascii_lowercase().find(what).unwrap_or(next.len());
        match word.as_str() {
            "meta" => {
                let all = attributes(tag);
                let of = |name: &str| all.iter().find(|a| a.0 == name && !a.1.is_empty()).map(|a| a.1.clone());
                let name = of("property").or_else(|| of("name")).unwrap_or_default().to_lowercase();
                if let Some(content) = of("content") {
                    found.entry(name).or_insert(content);
                }
            }
            "title" if title.is_empty() => {
                let end = until("</title");
                title = unescape(&next[..end]);
                rest = &next[end..];
            }
            "script" => rest = &next[until("</script")..],
            "style" => rest = &next[until("</style")..],
            _ => {}
        }
    }
    let named = found.get("og:title").unwrap_or(&title);
    let title = named.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(300).collect();
    let picture = ["og:image:secure_url", "og:image", "twitter:image"].iter().find_map(|n| found.get(*n));
    (title, picture_at(picture.map_or("", String::as_str), page))
}

/// The address of a picture a page names, or "": a page on the web can't have Seek ask
/// this computer or the network at home for anything.
pub fn picture_at(src: &str, page: &str) -> String {
    let src = src.trim();
    if src.is_empty() {
        return String::new();
    }
    let flags = glib::UriFlags::PARSE_RELAXED | glib::UriFlags::ENCODED;
    let Ok(at) = glib::Uri::resolve_relative(Some(page), src, flags) else { return String::new() };
    let near = |u: &str| is_local(&host_of(u));
    if !is_web(&at) || host_of(&at).is_empty() || near(&at) && !near(page) { String::new() } else { at.into() }
}

/// What is at `url`, and what kind the site says it is. `page`: the one it is for.
pub async fn get(url: &str, most: usize, page: Option<&str>) -> Option<(Vec<u8>, String)> {
    thread_local!(static WEB: OnceCell<soup::Session> = const { OnceCell::new() });
    let agent = || webkit::Settings::new().user_agent().unwrap_or_default();
    let web = WEB.with(|w| w.get_or_init(|| soup::Session::builder().timeout(WAIT_S).user_agent(agent()).build()).clone());
    let ask = soup::Message::new("GET", url).ok()?;
    if let Some(page) = page.filter(|p| p.starts_with("https://")) {
        // Some sites give their pictures to their own pages only.
        ask.request_headers()?.append("Referer", &format!("https://{}/", page[8..].split(['/', '?', '#']).next()?));
    }
    let answer = web.send_future(&ask, glib::Priority::DEFAULT).await.ok()?;
    if ask.status_code() != 200 {
        return None;
    }
    let kind = ask.response_headers()?.one("Content-Type").unwrap_or_default().to_lowercase();
    let mut data = vec![];
    loop {
        let more = answer.read_bytes_future(1 << 17, glib::Priority::DEFAULT).await.ok()?;
        if more.is_empty() {
            break;
        }
        data.extend_from_slice(&more);
        if data.len() >= most {
            if kind.starts_with("image/") {
                return None; // half a picture is none
            }
            data.truncate(most);
            break;
        }
    }
    Some((data, kind))
}

/// Keep a picture's bytes, and small: its name and the small one's size. The desktop's
/// own decoder opens it, on another thread (in a sandbox where gdk-pixbuf uses glycin).
pub async fn keep(folder: PathBuf, data: Vec<u8>) -> Option<(String, (i64, i64))> {
    let work = move || {
        let path = folder.join(glib::uuid_string_random().replace('-', ""));
        let kept = || -> Option<(String, (i64, i64))> {
            if !folder.is_dir() {
                std::fs::DirBuilder::new().mode(0o700).recursive(true).create(&folder).ok()?;
            }
            let mut file = std::fs::OpenOptions::new().write(true).create_new(true).mode(0o600).open(&path).ok()?;
            std::io::Write::write_all(&mut file, &data).ok()?;
            let (kind, w, h) = pixbuf::Pixbuf::file_info(&path)?;
            if w < 1 || i64::from(w) * i64::from(h) > DOTS_MOST {
                return None;
            }
            let end = kind.extensions().first().map_or("img".into(), |e| e.to_lowercase());
            let small = pixbuf::Pixbuf::from_file_at_scale(&path, WIDE.min(w), -1, true).ok()?;
            let small = small.apply_embedded_orientation().unwrap_or(small);
            let name = format!("{}.{}", path.file_name()?.to_str()?, end.chars().take(5).collect::<String>());
            let whole = folder.join(&name);
            std::fs::rename(&path, &whole).ok()?;
            let (as_kind, options): (_, &[(&str, &str)]) = if small.has_alpha() { ("png", &[]) } else { ("jpeg", &[("quality", "85")]) };
            if small.savev(folder.join(format!("{name}{SMALL}")), as_kind, options).is_err() {
                let _ = std::fs::remove_file(&whole);
                return None;
            }
            Some((name, (small.width().into(), small.height().into())))
        };
        let out = kept();
        if out.is_none() {
            let _ = std::fs::remove_file(&path);
        }
        out
    };
    gio::spawn_blocking(work).await.ok().flatten()
}

/// A picture for an item that is there: it goes on it, unless the item went meanwhile.
async fn add(shelf: &Rc<Shelf>, item: &str, data: Vec<u8>, kind: Option<&str>) {
    let Some((pic, size)) = keep(shelf.folder(), data).await else { return };
    if shelf.item(item).is_none() {
        for name in [pic.clone(), format!("{pic}{SMALL}")] {
            let _ = std::fs::remove_file(shelf.folder().join(name));
        }
        return;
    }
    shelf.change(|all| all.edit(item, |i| {
        (i.pic, i.size) = (pic, size);
        if let Some(kind) = kind {
            i.kind = kind.into();
        }
    }));
}

/// The picture at `src`, for an item that has none yet.
pub fn with_picture(shelf: &Rc<Shelf>, item: &str, src: &str) {
    let (shelf, item, src) = (shelf.clone(), item.to_string(), src.to_string());
    glib::spawn_future_local(async move {
        let page = shelf.item(&item).map(|i| i.url);
        if let Some((data, _)) = get(&src, PICTURE_MOST, page.as_deref()).await {
            add(&shelf, &item, data, None).await;
        }
    });
}

/// Fill in the title and the picture of a link that was only pasted. An address that is
/// a picture becomes one.
pub fn fetch(shelf: &Rc<Shelf>, id: &str) {
    let (shelf, id) = (shelf.clone(), id.to_string());
    let Some(item) = shelf.item(&id) else { return };
    glib::spawn_future_local(async move {
        let address = item.url;
        let (title, at) = match youtube(&address) {
            Some(video) => {
                let watch = url::quote_plus(&format!("https://www.youtube.com/watch?v={video}"));
                let told = get(&format!("https://www.youtube.com/oembed?format=json&url={watch}"), PAGE_MOST, None).await;
                let told = told.and_then(|(data, _)| serde_json::from_slice::<serde_json::Value>(&data).ok());
                let title = told.and_then(|t| Some(t["title"].as_str()?.chars().take(300).collect())).unwrap_or_default();
                (title, format!("https://i.ytimg.com/vi/{video}/hqdefault.jpg"))
            }
            None if is_web(&address) => {
                let Some((data, kind)) = get(&address, PAGE_MOST, None).await else { return };
                if kind.starts_with("image/") {
                    return add(&shelf, &id, data, Some("picture")).await;
                }
                about(&words(&data, &kind), &address)
            }
            None => return,
        };
        if !title.is_empty() && shelf.item(&id).is_some_and(|i| i.title.is_empty()) {
            shelf.change(|all| all.edit(&id, |i| i.title = title));
        }
        if !at.is_empty() && shelf.item(&id).is_some() {
            if let Some((data, _)) = get(&at, PICTURE_MOST, Some(&address)).await {
                add(&shelf, &id, data, None).await;
            }
        }
    });
}

/// A page's text, in the letters it says it is in.
fn words(data: &[u8], kind: &str) -> String {
    let top = String::from_utf8_lossy(&data[..data.len().min(4096)]).to_lowercase();
    let named = [top.as_str(), kind].into_iter().find_map(|t| {
        let after = t.split_once("charset=")?.1.trim_start_matches(['"', '\'']);
        Some(after.chars().take_while(|c| c.is_ascii_alphanumeric() || "-_".contains(*c)).collect::<String>())
    });
    match named.filter(|n| !n.is_empty() && n != "utf-8" && n != "utf8") {
        Some(n) => glib::convert_with_fallback(data, "UTF-8", n.as_str(), Some("?")).ok().and_then(|(b, _)| String::from_utf8(b.to_vec()).ok()),
        None => None,
    }
    .unwrap_or_else(|| String::from_utf8_lossy(data).into())
}
