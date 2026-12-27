//! seek://models: which language models are connected, and which one answers.

use adw::prelude::*;
use gtk::{glib, glib::clone, Align};
use seek_core::history::bare;
use seek_core::llm::{Service, SERVICES, SITES};
use std::cell::{Cell, RefCell};
use std::collections::HashMap;
use std::rc::{Rc, Weak};

use crate::actions::later;
use crate::held::Held;
use crate::llm::Models;
use crate::pages::{Here, Page};
use crate::plate::{self, Line};

struct List {
    here: Here,
    models: Rc<Models>,
    body: gtk::Box,
    /// The models of each service, asked for once a page.
    names: RefCell<HashMap<&'static str, Vec<String>>>,
    /// The service whose key is being asked for.
    adding: Cell<Option<&'static Service>>,
    said: Held<String>,
    busy: Cell<bool>,
    key: Held<Option<gtk::PasswordEntry>>,
    at: Held<Option<gtk::Entry>>,
}

pub fn make(here: Here) -> Page {
    let body = plate::vbox("plate-column", 18);
    let scroller = plate::column(&body, 640);
    let page = Rc::new(List {
        here: here.clone(),
        models: here.app().expect("a page is in a window").models(),
        body,
        names: RefCell::default(),
        adding: Cell::new(None),
        said: Held::default(),
        busy: Cell::new(false),
        key: Held::default(),
        at: Held::default(),
    });
    scroller.connect_map(clone!(#[weak] page, move |_| page.fill()));
    page.models.watchers.add(clone!(#[weak] page, #[upgrade_or] false, move |_| {
        page.soon();
        true
    }));
    Page::plain(&here, page, &scroller)
}

impl List {
    /// Once the press is over: its button goes with what is here now.
    fn soon(self: &Rc<Self>) {
        let page = self;
        later(clone!(#[weak] page, move || if page.body.is_mapped() { page.fill() }));
    }

    fn act(self: &Rc<Self>, act: impl Fn(&Rc<Self>) + 'static) -> impl Fn() + 'static {
        let page = Rc::downgrade(self);
        move || if let Some(page) = Weak::upgrade(&page) { act(&page) }
    }

    fn open(self: &Rc<Self>, url: &'static str) -> impl Fn() + 'static {
        self.act(move |p| p.here.with(|w, tab| drop(w.open_after(url, Some(tab), true))))
    }

    fn fill(self: &Rc<Self>) {
        plate::empty(&self.body);
        let head = gtk::Box::builder().spacing(8).build();
        let name = plate::label("Models", "plate-heading");
        name.set_hexpand(true);
        head.append(&name);
        head.append(&plate::pill("Ask About a Page", self.act(|p| p.here.with(|w, _| w.show_aside(Some(true))))));
        self.body.append(&head);
        let say = |text: &str| self.body.append(&plate::words(text, "plate-detail"));
        say("Connect a language model of your own, then choose Ask About This Page in a page's ⋮ menu (Ctrl+Shift+A). Nothing is sent until \
             you ask. Then your question and the page's text go to the model in use, and nowhere else.");
        let on = self.models.connected();
        self.card("Connected", on.iter().map(|s| self.connected(s, on.len())).collect());
        if let Some(s) = self.adding.get() {
            self.card(&format!("Connect {}", s.name), self.form(s));
        }
        let said = self.said.get();
        if !said.is_empty() {
            say(&said);
        }
        let adding = self.adding.get().map(|s| s.id);
        let free = SERVICES.iter().filter(|s| Some(s.id) != adding && !on.iter().any(|o| o.id == s.id));
        self.card("Connect", free.map(|s| self.offer(s)).collect());
        let sites = SITES.iter().map(|(name, url)| Line::new(name, bare(url)).end(&plate::pill("Open", self.open(url))).row);
        self.card("Use a subscription", sites.collect());
        say("ChatGPT Plus, Claude Pro and other subscriptions work on the service's own site only, and not through a key. Seek can open the \
             site beside the page you're reading.");
    }

    fn card(&self, name: &str, rows: Vec<gtk::Box>) {
        if !rows.is_empty() {
            self.body.append(&plate::label(name, "plate-group"));
            let card = plate::vbox("plate-card", 0);
            rows.iter().for_each(|r| card.append(r));
            self.body.append(&card);
        }
    }

    // -- connected ----------------------------------------------------------------------

    fn connected(self: &Rc<Self>, s: &'static Service, several: usize) -> gtk::Box {
        let (m, now) = (&self.models, self.models.model(s.id));
        let known = self.names.borrow().get(s.id).cloned();
        if known.is_none() {
            self.list(s);
        }
        let mut options = known.unwrap_or_default();
        if now.is_empty() || !options.contains(&now) {
            options.insert(0, now.clone());
        }
        let words: Vec<&str> = options.iter().map(|n| if n.is_empty() { "Choose a model" } else { n }).collect();
        let at = options.iter().position(|n| *n == now).unwrap_or(0);
        let chosen = options.clone();
        let pick = plate::dropdown(&words, at, clone!(#[weak] m, move |i| if let Some(n) = chosen.get(i).filter(|n| !n.is_empty()) { m.set_model(s.id, n) }));
        pick.set_expression(Some(gtk::PropertyExpression::new(gtk::StringObject::static_type(), None::<gtk::Expression>, "string")));
        pick.set_enable_search(options.len() > 12);
        pick.set_search_match_mode(gtk::StringFilterMatchMode::Substring);
        pick.set_size_request(210, -1);
        let used = gtk::CheckButton::builder().active(m.in_use() == Some(s.id)).valign(Align::Center).tooltip_text("This one answers").build();
        used.update_property(&[gtk::accessible::Property::Label(&format!("{} answers", s.name))]);
        used.connect_toggled(clone!(#[weak] m, move |b| if b.is_active() || m.in_use() == Some(s.id) { m.choose(s.id) }));
        used.set_visible(several > 1);
        let base = m.base(s.id);
        let detail = if s.id == "ollama" { "On this computer" } else { bare(&base).split('/').next().unwrap_or("") };
        let forget = plate::door("user-trash-symbolic", "Disconnect, and forget the key", self.act(move |p| p.forget(s)));
        Line::new(s.name, detail).start(&used).end(&pick).end(&forget).row
    }

    fn list(self: &Rc<Self>, s: &'static Service) {
        self.names.borrow_mut().insert(s.id, vec![]); // asked
        let (page, models) = (Rc::downgrade(self), self.models.clone());
        glib::spawn_future_local(async move {
            let names = models.names(s).await;
            let Some(page) = page.upgrade().filter(|p| p.models.connected().iter().any(|c| c.id == s.id)) else { return };
            match names {
                Ok(names) => drop(page.names.borrow_mut().insert(s.id, names)),
                Err(e) => page.said.set(format!("{}: {e}", s.name)),
            }
            page.soon();
        });
    }

    fn forget(&self, s: &'static Service) {
        self.names.borrow_mut().remove(s.id);
        self.said.take();
        let models = self.models.clone();
        glib::spawn_future_local(async move { models.forget(s.id).await });
    }

    // -- connecting ------------------------------------------------------------------------

    fn offer(self: &Rc<Self>, s: &'static Service) -> gtk::Box {
        let detail = match s.id {
            "ollama" => "Free and private: the model runs on this computer",
            "other" => "Any address that speaks OpenAI's language: LM Studio, llama.cpp, vLLM and others",
            _ => "With a key from your account. The service charges for what you use",
        };
        Line::new(s.name, detail).end(&plate::pill("Connect", self.act(move |p| p.add(s)))).row
    }

    fn add(self: &Rc<Self>, s: &'static Service) {
        self.close_form();
        if s.id == "ollama" {
            self.adding.set(None);
            return self.connect(s, String::new(), String::new());
        }
        self.adding.set(Some(s));
        self.soon();
        later(self.act(|p| {
            if let Some(at) = p.at.get() {
                at.grab_focus();
            } else if let Some(key) = p.key.get() {
                key.grab_focus();
            }
        }));
    }

    fn form(self: &Rc<Self>, s: &'static Service) -> Vec<gtk::Box> {
        let mut rows = vec![];
        // What was typed stays when it wasn't taken.
        let typed = self.key.take().map(|k| k.text()).unwrap_or_default();
        let key = gtk::PasswordEntry::builder().show_peek_icon(true).width_chars(30).valign(Align::Center).text(typed).build();
        let join = self.act(|p| p.join());
        key.connect_activate(move |_| join());
        let at = self.at.take().map(|a| a.text()).unwrap_or_default();
        if s.id == "other" {
            let at = gtk::Entry::builder().placeholder_text("http://localhost:1234/v1").width_chars(30).valign(Align::Center).text(at).build();
            rows.push(Line::new("Its address", "Up to /v1").end(&at).row);
            self.at.set(Some(at));
        }
        rows.push(Line::new("Key", if s.id == "other" { "Only if it asks for one" } else { "Kept in this computer's keyring" }).end(&key).row);
        self.key.set(Some(key));
        let mut ends = Line::new("", "");
        if !s.keys.is_empty() {
            ends = ends.end(&plate::pill("Get a Key", self.open(s.keys)));
        }
        let cancel = plate::pill("Cancel", self.act(|p| {
            p.close_form();
            p.soon();
        }));
        rows.push(ends.end(&cancel).end(&plate::main_pill("Connect", self.act(|p| p.join()))).row);
        rows
    }

    fn close_form(&self) {
        self.adding.set(None);
        self.said.take();
        self.key.take();
        self.at.take();
    }

    fn join(self: &Rc<Self>) {
        if let Some(s) = self.adding.get().filter(|_| !self.busy.get()) {
            let text = |e: Option<gtk::Editable>| e.map(|e| e.text().to_string()).unwrap_or_default();
            self.connect(s, text(self.key.get().map(|k| k.upcast())), text(self.at.get().map(|a| a.upcast())));
        }
    }

    fn connect(self: &Rc<Self>, s: &'static Service, key: String, at: String) {
        self.busy.set(true);
        let (page, models) = (Rc::downgrade(self), self.models.clone());
        glib::spawn_future_local(async move {
            let done = models.connect(s, &key, &at).await;
            let Some(page) = page.upgrade() else { return };
            page.busy.set(false);
            match done {
                Ok(()) => {
                    page.close_form();
                    page.names.borrow_mut().remove(s.id);
                }
                Err(e) => {
                    page.here.with(|w, _| w.toast(&e));
                    page.said.set(if e.contains("Ollama isn't running") { e + ". It is free, from ollama.com" } else { e });
                }
            }
            page.soon();
        });
    }
}
