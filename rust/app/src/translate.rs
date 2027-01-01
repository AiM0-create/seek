//! Translating a page on this computer, with the engine Firefox uses (Bergamot) and
//! Mozilla's models. Nothing of it is in Seek or running until a page is to be
//! translated: the engine and each language come from Mozilla the first time, and it
//! works in processes of its own, which end soon after the last words. The page's
//! side is seek/translate.js; no word of a page leaves the computer.

use adw::prelude::*;
use gtk::{gio, glib, glib::clone};
use seek_core::translate::{self as core, known, language_of, name, route, File};
use serde_json::{json, Value};
use soup::prelude::*;
use std::cell::{Cell, RefCell};
use std::collections::{BTreeMap, BTreeSet};
use std::ffi::OsStr;
use std::fs;
use std::io::{BufRead, Write};
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::time::Duration;
use webkit::javascriptcore as jsc;
use webkit::prelude::WebViewExt;

use crate::app::App;
use crate::engine::{host_of, WORLD};
use crate::held::Held;
use crate::menu::Menu;
use crate::tab::Tab;
use crate::timer::Timer;
use crate::window::Window;

const LOOKS: [u64; 2] = [400, 1500]; // ms after a page begins; and once more when it is all there
const REST: u64 = 45_000; // ms the engine waits for more before it goes
const INDEX_DAYS: u64 = 30;
const MOST_BYTES: u64 = 120 << 20;
const MANY: u64 = 25; // paragraphs left that are worth a second process

#[derive(Clone, Copy, PartialEq)]
pub enum Phase {
    /// The language is being downloaded: percent.
    Coming(u32),
    Working,
    Done,
}

/// A tab's page being, or having been, translated.
#[derive(Clone, Copy, PartialEq)]
pub struct Turned {
    pub from: &'static str,
    pub to: &'static str,
    pub phase: Phase,
    run: u64,
}

/// One process of the engine: a line of texts in, a line of texts out.
struct Helper {
    process: gio::Subprocess,
    input: gio::OutputStream,
    output: gio::DataInputStream,
    busy: Cell<bool>,
}

impl Drop for Helper {
    fn drop(&mut self) {
        self.process.force_exit();
    }
}

#[derive(Default)]
pub struct Translator {
    helpers: RefCell<BTreeMap<String, Vec<Rc<Helper>>>>,
    resting: Timer,
    getting: Cell<bool>,
    runs: Cell<u64>,
    told: RefCell<BTreeSet<String>>,
}

type Trouble = Box<dyn std::error::Error>;

impl App {
    pub fn translations(&self) -> PathBuf {
        self.folders.data.join("translate")
    }

    /// The language pages are translated into.
    pub fn reads(&self) -> &'static str {
        known(&self.text("translate_to")).unwrap_or_else(|| system().first().copied().unwrap_or("en"))
    }

    fn listed(&self, key: &str, code: &str) -> bool {
        self.settings.borrow().values[key].as_array().is_some_and(|all| all.iter().any(|c| c == code))
    }

    fn list(self: &Rc<Self>, key: &str, code: &str, on: bool) {
        let mut all: Vec<String> = serde_json::from_value(self.settings.borrow().values[key].clone()).unwrap_or_default();
        all.retain(|c| c != code);
        if on {
            all.push(code.into());
        }
        self.set(key, json!(all));
    }

    /// A page began in the tab: its language is looked for, soon and again later.
    pub fn tongue_came(self: &Rc<Self>, tab: &Rc<Tab>) {
        self.tongue_went(tab);
        for ms in LOOKS {
            let app = self;
            glib::timeout_add_local_once(Duration::from_millis(ms), clone!(#[weak] app, #[weak] tab, move || app.look_for_tongue(&tab)));
        }
    }

    /// The page goes. Another of the same site, in the same language, is translated too.
    pub fn tongue_went(&self, tab: &Rc<Tab>) {
        if let Some(t) = tab.turned.take() {
            tab.carries.set(Some((host_of(&tab.url.get()), t.from, t.to)));
        }
        tab.tongue.set(None);
    }

    pub fn look_for_tongue(self: &Rc<Self>, tab: &Rc<Tab>) {
        let Some(view) = tab.view().filter(|_| tab.tongue.get().is_none() && tab.url.get().starts_with("http") && !tab.reading.get()) else { return };
        let app = self;
        let none = None::<&gio::Cancellable>;
        view.clone().evaluate_javascript("__seek.tongue()", Some(WORLD), None, none, clone!(#[weak] app, #[weak] tab, move |said| {
            let said: Value = said.ok().and_then(|s| serde_json::from_str(&s.to_str()).ok()).unwrap_or_default();
            if tab.view().as_ref() != Some(&view) || tab.tongue.get().is_some() {
                return;
            }
            let Some(code) = language_of(said["text"].as_str().unwrap_or(""), said["lang"].as_str().unwrap_or("")) else { return };
            tab.tongue.set(Some(code));
            let carried = tab.carries.take().filter(|c| c.0 == host_of(&tab.url.get()) && c.1 == code);
            if let Some((_, from, to)) = carried {
                app.translate(&tab, from, to);
            } else if app.listed("translate_always", code) && code != app.reads() {
                app.translate(&tab, code, app.reads());
            } else if let Some(w) = tab.window() {
                w.changed(&tab);
                // Without the bar there is no button: said once for a site.
                let host = host_of(&tab.url.get());
                let new = app.offers(&tab).is_some() && !w.bar.root.is_visible() && w.active().is_some_and(|t| Rc::ptr_eq(&t, &tab));
                if new && app.translator.told.borrow_mut().insert(host) {
                    let act = clone!(#[weak] app, #[weak] tab, move || if tab.turned.get().is_none() { app.toggle_translation(&tab) });
                    w.toast_with(&format!("This page is in {}", name(code)), vec![("Translate", Box::new(act))]);
                }
            }
        }));
    }

    /// Whether the bar offers it: a page in a language you don't read.
    pub fn offers(&self, tab: &Tab) -> Option<&'static str> {
        let code = tab.tongue.get().filter(|c| *c != self.reads() && !system().contains(c))?;
        (self.is_on("translate_offer") && !self.listed("translate_never", code)).then_some(code)
    }

    /// Translate the page, or put back what it said.
    pub fn toggle_translation(self: &Rc<Self>, tab: &Rc<Tab>) {
        if tab.turned.get().is_some() {
            return self.original(tab);
        }
        let to = self.reads();
        match tab.tongue.get() {
            _ if tab.view().is_none() => {}
            None => self.toast("There is too little on this page to tell its language"),
            Some(from) if from == to => self.toast(&format!("This page is in {} already", name(to))),
            Some(from) => self.translate(tab, from, to),
        }
    }

    fn original(&self, tab: &Rc<Tab>) {
        tab.carries.set(None);
        if tab.turned.take().is_none() {
            return;
        }
        if let Some(view) = tab.view() {
            crate::page::run(&view, "window.__seekWords?.original()");
        }
        if let Some(w) = tab.window() {
            w.changed(tab);
        }
    }

    fn translate(self: &Rc<Self>, tab: &Rc<Tab>, from: &'static str, to: &'static str) {
        let run = self.translator.runs.get() + 1;
        self.translator.runs.set(run);
        tab.turned.set(Some(Turned { from, to, phase: Phase::Working, run }));
        if let Some(w) = tab.window() {
            w.changed(tab);
        }
        let app = self;
        glib::spawn_future_local(clone!(#[strong] app, #[strong] tab, async move {
            if let Err(e) = app.turn(&tab, from, to, run).await {
                if app.is_turning(&tab, run) {
                    eprintln!("seek: a page could not be translated: {e}");
                    app.original(&tab);
                    app.toast(&format!("The page couldn't be translated: {e}"));
                }
            }
        }));
    }

    fn is_turning(&self, tab: &Tab, run: u64) -> bool {
        tab.turned.get().is_some_and(|t| t.run == run)
    }

    fn phase(&self, tab: &Rc<Tab>, run: u64, phase: Phase) {
        let Some(now) = tab.turned.get().filter(|t| t.run == run && t.phase != phase) else { return };
        tab.turned.set(Some(Turned { phase, ..now }));
        if let Some(w) = tab.window() {
            w.changed(tab);
        }
    }

    async fn turn(self: &Rc<Self>, tab: &Rc<Tab>, from: &'static str, to: &'static str, run: u64) -> Result<(), Trouble> {
        let way = route(from, to);
        self.get_languages(tab, &way, run).await?;
        let Some(view) = tab.view().filter(|_| self.is_turning(tab, run)) else { return Ok(()) };
        self.phase(tab, run, Phase::Working);
        let side = if core::right_to_left(from) == core::right_to_left(to) { "" } else if core::right_to_left(to) { "rtl" } else { "ltr" };
        let begin = format!("{}\n__seekWords.begin({}, {})", include_str!("../../../seek/translate.js"), json!(to), json!(side));
        view.evaluate_javascript_future(&begin, Some(WORLD), None).await?;
        self.feed(tab, &view, &way, run, true).await
    }

    /// Words from the page to the engine and back, until the page goes.
    async fn feed(self: &Rc<Self>, tab: &Rc<Tab>, view: &webkit::WebView, way: &[(String, String)], run: u64, first: bool) -> Result<(), Trouble> {
        let mut alone = first && std::thread::available_parallelism().is_ok_and(|n| n.get() >= 6);
        while self.is_turning(tab, run) {
            let said = view.call_async_javascript_function_future("return await __seekWords.next()", None, Some(WORLD), None).await;
            // An error: the page went, and with it what there was to do.
            let Ok(said) = said else { return Ok(()) };
            let said: Value = serde_json::from_str(&said.to_str())?;
            if said["stopped"] == true || !self.is_turning(tab, run) {
                return Ok(());
            }
            // What is on the screen is done; the rest follows unseen.
            if said["done"] == true || said["seen"] == false {
                self.phase(tab, run, Phase::Done);
            }
            if said["done"] == true {
                continue;
            }
            if alone && said["left"].as_u64().unwrap_or(0) > MANY {
                alone = false;
                let (app, way) = (self.clone(), way.to_vec());
                glib::spawn_future_local(clone!(#[strong] tab, #[strong] view, async move {
                    let _ = Box::pin(app.feed(&tab, &view, &way, run, false)).await;
                }));
            }
            let texts = said["texts"].to_string();
            let answer = match self.translator.ask(&self.translations(), way, &texts).await {
                Ok(answer) => answer,
                Err(_) => self.translator.ask(&self.translations(), way, &texts).await?, // a process that died; once more
            };
            if tab.view().as_ref() == Some(view) && self.is_turning(tab, run) {
                crate::page::run(view, &format!("window.__seekWords?.put({}, {answer})", said["id"]));
            }
        }
        Ok(())
    }

    /// The engine and the languages, from Mozilla if they aren't here.
    async fn get_languages(self: &Rc<Self>, tab: &Rc<Tab>, way: &[(String, String)], run: u64) -> Result<(), Trouble> {
        let root = self.translations();
        let missing = || way.iter().filter(|p| !root.join(folder(p)).is_dir()).cloned().collect::<Vec<_>>();
        if missing().is_empty() && root.join(ENGINE).is_file() {
            return Ok(());
        }
        self.phase(tab, run, Phase::Coming(0));
        while self.translator.getting.get() {
            glib::timeout_future(Duration::from_millis(200)).await;
        }
        if !self.is_turning(tab, run) {
            return Ok(());
        }
        self.translator.getting.set(true);
        let got = self.download_languages(tab, missing(), run).await;
        self.translator.getting.set(false);
        got
    }

    async fn download_languages(self: &Rc<Self>, tab: &Rc<Tab>, pairs: Vec<(String, String)>, run: u64) -> Result<(), Trouble> {
        let root = self.translations();
        fs::create_dir_all(&root)?;
        let web = soup::Session::builder().timeout(60).user_agent("Seek").build();
        let index = if pairs.is_empty() { Value::Null } else { index(&web, &root).await? };
        let mut jobs: Vec<(PathBuf, Vec<File>)> = vec![];
        for p in &pairs {
            let files = core::files(&index, &p.0, &p.1);
            if files.is_empty() {
                return Err(format!("there is no translation from {} to {} yet", name(&p.0), name(&p.1)).into());
            }
            jobs.push((root.join(folder(p)), files));
        }
        let engine = !root.join(ENGINE).is_file();
        let all = jobs.iter().flat_map(|j| &j.1).map(|f| f.bytes).sum::<u64>() + if engine { core::ENGINE_BYTES } else { 0 };
        let had = Cell::new(0);
        let more = |n: u64| {
            had.set(had.get() + n);
            self.phase(tab, run, Phase::Coming((had.get() * 100 / all.max(1)).min(99) as u32));
            self.is_turning(tab, run)
        };
        if engine {
            let Some(data) = download(&web, &format!("{}{}", core::FILES, core::ENGINE), &more).await? else { return Ok(()) };
            let to = root.join(ENGINE);
            gio::spawn_blocking(move || keep_if(&to, &data, core::ENGINE_SUM)).await.map_err(|_| "it couldn't be saved")??;
        }
        for (to, files) in jobs {
            let new = to.with_extension("new");
            let _ = fs::remove_dir_all(&new);
            fs::create_dir_all(&new)?;
            for file in files {
                let Some(data) = download(&web, &file.url, &more).await? else {
                    let _ = fs::remove_dir_all(&new);
                    return Ok(());
                };
                let new = new.clone();
                gio::spawn_blocking(move || unpack(&new, &file, &data).map_err(|e| e.to_string())).await.map_err(|_| "it couldn't be unpacked")??;
            }
            fs::rename(&new, &to)?;
        }
        Ok(())
    }

    /// The languages kept, for Settings.
    pub fn languages_kept(&self) -> String {
        let (mut names, mut bytes) = (vec![], 0);
        for entry in fs::read_dir(self.translations()).into_iter().flatten().flatten() {
            let inside = fs::read_dir(entry.path()).into_iter().flatten().flatten().filter_map(|f| f.metadata().ok()).map(|m| m.len()).sum::<u64>();
            bytes += if inside > 0 { inside } else { entry.metadata().map_or(0, |m| m.len()) };
            if let Some((a, b)) = entry.file_name().to_str().and_then(|n| n.split_once('_')) {
                names.push(format!("{} to {}", name(a), name(b)));
            }
        }
        names.sort();
        if names.is_empty() { "None yet. Each comes from Mozilla the first time a page needs it, 15 to 50 MB".into() } else { format!("{}. {} MB", names.join(", "), bytes >> 20) }
    }

    pub fn forget_languages(&self) {
        self.translator.helpers.borrow_mut().clear();
        let _ = fs::remove_dir_all(self.translations());
    }
}

impl Window {
    /// What the bar's button does besides, and the page's menu too.
    pub fn translation_items(self: &Rc<Self>, tab: &Rc<Tab>, menu: &Menu) {
        let app = &self.app;
        let to = app.reads();
        let label = if tab.turned.get().is_some() { "Show Original".into() } else { format!("Translate to {}", name(to)) };
        menu.item(&label, "Ctrl+Shift+Y", clone!(#[weak] app, #[weak] tab, move || app.toggle_translation(&tab)));
        let Some(code) = tab.tongue.get().filter(|c| *c != to) else { return };
        let always = app.listed("translate_always", code);
        let label = if always { format!("Stop Always Translating {}", name(code)) } else { format!("Always Translate {}", name(code)) };
        menu.item(&label, "", clone!(#[weak] app, #[weak] tab, move || {
            app.list("translate_always", code, !always);
            if !always && tab.turned.get().is_none() {
                app.toggle_translation(&tab);
            }
        }));
        let w = self;
        let never = app.listed("translate_never", code);
        let label = if never { format!("Offer to Translate {}", name(code)) } else { format!("Don't Offer for {}", name(code)) };
        menu.item(&label, "", clone!(#[weak] w, #[weak] tab, move || {
            w.app.list("translate_never", code, !never);
            w.changed(&tab);
        }));
    }
}

impl Translator {
    async fn ask(&self, root: &Path, way: &[(String, String)], texts: &str) -> Result<String, Trouble> {
        let key = way.iter().map(folder).collect::<Vec<_>>().join("+");
        let helper = self.helper(root, &key, way)?;
        let helper = match helper {
            Some(h) => h,
            None => loop {
                glib::timeout_future(Duration::from_millis(25)).await;
                if let Some(h) = self.helper(root, &key, way)? {
                    break h;
                }
            },
        };
        let said = glib::future_with_timeout(Duration::from_secs(90), helper.say(texts)).await.unwrap_or_else(|_| Err("it took too long".into()));
        helper.busy.set(false);
        if said.is_err() {
            if let Some(all) = self.helpers.borrow_mut().get_mut(&key) {
                all.retain(|h| !Rc::ptr_eq(h, &helper));
            }
        }
        self.rest();
        said
    }

    /// One that is free, a new one, or None: wait.
    fn helper(&self, root: &Path, key: &str, way: &[(String, String)]) -> Result<Option<Rc<Helper>>, Trouble> {
        let mut all = self.helpers.borrow_mut();
        // One language at a time in memory: what another left idle goes.
        all.iter_mut().filter(|(k, _)| *k != key).for_each(|(_, hs)| hs.retain(|h| h.busy.get()));
        let others: usize = all.iter().filter(|(k, _)| *k != key).map(|(_, hs)| hs.len()).sum();
        let mine = all.entry(key.into()).or_default();
        if let Some(free) = mine.iter().find(|h| !h.busy.get()) {
            free.busy.set(true);
            return Ok(Some(free.clone()));
        }
        if mine.len() >= 2 || !mine.is_empty() && others > 0 {
            return Ok(None);
        }
        let seek = std::env::current_exe()?;
        let engine = root.join(ENGINE);
        let places: Vec<PathBuf> = way.iter().map(|p| root.join(folder(p))).collect();
        let mut words = vec![seek.as_os_str(), OsStr::new("--translate"), engine.as_os_str()];
        words.extend(places.iter().map(|p| p.as_os_str()));
        let process = gio::Subprocess::newv(&words, gio::SubprocessFlags::STDIN_PIPE | gio::SubprocessFlags::STDOUT_PIPE)?;
        let (Some(input), Some(output)) = (process.stdin_pipe(), process.stdout_pipe()) else { return Err("it has no pipes".into()) };
        let helper = Rc::new(Helper { process, input, output: gio::DataInputStream::new(&output), busy: Cell::new(true) });
        mine.push(helper.clone());
        Ok(Some(helper))
    }

    /// The engine holds some 300 MB: once nothing was asked for a while, it goes.
    fn rest(&self) {
        let busy = self.helpers.borrow().values().flatten().any(|h| h.busy.get());
        if busy {
            return self.resting.stop();
        }
        let all: Vec<_> = self.helpers.borrow().values().flatten().map(Rc::downgrade).collect();
        self.resting.start(REST, move || for h in all.iter().filter_map(|h| h.upgrade()) { h.process.force_exit() });
    }

    /// The processes at work, for a test.
    #[cfg(feature = "drive")]
    pub fn pids(&self) -> Vec<String> {
        self.helpers.borrow().values().flatten().filter_map(|h| h.process.identifier()).map(String::from).collect()
    }
}

impl Helper {
    async fn say(&self, texts: &str) -> Result<String, Trouble> {
        let line = format!("{texts}\n").into_bytes();
        self.input.write_all_future(line, glib::Priority::DEFAULT).await.map_err(|e| e.1)?;
        let said = self.output.read_line_utf8_future(glib::Priority::DEFAULT).await?;
        let said = said.ok_or("the translator ended")?;
        if said.starts_with('[') { Ok(said.into()) } else { Err("the translator couldn't".into()) }
    }
}

const ENGINE: &str = "engine-3.0.wasm";

fn folder(pair: &(String, String)) -> String {
    format!("{}_{}", pair.0, pair.1)
}

/// What the system's owner reads.
fn system() -> Vec<&'static str> {
    thread_local!(static READ: Vec<&'static str> = {
        let mut all: Vec<&'static str> = glib::language_names().iter().filter(|l| *l != "C").filter_map(|l| known(l)).collect();
        all.dedup();
        all
    });
    READ.with(Clone::clone)
}

/// Mozilla's list of models, a month old at the most.
async fn index(web: &soup::Session, root: &Path) -> Result<Value, Trouble> {
    let path = root.join("index.json");
    let old = || fs::read(&path).ok().and_then(|d| serde_json::from_slice::<Value>(&d).ok());
    let fresh = fs::metadata(&path).and_then(|m| m.modified()).is_ok_and(|t| t.elapsed().is_ok_and(|e| e.as_secs() < INDEX_DAYS * 86400));
    if let Some(had) = old().filter(|_| fresh) {
        return Ok(had);
    }
    match download(web, core::INDEX, &|_| true).await {
        Ok(Some(data)) => {
            let new: Value = serde_json::from_slice(&data)?;
            fs::write(&path, &data)?;
            Ok(new)
        }
        Ok(None) => Err("it was stopped".into()),
        Err(e) => old().ok_or(e),
    }
}

/// None: `more` said to stop.
async fn download(web: &soup::Session, url: &str, more: &impl Fn(u64) -> bool) -> Result<Option<Vec<u8>>, Trouble> {
    let ask = soup::Message::new("GET", url)?;
    let answer = web.send_future(&ask, glib::Priority::DEFAULT).await.map_err(|_| "Mozilla's server can't be reached")?;
    if ask.status_code() != 200 || ask.uri().is_none_or(|u| u.scheme() != "https") {
        return Err(format!("Mozilla's server answered {}", ask.status_code()).into());
    }
    let mut data = vec![];
    loop {
        let part = answer.read_bytes_future(1 << 17, glib::Priority::DEFAULT).await?;
        if part.is_empty() {
            return Ok(Some(data));
        }
        data.extend_from_slice(&part);
        if data.len() as u64 > MOST_BYTES {
            return Err("a file is too big".into());
        }
        if !more(part.len() as u64) {
            return Ok(None);
        }
    }
}

fn is_sum(data: &[u8], sum: &str) -> bool {
    glib::compute_checksum_for_data(glib::ChecksumType::Sha256, data).is_some_and(|s| s == sum)
}

fn keep_if(to: &Path, data: &[u8], sum: &str) -> Result<(), String> {
    if !is_sum(data, sum) {
        return Err("a file isn't the one it should be".into());
    }
    let new = to.with_extension("tmp");
    fs::write(&new, data).and_then(|()| fs::rename(&new, to)).map_err(|e| e.to_string())
}

fn unpack(into: &Path, file: &File, data: &[u8]) -> Result<(), String> {
    if !is_sum(data, &file.sum) {
        return Err("a file isn't the one it should be".into());
    }
    if file.open_bytes as u64 > 4 * MOST_BYTES {
        return Err("a file is too big".into());
    }
    let open = unzstd(data, file.open_bytes).ok_or("a file couldn't be unpacked (is libzstd installed?)")?;
    if file.kind == "model" && file.name.ends_with("intgemm8.bin") {
        fs::write(into.join("whole"), "").map_err(|e| e.to_string())?;
    }
    keep_if(&into.join(&file.kind), &open, &file.open_sum)
}

/// With the system's own libzstd, which every distribution has for its packages.
fn unzstd(data: &[u8], size: usize) -> Option<Vec<u8>> {
    type Open = unsafe extern "C" fn(*mut libc::c_void, usize, *const libc::c_void, usize) -> usize;
    let mut out = vec![0u8; size];
    unsafe {
        let lib = libc::dlopen(c"libzstd.so.1".as_ptr(), libc::RTLD_NOW);
        if lib.is_null() {
            return None;
        }
        let open = libc::dlsym(lib, c"ZSTD_decompress".as_ptr());
        if open.is_null() {
            return None;
        }
        let open: Open = std::mem::transmute(open);
        // An error comes as a number far past any size.
        (open(out.as_mut_ptr().cast(), out.len(), data.as_ptr().cast(), data.len()) == size).then_some(out)
    }
}

/// `seek --translate ENGINE LANGUAGE…`: lines of texts, as JSON, in and out. No window,
/// no network; it ends when what started it does.
pub fn serve(words: &[String]) -> glib::ExitCode {
    unsafe {
        libc::nice(5);
    }
    match serving(words) {
        Ok(()) => glib::ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("seek: the translator: {e}");
            glib::ExitCode::FAILURE
        }
    }
}

fn serving(words: &[String]) -> Result<(), Trouble> {
    let (engine, places) = words.split_first().ok_or("no engine was named")?;
    let js = jsc::Context::new();
    let run = |code: &str| -> Result<jsc::Value, Trouble> {
        let said = js.evaluate(code);
        if let Some(e) = js.exception() {
            js.clear_exception();
            return Err(e.to_string().into());
        }
        said.ok_or_else(|| "no answer".into())
    };
    let give = |name: &str, path: &Path| -> Result<(), Trouble> {
        let data = fs::read(path)?;
        let array = jsc::Value::new_typed_array(&js, jsc::TypedArrayType::Uint8, data.len());
        unsafe {
            use glib::translate::ToGlibPtr;
            let to = jsc::ffi::jsc_value_typed_array_get_data(array.to_glib_none().0, std::ptr::null_mut());
            if to.is_null() {
                return Err("there is no memory for it".into());
            }
            std::ptr::copy_nonoverlapping(data.as_ptr(), to.cast::<u8>(), data.len());
        }
        js.set_value(name, &array);
        Ok(())
    };
    run(include_str!("../../../seek/translator.js"))?;
    run(include_str!("../../../seek/bergamot.js"))?;
    give("wasm", Path::new(engine))?;
    run("begin(wasm); wasm = null")?;
    let (main, state) = (glib::MainContext::default(), || run("state").map(|s| s.to_str().to_string()));
    while state()?.is_empty() {
        main.iteration(false);
        std::thread::sleep(Duration::from_millis(1));
    }
    if state()? != "ready" {
        return Err("the engine didn't start".into());
    }
    for place in places.iter().map(Path::new) {
        let pair = place.file_name().and_then(|n| n.to_str()).and_then(|n| n.split_once('_')).ok_or("not a language")?;
        run("files = {}")?;
        for kind in ["model", "lex", "vocab", "srcvocab", "trgvocab"].iter().filter(|k| place.join(k).is_file()) {
            give("one", &place.join(kind))?;
            run(&format!("files.{kind} = one; one = null"))?;
        }
        run(&format!("learn({}, {}, {}, files); files = null", json!(pair.0), json!(pair.1), place.join("whole").exists()))?;
    }
    for line in std::io::stdin().lock().lines() {
        js.set_value("asked", &jsc::Value::new_string(&js, Some(&line?)));
        let said = run("translate(asked)").map(|s| s.to_str().to_string()).unwrap_or_else(|e| {
            eprintln!("seek: the translator: {e}");
            "null".into()
        });
        let mut out = std::io::stdout().lock();
        writeln!(out, "{said}")?;
        out.flush()?;
    }
    Ok(())
}

/// For the tab: what is known of its page's language.
pub type Carried = Held<Option<(String, &'static str, &'static str)>>;
