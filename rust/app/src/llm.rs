//! Language models people bring themselves: one on their own computer (Ollama) or a
//! service they have a key for. Nothing is sent before a question is asked, and then
//! only to the service in use. What is sent and said is worked out in seek_core::llm.
//!
//! A key is in the desktop's keyring, never in Seek's files, and goes only to the
//! address it was given for: a redirect is an error, not followed.

use gtk::{gio, glib, prelude::*};
use seek_core::llm::{self, Kind, Service, SERVICES};
use serde_json::{json, Map, Value};
use soup::prelude::*;
use std::cell::OnceCell;
use std::collections::HashMap;
use std::rc::{Rc, Weak};

use crate::app::App;
use crate::passwords::{schema, tag};
use crate::watchers::Watchers;

const WAIT_S: u32 = 300; // a model may think, or be read from the disk, before a word

/// The services someone has set up. settings["models"]: {"use": id, "services": {id:
/// {"model": name, "base": address}}}.
pub struct Models {
    app: Weak<App>,
    pub watchers: Watchers,
    /// The way out: one network session, with no cookies and nothing kept.
    web: OnceCell<soup::Session>,
    tag: String,
    schema: secret::Schema,
}

fn no_key_needed(which: &str) -> bool {
    which == "ollama" || which == "other"
}

fn trouble(e: &glib::Error, base: &str) -> String {
    let what = if e.matches(gio::IOErrorEnum::ConnectionRefused) {
        if base == SERVICES[0].base { "Ollama isn't running on this computer" } else { "Nothing answers at that address" }
    } else if e.matches(gio::IOErrorEnum::TimedOut) {
        "The service took too long to answer"
    } else {
        "Couldn't reach the service"
    };
    what.into()
}

impl Models {
    pub fn new(app: &Rc<App>) -> Rc<Self> {
        let schema = schema("io.github.seek.ModelKey", &["app", "service", "at"]);
        Rc::new(Self { app: Rc::downgrade(app), watchers: Watchers::default(), web: OnceCell::new(), tag: tag(), schema })
    }

    // -- what is set up ---------------------------------------------------------------

    fn kept(&self) -> Map<String, Value> {
        let app = self.app.upgrade();
        app.and_then(|a| a.settings.borrow().values["models"].as_object().cloned()).unwrap_or_default()
    }

    fn services(&self) -> Map<String, Value> {
        let kept = self.kept().remove("services").and_then(|s| s.as_object().cloned()).unwrap_or_default();
        kept.into_iter().filter(|(id, about)| llm::named(id).is_some() && about.is_object()).collect()
    }

    pub fn connected(&self) -> Vec<&'static Service> {
        self.services().keys().filter_map(|id| llm::named(id)).collect()
    }

    /// The one that answers, or None.
    pub fn in_use(&self) -> Option<&'static str> {
        let (all, now) = (self.connected(), self.kept());
        let now = now.get("use").and_then(Value::as_str);
        all.iter().find(|s| Some(s.id) == now).or(all.first()).map(|s| s.id)
    }

    fn about(&self, which: &str, what: &str) -> String {
        self.services().get(which).and_then(|s| s[what].as_str()).unwrap_or("").into()
    }

    pub fn base(&self, which: &str) -> String {
        llm::named(which).map(|s| s.base).filter(|b| !b.is_empty()).map_or_else(|| self.about(which, "base"), String::from)
    }

    pub fn model(&self, which: &str) -> String {
        self.about(which, "model")
    }

    fn keep(&self, using: Option<&str>, services: Map<String, Value>) {
        if let Some(app) = self.app.upgrade() {
            app.set("models", json!({"use": using, "services": services}));
        }
        self.watchers.tell("models");
    }

    pub fn choose(&self, which: &str) {
        self.keep(Some(which), self.services());
    }

    pub fn set_model(&self, which: &str, model: &str) {
        let mut all = self.services();
        if let Some(about) = all.get_mut(which) {
            about["model"] = model.into();
            self.keep(self.in_use(), all);
        }
    }

    /// Try the key, and keep it if it's good.
    pub async fn connect(&self, service: &'static Service, key: &str, base: &str) -> Result<(), String> {
        let (which, kind) = (service.id, service.kind);
        let key = llm::clean_key(key)?;
        let base = if service.base.is_empty() { llm::address(base)? } else { service.base.into() };
        if key.is_empty() && !no_key_needed(which) {
            return Err("Paste a key first".into());
        }
        if which == "openrouter" {
            self.get(kind, &base, &key, "/key").await?; // its list is for anyone: the key is tried apart
        }
        let names = llm::models(kind, &self.get(kind, &base, &key, llm::list_path(kind)).await?)?;
        if names.is_empty() {
            let ollama = "Ollama has no model yet. In a terminal: ollama pull, and a model's name";
            return Err(if which == "ollama" { ollama } else { "The service has no model for this key" }.into());
        }
        // Which one costs what is the person's to weigh: chosen for them only where
        // there is one, on this computer, or Claude's own first.
        let first = match which {
            "claude" if names.iter().any(|n| n == llm::CLAUDE_FIRST) => llm::CLAUDE_FIRST,
            _ if names.len() == 1 || which == "ollama" => &names[0],
            _ => "",
        };
        let had = self.model(which);
        let mut mine = json!({"model": if names.contains(&had) { &had } else { first }});
        if service.base.is_empty() {
            mine["base"] = json!(base);
        }
        if key.is_empty() || self.base(which) != base {
            self.clear(which).await; // the one for the address it had
        }
        if !key.is_empty() && !self.store(service, &key, &base).await {
            return Err("The keyring didn't take the key, so it wasn't kept".into());
        }
        let mut all = self.services();
        all.insert(which.into(), mine);
        self.keep(Some(which), all);
        Ok(())
    }

    /// The models a connected service has.
    pub async fn names(&self, service: &Service) -> Result<Vec<String>, String> {
        let key = self.key(service.id).await;
        llm::models(service.kind, &self.get(service.kind, &self.base(service.id), &key, llm::list_path(service.kind)).await?)
    }

    pub async fn forget(&self, which: &str) {
        self.clear(which).await;
        let (mut left, using) = (self.services(), self.in_use());
        left.shift_remove(which);
        let next = left.keys().next().cloned();
        self.keep(if using == Some(which) { next.as_deref() } else { using }, left);
    }

    // -- asking -------------------------------------------------------------------------

    fn message(&self, method: &str, address: &str, heads: Vec<(&str, String)>) -> Result<(&soup::Session, soup::Message), String> {
        let web = self.web.get_or_init(|| soup::Session::builder().timeout(WAIT_S).user_agent("Seek").build());
        let ask = soup::Message::new(method, address).map_err(|_| "That isn't an address Seek can use")?;
        ask.add_flags(soup::MessageFlags::NO_REDIRECT);
        if let Some(all) = ask.request_headers() {
            heads.iter().for_each(|(name, value)| all.append(name, value));
        }
        Ok((web, ask))
    }

    async fn get(&self, kind: Kind, base: &str, key: &str, path: &str) -> Result<String, String> {
        let (web, ask) = self.message("GET", &format!("{base}{path}"), llm::headers(kind, key))?;
        let body = web.send_and_read_future(&ask, glib::Priority::DEFAULT).await.map_err(|e| trouble(&e, base))?;
        let body = String::from_utf8_lossy(&body).into_owned();
        if ask.status_code() == 200 { Ok(body) } else { Err(llm::why(ask.status_code(), &body)) }
    }

    /// The one in use answers: more(text) as it comes, then a note or what went wrong.
    /// Dropped, it stops.
    pub async fn ask(&self, turns: Vec<(&'static str, String)>, more: impl Fn(&str)) -> Result<&'static str, String> {
        let which = self.in_use().filter(|w| !self.model(w).is_empty()).ok_or("Choose a model first")?;
        let (kind, base) = (llm::named(which).ok_or("Choose a model first")?.kind, self.base(which));
        let key = self.key(which).await;
        if key.is_empty() && !no_key_needed(which) {
            return Err("The key isn't in the keyring. Is the keyring locked?".into());
        }
        let (path, body, extra) = llm::question(kind, &self.model(which), &turns);
        let (web, ask) = self.message("POST", &format!("{base}{path}"), [llm::headers(kind, &key), extra].concat())?;
        ask.set_request_body_from_bytes(Some("application/json"), Some(&glib::Bytes::from_owned(body.to_string().into_bytes())));
        let now = glib::Priority::DEFAULT;
        let stream = web.send_future(&ask, now).await.map_err(|e| trouble(&e, &base))?;
        if ask.status_code() != 200 {
            let body = stream.read_bytes_future(1 << 16, now).await.map(|b| String::from_utf8_lossy(&b).into_owned());
            return Err(llm::why(ask.status_code(), &body.unwrap_or_default()));
        }
        let (lines, mut note) = (gio::DataInputStream::new(&stream), "");
        while let Some(line) = lines.read_line_utf8_future(now).await.map_err(|e| trouble(&e, &base))? {
            let said = llm::heard(kind, &line)?;
            if !said.note.is_empty() {
                note = said.note;
            }
            if !said.text.is_empty() {
                more(&said.text);
            }
            if said.over {
                return Ok(note);
            }
        }
        if kind == Kind::Open { Ok(note) } else { Err("The answer stopped before its end".into()) }
    }

    // -- the keyring ---------------------------------------------------------------------

    /// With the address: a key kept for one is never found for another.
    fn attributes<'a>(&'a self, which: &'a str, base: &'a str) -> HashMap<&'a str, &'a str> {
        HashMap::from([("app", self.tag.as_str()), ("service", which), ("at", base)])
    }

    async fn key(&self, which: &str) -> String {
        if which == "ollama" {
            return String::new();
        }
        let base = self.base(which);
        let found = secret::password_lookup_future(Some(&self.schema), self.attributes(which, &base)).await;
        found.ok().flatten().map(Into::into).unwrap_or_default()
    }

    async fn store(&self, service: &Service, key: &str, base: &str) -> bool {
        let (all, wallet) = (self.attributes(service.id, base), Some(secret::COLLECTION_DEFAULT.as_str()));
        secret::password_store_future(Some(&self.schema), all, wallet, &format!("Seek: key for {}", service.name), key).await.is_ok()
    }

    async fn clear(&self, which: &str) {
        let base = self.base(which);
        if which != "ollama" && !base.is_empty() {
            let _ = secret::password_clear_future(Some(&self.schema), self.attributes(which, &base)).await;
        }
    }
}
