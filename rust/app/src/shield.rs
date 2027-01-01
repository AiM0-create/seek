//! The ad blocker: Brave's filter engine, enforced inside WebKit.
//!
//! The filter lists Brave ships with are turned into WebKit content-blocker
//! rules by `seek-adblock` (adblock-compiler), and WebKit applies them in its
//! network stack: an ad never downloads. They are two lists, "ads" (requests)
//! and "hides" (elements), because an exception in WebKit undoes everything
//! before it in its list. What no rule can stop, the lists' small scripts do: the
//! helper in each page's process (page-helper) runs them, and hides what the lists
//! hide on every site, both from files in `pages`.
//!
//! Compiling takes WebKit several seconds and hundreds of megabytes, so it is
//! done by a second Seek (`--compile-rules`) and only when a list has changed.

use adw::prelude::*;
use gtk::{gio, glib, glib::clone};
use seek_core::{memory, sitecard::thousands, storage::Store};
use std::cell::{Cell, RefCell};
use std::collections::BTreeSet;
use std::ffi::OsStr;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::time::Duration;
use soup::prelude::*;

use crate::held::Held;
use crate::motion;
use crate::watchers::Watchers;

const LISTS: [(&str, &str); 10] = [
    ("easylist", "https://easylist.to/easylist/easylist.txt"),
    ("easyprivacy", "https://easylist.to/easylist/easyprivacy.txt"),
    ("ublock-filters", "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/filters.txt"),
    ("ublock-privacy", "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/privacy.txt"),
    ("ublock-quick-fixes", "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/quick-fixes.txt"),
    ("ublock-unbreak", "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/unbreak.txt"),
    ("brave-specific", "https://raw.githubusercontent.com/brave/adblock-lists/master/brave-lists/brave-specific.txt"),
    ("brave-unbreak", "https://raw.githubusercontent.com/brave/adblock-lists/master/brave-unbreak.txt"),
    ("easylist-cookie", "https://secure.fanboy.co.nz/fanboy-cookiemonster.txt"),
    ("ublock-cookies", "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/annoyances-cookies.txt"),
];
const GROUPS: [&str; 2] = ["ads", "hides"]; // what seek-adblock writes: rules-<group>.json
const FORMAT: &str = "4"; // raised when the same lists would give other rules
const MOST_BYTES: usize = 32 << 20; // in one list; the biggest is about 2 MB
const WAIT: Duration = Duration::from_secs(1); // a page is better late with ads than not at all
const QUIET_POLL: Duration = Duration::from_millis(250);

type Waiting = Box<dyn FnOnce()>;

pub struct Shield {
    root: PathBuf,
    store: webkit::UserContentFilterStore,
    filters: Held<Vec<(usize, webkit::UserContentFilter)>>, // by its place in GROUPS
    managers: Held<Vec<webkit::UserContentManager>>,        // that carry them
    allowed: Held<BTreeSet<String>>,
    ready: Cell<bool>,
    waiting: RefCell<Vec<Waiting>>,
    refreshing: Cell<bool>,
    /// What went wrong the last time.
    trouble: Held<Option<String>>,
    pub watchers: Watchers,
}

impl Shield {
    /// `on`: whether it blocks at all (Settings).
    pub fn new(data: &Path, store: &Store, on: bool) -> io::Result<Rc<Self>> {
        let root = data.join("adblock");
        for folder in ["lists", "compiled", "pages"] {
            fs::create_dir_all(root.join(folder))?;
        }
        let allowed = store.read(&root.join("allowed-sites.json")).unwrap_or_default();
        let allowed: BTreeSet<_> = allowed.as_array().into_iter().flatten().filter_map(|h| h.as_str().map(String::from)).collect();
        let shield = Rc::new(Self {
            store: webkit::UserContentFilterStore::new(&root.join("compiled").to_string_lossy()),
            root,
            filters: Held::default(),
            managers: Held::default(),
            allowed: Held::new(allowed),
            ready: Cell::new(false),
            waiting: RefCell::default(),
            refreshing: Cell::new(false),
            trouble: Held::default(),
            watchers: Watchers::default(),
        });
        shield.tell_pages(on);
        Ok(shield)
    }

    /// Where the lists' scripts don't run, for the helper in each page.
    pub fn tell_pages(&self, on: bool) {
        let off = if on { self.allowed.get().into_iter().collect::<Vec<_>>().join("\n") } else { "*".into() };
        if let Err(e) = keep(&self.pages().join("off"), off.as_bytes()) {
            eprintln!("seek: the pages can't be told where not to block: {e}");
        }
    }

    pub fn set_allowed(&self, host: &str, allowed: bool, on: bool) {
        let host = host.strip_prefix("www.").unwrap_or(host).to_string();
        if host.is_empty() {
            return;
        }
        let sites = self.allowed.update(|all| {
            if allowed { all.insert(host) } else { all.remove(&host) };
            all.clone()
        });
        let text = serde_json::to_vec_pretty(&sites).unwrap_or_default();
        if let Err(e) = keep(&self.root.join("allowed-sites.json"), &text) {
            eprintln!("seek: the sites without blocking couldn't be kept: {e}");
        }
        self.tell_pages(on);
    }

    fn rules_made(&self) -> Option<u64> {
        self.stamp().map(|s| s.1).filter(|_| !self.filters.get().is_empty())
    }

    /// How things are, for Settings.
    pub fn status(&self) -> String {
        match (self.refreshing.get(), self.trouble.get(), self.rules_made()) {
            (_, _, Some(rules)) => format!("On · {} rules", thousands(rules)),
            (false, Some(trouble), _) => trouble,
            _ => "Downloading filter lists…".into(),
        }
    }

    pub fn in_short(&self) -> String {
        self.rules_made().map_or_else(|| self.status(), |rules| format!("{} rules", thousands(rules)))
    }

    /// Whether it was turned off for this site.
    pub fn is_allowed(&self, host: &str) -> bool {
        let host = host.strip_prefix("www.").unwrap_or(host);
        self.allowed.get().iter().any(|a| host == a || host.strip_suffix(a.as_str()).is_some_and(|h| h.ends_with('.')))
    }

    /// The folder the pages' helper reads, the only one in here it can.
    pub fn pages(&self) -> PathBuf {
        self.root.join("pages")
    }

    fn pages_told(&self) -> bool {
        ["pages.bin", "hides.bin"].iter().all(|f| self.pages().join(f).exists())
    }

    pub fn attach(&self, manager: &webkit::UserContentManager) {
        self.managers.update(|all| all.push(manager.clone()));
        for (_, filter) in self.filters.get() {
            manager.add_filter(&filter);
        }
    }

    pub fn detach(&self, manager: &webkit::UserContentManager) {
        self.managers.update(|all| all.retain(|m| m != manager));
    }

    /// Run it once the rules are in place, or a second has gone by.
    pub fn when_ready(&self, act: impl FnOnce() + 'static) {
        if self.ready.get() {
            act();
        } else {
            self.waiting.borrow_mut().push(Box::new(act));
        }
    }

    fn set_ready(&self) {
        self.ready.set(true);
        for act in self.waiting.take() {
            act();
        }
    }

    pub fn start(self: &Rc<Self>, refresh_days: f64) {
        glib::timeout_add_local_once(WAIT, clone!(#[weak(rename_to = shield)] self, move || shield.set_ready()));
        glib::spawn_future_local(clone!(#[strong(rename_to = shield)] self, async move {
            let found = shield.load().await;
            let whole = found.len() == GROUPS.len() && shield.pages_told();
            shield.put_in(found);
            shield.set_ready();
            let now = glib::real_time() as f64 / 1e6;
            if !whole || shield.older_than_compiler() || shield.stamp().is_none_or(|s| now - s.0 > refresh_days * 86400.0) {
                shield.refresh().await;
            }
        }));
    }

    /// The compiled rules on disk.
    async fn load(&self) -> Vec<(usize, webkit::UserContentFilter)> {
        let mut found = vec![];
        for (i, group) in GROUPS.iter().enumerate() {
            if let Ok(filter) = self.store.load_future(&id(group)).await {
                found.push((i, filter));
            }
        }
        found
    }

    fn put_in(&self, filters: Vec<(usize, webkit::UserContentFilter)>) {
        self.filters.set(filters.clone());
        for manager in self.managers.get() {
            manager.remove_all_filters();
            for (_, filter) in &filters {
                manager.add_filter(filter);
            }
        }
    }

    /// Seek was updated since the rules were made, and may make better ones.
    fn older_than_compiler(&self) -> bool {
        let made = |path: PathBuf| fs::metadata(path).and_then(|m| m.modified()).ok();
        compiler().and_then(made).is_some_and(|c| made(self.root.join("updated")).is_some_and(|u| u < c))
    }

    /// (when the lists were last refreshed, rules, fingerprint)
    fn stamp(&self) -> Option<(f64, u64, String)> {
        let text = fs::read_to_string(self.root.join("updated")).ok()?;
        let mut parts = text.split_whitespace();
        Some((parts.next()?.parse().ok()?, parts.next()?.parse().ok()?, parts.next()?.into()))
    }

    fn set_stamp(&self, rules: u64, mark: &str) -> io::Result<()> {
        fs::write(self.root.join("updated"), format!("{} {rules} {mark}", glib::real_time() as f64 / 1e6))
    }

    /// The lists again, and the rules when they changed.
    pub async fn refresh(&self) {
        if self.refreshing.replace(true) {
            return;
        }
        self.watchers.tell("lists");
        let made = self.make().await.map_err(|e| e.to_string());
        if let Err(e) = &made {
            eprintln!("seek: the filter rules could not be made: {e}");
        }
        self.trouble.set(made.err().map(|e| format!("The lists weren't updated: {e}")));
        self.refreshing.set(false);
        self.watchers.tell("lists");
    }

    async fn make(&self) -> Result<(), Box<dyn std::error::Error>> {
        let compiler = compiler().ok_or("seek-adblock isn't built (see README)")?;
        let web = soup::Session::builder().timeout(60).user_agent("Seek/0.1").build();
        let mut lists = vec![];
        for (name, url) in LISTS {
            lists.extend(self.fetch(&web, name, url).await);
        }
        if lists.is_empty() {
            return Err("no filter list could be downloaded".into());
        }
        let folder = self.root.join("lists");
        let with = compiler.clone();
        let mark = gio::spawn_blocking(move || fingerprint(&with, &folder)).await.map_err(|_| "a list couldn't be read")??;
        if let Some((_, rules, _)) = self.stamp().filter(|s| s.2 == mark) {
            if self.filters.get().len() == GROUPS.len() && self.pages_told() {
                return Ok(self.set_stamp(rules, &mark)?);
            }
        }
        let made = self.compile(&compiler, &lists).await;
        for group in GROUPS {
            let _ = fs::remove_file(self.rules(group)); // 20 MB of JSON nothing reads again
        }
        self.set_stamp(made?, &mark)?;
        let new = self.load().await;
        if new.len() < GROUPS.len() {
            return Err("the new rules didn't load".into());
        }
        while motion::busy() {
            glib::timeout_future(QUIET_POLL).await;
        }
        self.put_in(new);
        memory::trim();
        Ok(())
    }

    fn rules(&self, group: &str) -> PathBuf {
        self.root.join(format!("rules-{group}.json"))
    }

    /// The lists into rules, and the rules into what WebKit reads. How many.
    async fn compile(&self, compiler: &Path, lists: &[PathBuf]) -> Result<u64, Box<dyn std::error::Error>> {
        let mut words = vec![compiler.as_os_str(), self.root.as_os_str()];
        words.extend(lists.iter().map(|l| l.as_os_str()));
        let said = run(&words, 300).await?;
        let rules = said.split_whitespace().map(str::parse::<u64>).sum::<Result<u64, _>>()?;
        let (seek, store) = (std::env::current_exe()?, self.root.join("compiled"));
        let pairs = GROUPS.map(|g| format!("{}={}", id(g), self.rules(g).display()));
        let mut words = vec![seek.as_os_str(), OsStr::new("--compile-rules"), store.as_os_str()];
        words.extend(pairs.iter().map(OsStr::new));
        run(&words, 600).await?;
        Ok(rules)
    }

    /// One list, with the files it includes beside it (most of uBlock's filters
    /// are in those) as NAME--FILE. Offline, or answered with something that isn't
    /// a list, the copy from last time stays.
    async fn fetch(&self, web: &soup::Session, name: &str, url: &str) -> Option<PathBuf> {
        let folder = self.root.join("lists");
        let path = folder.join(format!("{name}.txt"));
        if let Some(data) = download(web, url).await.filter(|d| d.len() > 100) {
            keep(&path, &data).ok()?;
        }
        let text = fs::read(&path).ok()?;
        for inner in includes(&String::from_utf8_lossy(&text)) {
            let from = format!("{}/{inner}", url.rsplit_once('/')?.0);
            if let Some(data) = download(web, &from).await {
                let _ = keep(&folder.join(format!("{name}--{}", inner.replace('/', "_"))), &data);
            }
        }
        Some(path)
    }
}

fn id(group: &str) -> String {
    format!("seek-shield-{group}")
}

/// A file made beside Seek, wherever it runs from.
pub fn beside(path: &str) -> Option<PathBuf> {
    let seek = std::env::current_exe().ok()?;
    seek.ancestors().skip(1).map(|folder| folder.join(path)).find(|p| p.exists())
}

fn compiler() -> Option<PathBuf> {
    let named = std::env::var_os("SEEK_ADBLOCK").map(PathBuf::from).filter(|p| p.is_file());
    named.or_else(|| beside("adblock-compiler/target/release/seek-adblock")).or_else(|| glib::find_program_in_path("seek-adblock"))
}

fn keep(path: &Path, data: &[u8]) -> io::Result<()> {
    let new = path.with_extension("tmp");
    fs::write(&new, data)?;
    fs::rename(new, path)
}

/// Over https to the end, not too big, and not a page that says sorry.
async fn download(web: &soup::Session, url: &str) -> Option<Vec<u8>> {
    let ask = soup::Message::new("GET", url).ok()?;
    let answer = web.send_future(&ask, glib::Priority::LOW).await.ok()?;
    if ask.status_code() != 200 || ask.uri()?.scheme() != "https" {
        return None;
    }
    let mut data = vec![];
    loop {
        let more = answer.read_bytes_future(1 << 16, glib::Priority::LOW).await.ok()?;
        if more.is_empty() {
            break;
        }
        data.extend_from_slice(&more);
        if data.len() > MOST_BYTES {
            return None;
        }
    }
    (data.iter().find(|b| !b.is_ascii_whitespace()) != Some(&b'<')).then_some(data)
}

/// The files a list includes, none from elsewhere.
fn includes(text: &str) -> Vec<String> {
    let names = text.lines().filter_map(|l| l.strip_prefix("!#include ").map(str::trim_end));
    names.filter(|n| !n.is_empty() && !n.contains(char::is_whitespace) && !n.contains("://") && !n.contains("..")).map(String::from).collect()
}

/// Changes when the compiled rules would: the lists, or what converts them.
fn fingerprint(compiler: &Path, lists: &Path) -> io::Result<String> {
    let mut sum = glib::Checksum::new(glib::ChecksumType::Sha256).ok_or(io::ErrorKind::Unsupported)?;
    sum.update(FORMAT.as_bytes());
    sum.update(&fs::read(compiler)?);
    let mut paths: Vec<_> = fs::read_dir(lists)?.flatten().map(|e| e.path()).filter(|p| p.extension() == Some(OsStr::new("txt"))).collect();
    paths.sort();
    for path in paths {
        sum.update(path.file_name().unwrap_or_default().as_encoded_bytes());
        // Without the comments: every list has the time it was made in one.
        for line in fs::read(&path)?.split_inclusive(|b| *b == b'\n').filter(|l| !l.starts_with(b"! ")) {
            sum.update(line);
        }
    }
    Ok(sum.string().unwrap_or_default().chars().take(16).collect())
}

/// What a program says, once it has ended well.
async fn run(words: &[&OsStr], seconds: u64) -> Result<String, Box<dyn std::error::Error>> {
    let flags = gio::SubprocessFlags::STDOUT_PIPE | gio::SubprocessFlags::STDERR_PIPE;
    let program = gio::Subprocess::newv(words, flags)?;
    let said = glib::future_with_timeout(Duration::from_secs(seconds), program.communicate_utf8_future(None)).await;
    let Ok(said) = said else {
        program.force_exit();
        return Err("it took too long".into());
    };
    let (out, trouble) = said?;
    if !program.is_successful() {
        return Err(trouble.unwrap_or_default().trim().into());
    }
    Ok(out.unwrap_or_default().into())
}

/// `seek --compile-rules STORE ID=RULES.json …`: a process of its own, so that
/// what WebKit needs for it all goes back when it ends.
pub fn compile_rules(words: &[String]) -> glib::ExitCode {
    let Some((store, pairs)) = words.split_first() else { return glib::ExitCode::FAILURE };
    if gtk::init().is_err() {
        return glib::ExitCode::FAILURE;
    }
    seek_core::memory::step_back();
    let store = webkit::UserContentFilterStore::new(store);
    let made = glib::MainContext::default().block_on(async move {
        let mut made = true;
        for (name, path) in pairs.iter().filter_map(|p| p.split_once('=')) {
            if let Err(e) = store.save_from_file_future(name, &gio::File::for_path(path)).await {
                eprintln!("{name}: {e}");
                made = false;
            }
        }
        made
    });
    if made { glib::ExitCode::SUCCESS } else { glib::ExitCode::FAILURE }
}
