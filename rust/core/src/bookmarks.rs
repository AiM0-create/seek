//! Bookmarks: a tree of folders in bookmarks.json, and the HTML file every
//! browser reads and writes.
//!
//! An item is {id, title, url} and a folder {id, title, children}. The folder
//! named "Home" at the top fills the new tab's grid.

use crate::history::{bare, page_key};
use crate::storage::fresh_id;
use serde_json::{json, Map, Value};
use std::collections::HashSet;

pub const HOME: &str = "Home";
const HOME_MOST: usize = 16;
const DEEPEST: usize = 64;

#[derive(Clone, Debug, PartialEq)]
pub enum Kind {
    Page(String),
    Folder(Vec<Node>),
}

#[derive(Clone, Debug, PartialEq)]
pub struct Node {
    pub id: String,
    pub title: String,
    pub kind: Kind,
    /// The browser it was brought from.
    pub from: Option<String>,
}

impl Node {
    pub fn page(title: &str, url: &str) -> Self {
        Self { id: fresh_id(), title: title.into(), kind: Kind::Page(url.into()), from: None }
    }

    pub fn folder(title: &str, children: Vec<Node>) -> Self {
        let title = if title.is_empty() { "Folder" } else { title };
        Self { id: fresh_id(), title: title.into(), kind: Kind::Folder(children), from: None }
    }

    pub fn is_folder(&self) -> bool {
        matches!(self.kind, Kind::Folder(_))
    }

    pub fn url(&self) -> Option<&str> {
        match &self.kind {
            Kind::Page(url) => Some(url),
            Kind::Folder(_) => None,
        }
    }

    pub fn children(&self) -> &[Node] {
        match &self.kind {
            Kind::Folder(all) => all,
            Kind::Page(_) => &[],
        }
    }

    pub fn record(&self) -> Value {
        let mut out = Map::new();
        out.insert("id".into(), json!(self.id));
        out.insert("title".into(), json!(self.title));
        match &self.kind {
            Kind::Page(url) => out.insert("url".into(), json!(url)),
            Kind::Folder(all) => out.insert("children".into(), record(all)),
        };
        if let Some(from) = &self.from {
            out.insert("from".into(), json!(from));
        }
        Value::Object(out)
    }
}

pub fn record(nodes: &[Node]) -> Value {
    nodes.iter().map(Node::record).collect()
}

/// A stored tree, read back without trusting it.
pub fn parse(stored: Option<&Value>) -> Vec<Node> {
    checked(stored, 0)
}

fn checked(nodes: Option<&Value>, depth: usize) -> Vec<Node> {
    let mut out = vec![];
    for n in nodes.and_then(Value::as_array).filter(|_| depth < DEEPEST).into_iter().flatten() {
        let text = |key| n.get(key).and_then(Value::as_str);
        let title = text("title").unwrap_or("");
        let mut new = match (n.get("children"), text("url")) {
            (Some(all @ Value::Array(_)), _) => Node::folder(title, checked(Some(all), depth + 1)),
            (_, Some(u)) if ["http://", "https://", "file://"].iter().any(|s| u.starts_with(s)) => Node::page(title, u),
            _ => continue,
        };
        if let Some(id) = text("id").filter(|i| !i.is_empty()) {
            new.id = id.into();
        }
        new.from = text("from").map(String::from);
        out.push(new);
    }
    out
}

fn each<'a>(nodes: &'a [Node], path: &mut Vec<&'a str>, see: &mut dyn FnMut(&'a Node, &[&'a str])) {
    for n in nodes {
        see(n, path);
        path.push(&n.title);
        each(n.children(), path, see);
        path.pop();
    }
}

fn inside<'a>(nodes: &'a mut Vec<Node>, id: &str) -> Option<&'a mut Node> {
    let at = nodes.iter().position(|n| n.id == id || find_in(n.children(), id).is_some())?;
    if nodes[at].id == id {
        return Some(&mut nodes[at]);
    }
    match &mut nodes[at].kind {
        Kind::Folder(all) => inside(all, id),
        Kind::Page(_) => None,
    }
}

fn find_in<'a>(nodes: &'a [Node], id: &str) -> Option<&'a Node> {
    nodes.iter().find_map(|n| if n.id == id { Some(n) } else { find_in(n.children(), id) })
}

/// Where a bookmark was: the folder it was in (None: the top), and its place.
#[derive(Clone, Debug)]
pub struct Removed {
    pub node: Node,
    into: Option<String>,
    at: usize,
}

#[derive(Default)]
pub struct Bookmarks {
    pub tree: Vec<Node>,
    /// The folder last chosen in a page's card: the next goes there too.
    pub last: Option<String>,
}

impl Bookmarks {
    pub fn new(stored: Option<&Value>) -> Self {
        Self { tree: parse(stored), last: None }
    }

    pub fn record(&self) -> Value {
        record(&self.tree)
    }

    // -- reading

    pub fn items(&self) -> Vec<&Node> {
        let mut out = vec![];
        each(&self.tree, &mut vec![], &mut |n, _| if !n.is_folder() { out.push(n) });
        out
    }

    /// Each with the titles of the folders it's in.
    pub fn folders(&self) -> Vec<(&Node, Vec<&str>)> {
        let mut out = vec![];
        each(&self.tree, &mut vec![], &mut |n, path| if n.is_folder() { out.push((n, path.to_vec())) });
        out
    }

    pub fn by_id(&self, id: &str) -> Option<&Node> {
        find_in(&self.tree, id)
    }

    /// The folder it is in; None at the top.
    pub fn parent(&self, id: &str) -> Option<&Node> {
        self.folders().into_iter().map(|f| f.0).find(|f| f.children().iter().any(|n| n.id == id))
    }

    pub fn find(&self, url: &str) -> Option<&Node> {
        let key = page_key(url)?;
        self.items().into_iter().find(|n| n.url().and_then(page_key).as_ref() == Some(&key))
    }

    pub fn home(&self) -> Vec<&Node> {
        let f = self.tree.iter().find(|n| n.is_folder() && n.title == HOME);
        f.map(Node::children).unwrap_or_default().iter().filter(|n| !n.is_folder()).take(HOME_MOST).collect()
    }

    /// [(url, title)], best first: the address starts with it, then a word of
    /// the title does, then every word is somewhere.
    pub fn search(&self, text: &str, limit: usize) -> Vec<(String, String)> {
        let lower = text.trim().to_lowercase();
        let typed = bare(&lower);
        let words: Vec<&str> = typed.split_whitespace().collect();
        if typed.chars().count() < 2 || words.is_empty() {
            return vec![];
        }
        let mut found = vec![];
        for n in self.items() {
            let url = n.url().unwrap_or("");
            let (address, title) = (bare(url).to_lowercase(), n.title.to_lowercase());
            let score = if address.starts_with(typed) {
                3
            } else if title.starts_with(typed) || title.split_whitespace().any(|w| w.starts_with(typed)) {
                2
            } else if words.iter().all(|w| format!("{title} {address}").contains(w)) {
                1
            } else {
                continue;
            };
            found.push((-score, address.chars().count(), url, &n.title));
        }
        found.sort();
        let mut seen = HashSet::new();
        let new = found.into_iter().filter(|f| seen.insert(f.2));
        new.take(limit).map(|f| (f.2.into(), f.3.clone())).collect()
    }

    // -- changing: whoever does writes the file, and tells the others

    fn list(&mut self, into: Option<&str>) -> &mut Vec<Node> {
        let there = into.is_some_and(|id| self.by_id(id).is_some_and(Node::is_folder));
        match into.filter(|_| there) {
            Some(id) => match inside(&mut self.tree, id) {
                Some(Node { kind: Kind::Folder(all), .. }) => all,
                _ => unreachable!("it was there a line ago"),
            },
            None => &mut self.tree,
        }
    }

    /// Last in the folder `into`, or at the top. -> its id
    pub fn add(&mut self, node: Node, into: Option<&str>) -> String {
        let id = node.id.clone();
        self.list(into).push(node);
        id
    }

    /// -> what `put_back` needs.
    pub fn remove(&mut self, id: &str) -> Option<Removed> {
        let into = self.parent(id).map(|p| p.id.clone());
        let list = self.list(into.as_deref());
        let at = list.iter().position(|n| n.id == id)?;
        Some(Removed { node: list.remove(at), into, at })
    }

    /// False if it is there already.
    pub fn put_back(&mut self, was: Removed) -> bool {
        if self.by_id(&was.node.id).is_some() {
            return false;
        }
        let list = self.list(was.into.as_deref());
        list.insert(was.at.min(list.len()), was.node);
        true
    }

    pub fn rename(&mut self, id: &str, title: &str, url: Option<&str>) {
        if let Some(n) = inside(&mut self.tree, id) {
            n.title = title.into();
            if let (Kind::Page(old), Some(new)) = (&mut n.kind, url.filter(|u| !u.is_empty())) {
                *old = new.into();
            }
        }
    }

    /// Into a folder, or the top for None, in front of `before` or last; never
    /// into itself.
    pub fn shift(&mut self, id: &str, into: Option<&str>, before: Option<&str>) -> bool {
        let Some(node) = self.by_id(id) else { return false };
        if before == Some(id) || into.is_some_and(|i| i == id || find_in(node.children(), i).is_some()) {
            return false;
        }
        let Some(was) = self.remove(id) else { return false };
        let list = self.list(into);
        let at = before.and_then(|b| list.iter().position(|n| n.id == b)).unwrap_or(list.len());
        list.insert(at, was.node);
        true
    }

    /// Bring in another tree, folder by folder by title. An address already in
    /// the same folder is left alone. -> (new, already here)
    pub fn merge(&mut self, nodes: Vec<Node>, source: Option<&str>) -> (usize, usize) {
        fn into(mine: &mut Vec<Node>, theirs: Vec<Node>, source: Option<&str>, counts: &mut (usize, usize)) {
            let mut here: HashSet<_> = mine.iter().filter_map(|n| n.url().map(page_key)).collect();
            let source_of = || source.filter(|s| !s.is_empty()).map(String::from);
            for n in theirs {
                match n.kind {
                    Kind::Folder(children) => {
                        if let Some(Node { kind: Kind::Folder(all), .. }) =
                            mine.iter_mut().find(|m| m.is_folder() && m.title == n.title)
                        {
                            into(all, children, source, counts);
                            continue;
                        }
                        let mut all = vec![];
                        into(&mut all, children, source, counts);
                        if !all.is_empty() {
                            mine.push(Node { from: source_of(), ..Node::folder(&n.title, all) });
                        }
                    }
                    Kind::Page(url) => {
                        if here.insert(page_key(&url)) {
                            mine.push(Node { from: source_of(), ..Node::page(&n.title, &url) });
                            counts.0 += 1;
                        } else {
                            counts.1 += 1;
                        }
                    }
                }
            }
        }
        let mut counts = (0, 0);
        into(&mut self.tree, nodes, source, &mut counts);
        counts
    }

    /// Take out what an import brought (Replace), and its emptied folders.
    pub fn drop_from(&mut self, source: &str) {
        fn sift(nodes: &mut Vec<Node>, source: &str) {
            nodes.retain_mut(|n| {
                let theirs = n.from.as_deref() == Some(source);
                match &mut n.kind {
                    Kind::Folder(all) => {
                        sift(all, source);
                        !(theirs && all.is_empty())
                    }
                    Kind::Page(_) => !theirs,
                }
            });
        }
        sift(&mut self.tree, source);
    }

    // -- the file every browser knows

    pub fn to_html(&self, now: i64) -> String {
        fn write(out: &mut String, nodes: &[Node], pad: &str, now: i64) {
            for n in nodes {
                let title = escape(&n.title);
                match &n.kind {
                    Kind::Folder(all) => {
                        *out += &format!("{pad}<DT><H3 ADD_DATE=\"{now}\">{title}</H3>\n{pad}<DL><p>\n");
                        write(out, all, &format!("{pad}    "), now);
                        *out += &format!("{pad}</DL><p>\n");
                    }
                    Kind::Page(url) => *out += &format!("{pad}<DT><A HREF=\"{}\" ADD_DATE=\"{now}\">{title}</A>\n", escape(url)),
                }
            }
        }
        let mut out = String::from(
            "<!DOCTYPE NETSCAPE-Bookmark-file-1>\n\
             <META HTTP-EQUIV=\"Content-Type\" CONTENT=\"text/html; charset=UTF-8\">\n\
             <TITLE>Bookmarks</TITLE>\n<H1>Bookmarks</H1>\n<DL><p>\n",
        );
        write(&mut out, &self.tree, "    ", now);
        out + "</DL><p>\n"
    }
}

fn escape(text: &str) -> String {
    let text = text.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;");
    text.replace('"', "&quot;").replace('\'', "&#x27;")
}

/// &amp; and its like, and letters by number: what browsers write in the file.
pub fn unescape(text: &str) -> String {
    let (mut out, mut rest) = (String::with_capacity(text.len()), text);
    while let Some(i) = rest.find('&') {
        out += &rest[..i];
        rest = &rest[i..];
        let end = rest.find(';').filter(|e| *e < 12);
        let said = end.and_then(|e| match &rest[1..e] {
            "amp" => Some('&'),
            "lt" => Some('<'),
            "gt" => Some('>'),
            "quot" => Some('"'),
            "apos" => Some('\''),
            "nbsp" => Some('\u{a0}'),
            name => {
                let n = name.strip_prefix('#')?;
                let n = match n.strip_prefix(['x', 'X']) {
                    Some(hex) => u32::from_str_radix(hex, 16),
                    None => n.parse(),
                };
                n.ok().and_then(char::from_u32).filter(|c| *c != '\0')
            }
        });
        match (said, end) {
            (Some(c), Some(e)) => {
                out.push(c);
                rest = &rest[e + 1..];
            }
            _ => {
                out.push('&');
                rest = &rest[1..];
            }
        }
    }
    out + rest
}

/// The value of an HREF among a tag's insides.
fn href(tag: &str) -> Option<String> {
    let mut rest = tag;
    while let Some(eq) = rest.find('=') {
        let name = rest[..eq].split_whitespace().last().unwrap_or("").to_ascii_lowercase();
        let after = rest[eq + 1..].trim_start();
        let (value, next) = match after.chars().next() {
            Some(q @ ('"' | '\'')) => after[1..].split_once(q).unwrap_or((&after[1..], "")),
            _ => after.split_at(after.find(char::is_whitespace).unwrap_or(after.len())),
        };
        if name == "href" {
            return Some(unescape(value));
        }
        rest = next;
    }
    None
}

/// Where a tag ends: a ">" that isn't inside quotes.
pub fn tag_end(text: &str) -> Option<usize> {
    let mut quote = None;
    for (i, c) in text.char_indices() {
        match (quote, c) {
            (None, '>') => return Some(i),
            (None, '"' | '\'') if text[..i].trim_end().ends_with('=') => quote = Some(c),
            (Some(q), c) if q == c => quote = None,
            _ => {}
        }
    }
    None
}

pub fn from_html(text: &str) -> Vec<Node> {
    // The folders that are open: None where a list has no name, and is the one it is in.
    let mut open: Vec<Option<Node>> = vec![];
    let (mut top, mut name, mut said, mut link) = (vec![], None::<String>, None::<String>, None::<String>);
    fn put(open: &mut [Option<Node>], top: &mut Vec<Node>, node: Node) {
        match open.iter_mut().rev().flatten().next() {
            Some(Node { kind: Kind::Folder(all), .. }) => all.push(node),
            _ => top.push(node),
        }
    }
    let mut rest = text;
    while let Some(i) = rest.find('<') {
        if let Some(s) = &mut said {
            *s += &unescape(&rest[..i]);
        }
        rest = &rest[i..];
        if let Some(comment) = rest.strip_prefix("<!--") {
            rest = comment.split_once("-->").map_or("", |x| x.1);
            continue;
        }
        if !rest[1..].starts_with(|c: char| c.is_ascii_alphabetic() || "/!?".contains(c)) {
            if let Some(s) = &mut said {
                s.push('<');
            }
            rest = &rest[1..];
            continue;
        }
        let Some(end) = tag_end(rest) else { break };
        let (tag, next) = (&rest[1..end], &rest[end + 1..]);
        rest = next;
        let word = tag.split(|c: char| c.is_whitespace() || c == '>').next().unwrap_or("").to_ascii_lowercase();
        match word.trim_end_matches('/') {
            "h3" => said = Some(String::new()),
            "a" => {
                link = Some(href(&tag[1..]).unwrap_or_default());
                said = Some(String::new());
            }
            "dl" => {
                let deep = open.len() + 1 >= DEEPEST;
                open.push(name.take().filter(|_| !deep).map(|n| Node::folder(&n, vec![])));
            }
            "/h3" => {
                if let Some(s) = said.take() {
                    name = Some(s.trim().into());
                }
            }
            "/a" => {
                if let Some(url) = link.take() {
                    let title = said.take().unwrap_or_default();
                    if url.starts_with("http://") || url.starts_with("https://") {
                        put(&mut open, &mut top, Node::page(title.trim(), &url));
                    }
                }
            }
            "/dl" => {
                if let Some(Some(f)) = open.pop() {
                    put(&mut open, &mut top, f);
                }
            }
            _ => {}
        }
    }
    while let Some(f) = open.pop() {
        if let Some(f) = f {
            put(&mut open, &mut top, f);
        }
    }
    top
}
