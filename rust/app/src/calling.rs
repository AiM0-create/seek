//! Video calls: WebKitGTK as distributions build it can't make them. rtc.js gives
//! pages what's missing, and this stands between it and the call helper (rust/calls),
//! which knows the network. The helper starts with the first call and stops with the
//! last.

use gtk::{gio, gio::prelude::*, glib, glib::clone};
use serde_json::{json, Value};
use std::cell::{Cell, RefCell};
use std::collections::{HashMap, HashSet};
use std::ffi::OsStr;
use std::path::PathBuf;
use std::rc::Rc;
use std::time::{Duration, Instant};
use webkit::{javascriptcore as jsc, UserContentInjectedFrames as Frames, UserContentManager, UserScript, UserScriptInjectionTime as Time};

use crate::engine::WORLD;
use crate::shield::beside;

const SILENT: Duration = Duration::from_secs(15); // a page that hasn't listened for so long is gone
const LOOK: Duration = Duration::from_secs(5);
const CLOSED: Duration = Duration::from_secs(3); // the same, once a tab has been closed
const MOST_WAITING: usize = 600; // frames a page hasn't fetched: it's behind, and old ones are no use
const MOST_UNWRITTEN: usize = 8 << 20; // the same, of the helper
const MOST_SERVERS: usize = 6;
const LAST_WORDS: Duration = Duration::from_secs(1);

type Answer = Box<dyn FnOnce(&str)>;

struct Page {
    calls: HashSet<String>,
    news: Vec<String>,
    asks: Option<Answer>,
    heard: Instant,
}

struct Helper {
    process: gio::Subprocess,
    unwritten: RefCell<Vec<u8>>,
    writing: Cell<bool>,
    ends: Cell<bool>,
}

#[derive(Default)]
pub struct Calling {
    pages: RefCell<HashMap<String, Page>>,
    of: RefCell<HashMap<String, String>>, // a call: its page
    helper: RefCell<Option<Rc<Helper>>>,
    looking: Cell<bool>,
}

fn program() -> Option<PathBuf> {
    beside("seek-calls").or_else(|| beside("calls/target/release/seek-calls"))
}

fn told(news: Vec<String>) -> String {
    format!("[{}]", news.join(","))
}

async fn look_up(server: &Value) -> Option<Value> {
    let (host, port) = (server["host"].as_str()?, server["port"].as_u64().filter(|p| (1..=65535).contains(p))?);
    let found = gio::Resolver::default().lookup_by_name_future(host).await.ok()?;
    let at = found.iter().find(|a| a.family() == gio::SocketFamily::Ipv4)?;
    let mut out = json!({"at": format!("{}:{port}", at.to_str())});
    if server["user"].is_string() {
        out["user"] = server["user"].clone();
        out["password"] = server["password"].clone();
    }
    Some(out)
}

impl Calling {
    /// Listen to the pages this manager is for: Seek's side before the page's.
    pub fn attach(self: &Rc<Self>, manager: &UserContentManager) {
        manager.register_script_message_handler_with_reply("calling", Some(WORLD));
        manager.connect_script_message_with_reply_received(Some("calling"), clone!(#[strong(rename_to = own)] self, move |_, said, reply| {
            let (reply, context) = (reply.clone(), said.context());
            let answer: Answer = Box::new(move |text| if let Some(context) = &context {
                reply.return_value(&jsc::Value::new_string(context, Some(text)));
            });
            own.asked(&said.to_str(), answer);
            true
        }));
        manager.add_script(&UserScript::for_world(include_str!("../../../seek/rtc-door.js"), Frames::AllFrames, Time::Start, WORLD, &[], &[]));
        manager.add_script(&UserScript::new(include_str!("../../../seek/rtc.js"), Frames::AllFrames, Time::Start, &[], &[]));
    }

    fn asked(self: &Rc<Self>, said: &str, answer: Answer) {
        let said: Value = serde_json::from_str(said).unwrap_or_default();
        let Some(page) = said["page"].as_str() else { return answer("null") };
        if said["hear"] == true {
            return self.hear(page, answer);
        }
        if said["bye"] == true {
            self.forget(page);
        } else if said["tell"].is_object() {
            self.tell(page, &said["tell"]);
        }
        answer("null");
    }

    fn hear(&self, page: &str, answer: Answer) {
        let news = {
            let mut pages = self.pages.borrow_mut();
            let Some(its) = pages.get_mut(page) else {
                drop(pages);
                return answer("null");
            };
            its.heard = Instant::now();
            if its.news.is_empty() {
                its.asks = Some(answer);
                return;
            }
            std::mem::take(&mut its.news)
        };
        answer(&told(news));
    }

    fn tell(self: &Rc<Self>, page: &str, what: &Value) {
        let (call, act) = (what["pc"].as_str().unwrap_or(""), what["do"].as_str().unwrap_or(""));
        if act == "new" && !call.is_empty() && !self.of.borrow().contains_key(call) {
            let fresh = || Page { calls: HashSet::new(), news: vec![], asks: None, heard: Instant::now() };
            self.pages.borrow_mut().entry(page.into()).or_insert_with(fresh).calls.insert(call.into());
            self.of.borrow_mut().insert(call.into(), page.into());
            if !self.start() {
                return self.news(json!({"pc": call, "is": "fault", "why": "no call helper"}).to_string(), call);
            }
        }
        if self.of.borrow().get(call).is_none_or(|p| p != page) {
            return; // another page's call is none of its business
        }
        if act == "new" {
            self.write(&json!({"pc": call, "do": "new", "relay": what["relay"]}));
            return self.find_servers(call, &what["servers"]);
        }
        self.write(what);
        if act == "close" {
            self.end(call);
        }
    }

    /// The servers a page named for its call, by their addresses: the helper can't look
    /// names up.
    fn find_servers(self: &Rc<Self>, call: &str, named: &Value) {
        let named: Vec<Value> = named.as_array().into_iter().flatten().take(MOST_SERVERS).cloned().collect();
        if named.is_empty() {
            return self.write(&json!({"pc": call, "do": "servers", "list": [], "all": true}));
        }
        let left = Rc::new(Cell::new(named.len()));
        for s in named {
            let (call, left) = (call.to_string(), left.clone());
            glib::spawn_future_local(clone!(#[strong(rename_to = own)] self, async move {
                let found = look_up(&s).await;
                left.set(left.get() - 1);
                if own.of.borrow().contains_key(&call) {
                    own.write(&json!({"pc": call, "do": "servers", "list": found.as_slice(), "all": left.get() == 0}));
                }
            }));
        }
    }

    fn news(&self, line: String, call: &str) {
        let Some(page) = self.of.borrow().get(call).cloned() else { return };
        let (answer, news) = {
            let mut pages = self.pages.borrow_mut();
            let Some(its) = pages.get_mut(&page) else { return };
            its.news.push(line);
            if its.news.len() > MOST_WAITING {
                its.news.retain(|l| !l.contains("\"is\":\"frame\""));
            }
            let Some(answer) = its.asks.take() else { return };
            (answer, std::mem::take(&mut its.news))
        };
        answer(&told(news));
    }

    fn end(&self, call: &str) {
        let page = self.of.borrow_mut().remove(call);
        if let Some(page) = page {
            let mut pages = self.pages.borrow_mut();
            let over = pages.get_mut(&page).is_some_and(|its| {
                its.calls.remove(call);
                its.calls.is_empty()
            });
            drop(pages);
            if over {
                self.forget(&page);
            }
        }
        if self.of.borrow().is_empty() {
            self.stop();
        }
    }

    fn forget(&self, page: &str) {
        let Some(its) = self.pages.borrow_mut().remove(page) else { return };
        for call in its.calls {
            self.write(&json!({"pc": call, "do": "close"}));
            self.of.borrow_mut().remove(&call);
        }
        if let Some(answer) = its.asks {
            answer("null");
        }
        if self.of.borrow().is_empty() {
            self.stop();
        }
    }

    // -- the helper ------------------------------------------------------------

    fn start(self: &Rc<Self>) -> bool {
        if self.helper.borrow().is_some() {
            return true;
        }
        let launcher = gio::SubprocessLauncher::new(gio::SubprocessFlags::STDIN_PIPE | gio::SubprocessFlags::STDOUT_PIPE);
        launcher.set_environ(&[]);
        let Some(process) = program().and_then(|p| launcher.spawn(&[OsStr::new(&p)]).ok()) else { return false };
        let Some(out) = process.stdout_pipe() else { return false };
        let helper = Rc::new(Helper { process, unwritten: RefCell::default(), writing: Cell::new(false), ends: Cell::new(false) });
        self.helper.replace(Some(helper.clone()));
        let lines = gio::DataInputStream::new(&out);
        lines.set_buffer_size(1 << 16);
        glib::spawn_future_local(clone!(#[strong(rename_to = own)] self, async move {
            while let Ok(Some(line)) = lines.read_line_utf8_future(glib::Priority::DEFAULT).await {
                if helper.ends.get() {
                    continue;
                }
                let call = serde_json::from_str::<Value>(&line).ok().and_then(|v| v["pc"].as_str().map(String::from));
                if let Some(call) = call {
                    own.news(line.into(), &call);
                }
            }
            own.stopped(&helper);
        }));
        if !self.looking.replace(true) {
            glib::timeout_add_local(LOOK, clone!(#[strong(rename_to = own)] self, move || own.look()));
        }
        true
    }

    fn write(&self, what: &Value) {
        let Some(helper) = self.helper.borrow().clone() else { return };
        let mut rest = helper.unwritten.borrow_mut();
        if rest.len() > MOST_UNWRITTEN && what["do"] == "frame" {
            return;
        }
        rest.extend(what.to_string().bytes());
        rest.push(b'\n');
        drop(rest);
        helper.send();
    }

    fn look(&self) -> glib::ControlFlow {
        self.forget_quiet(SILENT);
        self.call_out();
        let more = !self.pages.borrow().is_empty();
        self.looking.set(more);
        if more { glib::ControlFlow::Continue } else { glib::ControlFlow::Break }
    }

    fn forget_quiet(&self, since: Duration) {
        let gone = |its: &Page| its.asks.is_none() && its.heard.elapsed() >= since;
        let quiet: Vec<String> = self.pages.borrow().iter().filter(|(_, its)| gone(its)).map(|(p, _)| p.clone()).collect();
        quiet.iter().for_each(|p| self.forget(p));
    }

    /// Each page that listens is told nothing, and one that is there asks again. A
    /// page that is gone can't say so itself.
    fn call_out(&self) {
        let asks: Vec<Answer> = self.pages.borrow_mut().values_mut().filter_map(|its| its.asks.take()).collect();
        asks.into_iter().for_each(|answer| answer("[]"));
    }

    /// A tab has closed or fallen asleep: a call that was in it is over.
    pub fn tab_went(self: &Rc<Self>) {
        if self.pages.borrow().is_empty() {
            return;
        }
        self.call_out();
        glib::timeout_add_local_once(CLOSED, clone!(#[strong(rename_to = own)] self, move || own.forget_quiet(CLOSED)));
    }

    /// It went by itself: the calls are over, and their pages are told.
    fn stopped(&self, helper: &Rc<Helper>) {
        if helper.ends.get() {
            return;
        }
        self.helper.take();
        let calls: Vec<String> = self.of.borrow().keys().cloned().collect();
        for call in calls {
            self.news(json!({"pc": call, "is": "closed"}).to_string(), &call);
        }
        self.of.borrow_mut().clear();
    }

    fn stop(&self) {
        let Some(helper) = self.helper.take() else { return };
        helper.ends.set(true);
        helper.send(); // and closes its door behind the last words
        glib::timeout_add_local_once(LAST_WORDS, move || helper.process.force_exit());
    }

    #[cfg(feature = "drive")]
    pub fn helper_pid(&self) -> Option<String> {
        self.helper.borrow().as_ref()?.process.identifier().map(Into::into)
    }
}

impl Helper {
    fn send(self: &Rc<Self>) {
        let Some(pipe) = self.process.stdin_pipe() else { return };
        if self.writing.replace(true) {
            return;
        }
        let helper = self.clone();
        glib::spawn_future_local(async move {
            loop {
                let some = helper.unwritten.take();
                if some.is_empty() || !matches!(pipe.write_all_future(some, glib::Priority::DEFAULT).await, Ok((_, _, None))) {
                    break;
                }
            }
            helper.writing.set(false);
            if helper.ends.get() {
                let _ = pipe.close_future(glib::Priority::DEFAULT).await;
            }
        });
    }
}
