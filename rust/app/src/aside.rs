//! The panel at the page's side: questions about the page, answered by the model
//! somebody connected (llm.rs). What was said lives as long as the panel's chat does
//! and is never written down. Laid out after 21st.dev's Chat Panel and Prompt Input
//! (chatcn), in Seek's colours.

use adw::prelude::*;
use gtk::{gdk, glib, glib::clone, pango, Align};
use seek_core::history::bare;
use seek_core::llm::{markup, page_block, page_most, PAGE_MOST, SITES};
use std::cell::{Cell, RefCell};
use std::rc::{Rc, Weak};
use webkit::prelude::WebViewExt;

use crate::engine::WORLD;
use crate::held::Held;
use crate::llm::Models;
use crate::menu::Menu;
use crate::plate;
use crate::timer::Timer;
use crate::window::Window;

const WIDTH: i32 = 340;
const SHOW_MS: u64 = 80; // an answer is drawn again this often while it comes
const QUICK: [(&str, &str); 2] =
    [("Summarise", "Summarise this page in a few short points."), ("Explain simply", "Explain what this page says in simple words.")];
const READ: &str = r##"(() => {
  const one = (what) => { const all = document.querySelectorAll(what); return all.length === 1 ? all[0].innerText : ""; };
  let text = one("#seek-reader") || one("article");
  if (text.length < 800) text = one("main, [role=main]");
  if (text.length < 800) text = document.body ? document.body.innerText : "";
  return text.replace(/[ \t]+/g, " ").replace(/\n\s*\n\s*/g, "\n\n").trim().slice(0, MOST);
})()"##;

/// The page in front, as it is sent.
#[derive(Default)]
struct Read {
    text: String,
    cut: bool,
    title: String,
    url: String,
}

pub struct Aside {
    pub root: gtk::Box,
    window: Weak<Window>,
    models: Rc<Models>,
    fresh: gtk::Button,
    talk: gtk::Box,
    scroller: gtk::ScrolledWindow,
    latest: gtk::Button,
    /// At the end: it stays there as an answer grows.
    low: Cell<bool>,
    foot: gtk::Box,
    quick: gtk::Box,
    entry: gtk::TextView,
    with_page: gtk::ToggleButton,
    pick_name: gtk::Label,
    send: gtk::Button,
    at: gtk::Label,
    /// (role, text), as the model is sent them.
    turns: RefCell<Vec<(&'static str, String)>>,
    /// The page text it has already.
    given: Held<String>,
    /// The answer that is coming, and where it goes.
    going: RefCell<Option<glib::JoinHandle<()>>>,
    answer: RefCell<String>,
    label: Held<Option<gtk::Label>>,
    draw: Timer,
}

fn words(css: &str, text: &str) -> gtk::Label {
    let l = gtk::Label::builder().label(text).xalign(0.0).wrap(true).wrap_mode(pango::WrapMode::WordChar).selectable(true);
    l.css_classes([css]).build()
}

impl Aside {
    pub fn new(w: &Rc<Window>) -> Rc<Self> {
        plate::load_css();
        let models = w.app.models();
        let panel = Rc::new_cyclic(|panel: &Weak<Self>| {
            let act = |act: fn(&Rc<Self>)| clone!(#[strong] panel, move || if let Some(p) = panel.upgrade() { act(&p) });
            Self {
                root: gtk::Box::builder().orientation(gtk::Orientation::Vertical).css_classes(["plate", "aside"]).width_request(WIDTH).hexpand(false).build(),
                window: Rc::downgrade(w),
                models: models.clone(),
                fresh: plate::door("document-new-symbolic", "Start again", act(Self::clear)),
                talk: plate::vbox("aside-talk", 12),
                scroller: gtk::ScrolledWindow::builder().hscrollbar_policy(gtk::PolicyType::Never).vexpand(true).build(),
                latest: plate::door("go-down-symbolic", "To the end", act(|p| p.to_end())),
                low: Cell::new(true),
                foot: plate::vbox("aside-foot", 8),
                quick: gtk::Box::builder().spacing(6).build(),
                entry: gtk::TextView::builder().wrap_mode(gtk::WrapMode::WordChar).accepts_tab(false).build(),
                with_page: gtk::ToggleButton::builder().active(!w.profile.get().private).valign(Align::Center).css_classes(["aside-chip"])
                    .tooltip_text("Whether the text of the page in front goes with your question").build(),
                pick_name: gtk::Label::builder().ellipsize(pango::EllipsizeMode::Middle).max_width_chars(16).build(),
                send: gtk::Button::builder().valign(Align::Center).css_classes(["aside-send"]).build(),
                at: plate::words("", "plate-detail"),
                turns: RefCell::default(),
                given: Held::default(),
                going: RefCell::default(),
                answer: RefCell::default(),
                label: Held::default(),
                draw: Timer::default(),
            }
        });
        panel.lay_out();
        models.watchers.add(clone!(#[weak] panel, #[upgrade_or] false, move |_| {
            panel.fill();
            true
        }));
        panel.fill();
        panel
    }

    fn lay_out(self: &Rc<Self>) {
        let panel = self;
        let with = |act: fn(&Rc<Window>)| clone!(#[weak] panel, move || if let Some(w) = panel.window.upgrade() { act(&w) });
        let head = gtk::Box::builder().spacing(2).css_classes(["aside-head"]).build();
        let name = plate::label("Ask", "plate-title");
        name.set_hexpand(true);
        head.append(&name);
        head.append(&self.fresh);
        head.append(&plate::door("preferences-system-symbolic", "Models", with(|w| w.open_page("models"))));
        head.append(&plate::door("window-close-symbolic", "Close (Ctrl+Shift+A)", with(|w| w.show_aside(Some(false)))));
        self.root.append(&head);

        self.scroller.set_child(Some(&self.talk));
        let over = gtk::Overlay::builder().child(&self.scroller).build();
        self.latest.add_css_class("aside-latest");
        self.latest.set_halign(Align::Center);
        self.latest.set_valign(Align::End);
        self.latest.set_visible(false);
        over.add_overlay(&self.latest);
        self.root.append(&over);
        let across = self.scroller.vadjustment();
        across.connect_value_changed(clone!(#[weak] panel, move |a| {
            panel.low.set(a.value() + a.page_size() >= a.upper() - 24.0);
            panel.latest.set_visible(!panel.low.get());
        }));
        // More of an answer: at the end it stays there, higher up it doesn't move.
        across.connect_changed(clone!(#[weak] panel, move |a| {
            if panel.low.get() {
                a.set_value(a.upper());
            }
            panel.latest.set_visible(!panel.low.get() && a.upper() > a.page_size());
        }));

        for (text, question) in QUICK {
            self.quick.append(&plate::pill(text, clone!(#[weak] panel, move || panel.ask(question, true))));
        }
        self.foot.append(&self.quick);
        self.entry.update_property(&[gtk::accessible::Property::Label("Your question")]);
        let keys = gtk::EventControllerKey::builder().propagation_phase(gtk::PropagationPhase::Capture).build();
        keys.connect_key_pressed(clone!(#[weak] panel, #[upgrade_or] glib::Propagation::Proceed, move |_, key, _, state| panel.key(key, state)));
        self.entry.add_controller(keys);
        let field = gtk::ScrolledWindow::builder().hscrollbar_policy(gtk::PolicyType::Never).propagate_natural_height(true);
        let field = field.max_content_height(160).child(&self.entry).build();
        let hint = plate::label("Ask about this page…", "aside-hint");
        hint.set_valign(Align::Start);
        hint.set_can_target(false);
        let typed = gtk::Overlay::builder().child(&field).build();
        typed.add_overlay(&hint);
        self.entry.buffer().connect_changed(clone!(#[weak] hint, move |b| hint.set_visible(b.char_count() == 0)));
        let composer = plate::vbox("aside-composer", 0);
        composer.append(&typed);

        let row = gtk::Box::builder().spacing(6).css_classes(["aside-tools"]).build();
        let chip = gtk::Box::builder().spacing(5).build();
        chip.append(&gtk::Image::from_icon_name("x-office-document-symbolic"));
        chip.append(&gtk::Label::new(Some("This page")));
        self.with_page.set_child(Some(&chip));
        row.append(&self.with_page);
        let face = gtk::Box::builder().spacing(3).build();
        face.append(&self.pick_name);
        face.append(&gtk::Image::from_icon_name("pan-down-symbolic"));
        let menu = Menu::new();
        let pick = gtk::MenuButton::builder().hexpand(true).halign(Align::End).valign(Align::Center).css_classes(["aside-pick"])
            .tooltip_text("Which model answers").child(&face).popover(&menu.popover).build();
        pick.set_create_popup_func(clone!(#[weak] panel, move |_| panel.choices(&menu)));
        row.append(&pick);
        self.send.connect_clicked(clone!(#[weak] panel, move |_| panel.sent()));
        row.append(&self.send);
        composer.append(&row);
        self.foot.append(&composer);
        self.busy(false);
        self.at.set_max_width_chars(40);
        self.foot.append(&self.at);
        self.root.append(&self.foot);
    }

    // -- what it shows ---------------------------------------------------------------

    /// Which model answers, or how to get one.
    fn fill(self: &Rc<Self>) {
        let which = self.models.in_use();
        let model = which.map(|w| self.models.model(w)).unwrap_or_default();
        let ready = !model.is_empty();
        self.pick_name.set_label(&model);
        self.foot.set_visible(ready);
        self.fresh.set_visible(ready);
        let base = which.map(|w| self.models.base(w)).unwrap_or_default();
        let at = bare(&base).split(['/', ':']).next().unwrap_or("").to_string();
        self.at.set_label(&match at.as_str() {
            _ if !ready => String::new(),
            "127.0.0.1" | "localhost" | "[" => "It stays on this computer.".into(),
            _ => format!("Your question goes to {at}, with the page's text if ticked."),
        });
        if self.turns.borrow().is_empty() && self.going.borrow().is_none() {
            self.welcome(ready);
        }
    }

    /// The models connected, and where to connect more.
    fn choices(self: &Rc<Self>, menu: &Menu) {
        menu.empty();
        let panel = self;
        for s in self.models.connected() {
            let model = self.models.model(s.id);
            if !model.is_empty() {
                menu.item(&format!("{} · {model}", s.name), "", clone!(#[weak] panel, move || panel.models.choose(s.id)));
            }
        }
        menu.line();
        menu.item("Models…", "", clone!(#[weak] panel, move || if let Some(w) = panel.window.upgrade() { w.open_page("models") }));
    }

    fn welcome(self: &Rc<Self>, ready: bool) {
        plate::empty(&self.talk);
        let (panel, which) = (self, self.models.in_use().and_then(seek_core::llm::named).map(|s| s.name));
        let say = |text: &str| self.talk.append(&plate::words(text, "plate-detail"));
        if ready {
            say("Ask about the page you're on, or anything else.");
        } else {
            self.talk.append(&plate::label(if which.is_some() { "Choose a model" } else { "Connect a model" }, "plate-title"));
            match which {
                Some(name) => say(&format!("{name} is connected. Choose which of its models answers.")),
                None => say("One on your own computer with Ollama, or a service you have a key for. Nothing is sent until you ask."),
            }
            let open = plate::main_pill("Open Models", clone!(#[weak] panel, move || if let Some(w) = panel.window.upgrade() { w.open_page("models") }));
            open.set_halign(Align::Start);
            self.talk.append(&open);
        }
        let or = plate::label("Or use a subscription", "plate-group");
        or.set_margin_top(10);
        self.talk.append(&or);
        say("ChatGPT Plus, Claude Pro and the like work on their own site only. Seek opens it beside your page, signed in as you.");
        let sites = gtk::FlowBox::builder().selection_mode(gtk::SelectionMode::None).column_spacing(6).row_spacing(6).max_children_per_line(3).build();
        for (name, url) in SITES {
            sites.append(&plate::pill(name, clone!(#[weak] panel, move || panel.open_site(url))));
        }
        self.talk.append(&sites);
        let copy = plate::pill("Copy This Page's Text", clone!(#[weak] panel, move || panel.copy_page()));
        copy.set_halign(Align::Start);
        self.talk.append(&copy);
    }

    fn open_site(&self, url: &str) {
        let Some(w) = self.window.upgrade() else { return };
        match w.active() {
            Some(tab) => w.open_beside(url, &tab),
            None => drop(w.open_tab(url, true)),
        }
        w.show_aside(Some(false));
    }

    fn copy_page(self: &Rc<Self>) {
        let panel = self.clone();
        glib::spawn_future_local(async move {
            let text = panel.read(PAGE_MOST).await.text;
            if !text.is_empty() {
                panel.root.clipboard().set_text(&text);
            }
            if let Some(w) = panel.window.upgrade() {
                w.toast(if text.is_empty() { "There is no page to copy" } else { "Page text copied" });
            }
        });
    }

    fn to_end(&self) {
        let across = self.scroller.vadjustment();
        across.set_value(across.upper());
    }

    fn clear(self: &Rc<Self>) {
        self.stop();
        self.turns.take();
        self.given.take();
        self.fill();
        self.entry.grab_focus();
    }

    pub fn focus(&self) {
        if self.foot.is_visible() {
            self.entry.grab_focus();
        }
    }

    // -- asking ------------------------------------------------------------------------

    fn key(self: &Rc<Self>, key: gdk::Key, state: gdk::ModifierType) -> glib::Propagation {
        match key {
            gdk::Key::Escape => {
                if let Some(w) = self.window.upgrade() {
                    w.show_aside(Some(false));
                }
            }
            gdk::Key::Return | gdk::Key::KP_Enter if !state.contains(gdk::ModifierType::SHIFT_MASK) => {
                if self.going.borrow().is_none() {
                    self.sent();
                }
            }
            _ => return glib::Propagation::Proceed,
        }
        glib::Propagation::Stop
    }

    /// The round button: ask, or stop the answer that is coming.
    fn sent(self: &Rc<Self>) {
        if self.going.borrow().is_some() {
            return self.stop();
        }
        let b = self.entry.buffer();
        let text = b.text(&b.start_iter(), &b.end_iter(), false).trim().to_string();
        if !text.is_empty() {
            b.set_text("");
            self.ask(&text, self.with_page.is_active());
        }
    }

    async fn read(&self, most: usize) -> Read {
        let tab = self.window.upgrade().and_then(|w| w.page_tab());
        let Some((tab, view)) = tab.and_then(|t| t.view().map(|v| (t, v))) else { return Read::default() };
        let url = tab.url.get();
        if !["http://", "https://", "file://"].iter().any(|s| url.starts_with(s)) {
            return Read::default();
        }
        // Now: another tab may be in front by the time its text is here.
        let (title, url) = (tab.title.get().to_string(), bare(&url).to_string());
        let script = READ.replace("MOST", &(2 * most + 2).to_string());
        let said = view.evaluate_javascript_future(&script, Some(WORLD), None).await;
        let text = said.ok().filter(|v| v.is_string()).map(|v| v.to_str().to_string()).unwrap_or_default();
        let cut = text.chars().count() > most;
        Read { text: if cut { text.chars().take(most).collect() } else { text }, cut, title, url }
    }

    fn ask(self: &Rc<Self>, question: &str, page: bool) {
        if self.going.borrow().is_some() {
            return;
        }
        if self.turns.borrow().is_empty() {
            plate::empty(&self.talk);
        }
        let asked = words("aside-asked", question);
        asked.set_halign(Align::End);
        asked.set_margin_start(40);
        let about = plate::label("", "plate-detail");
        about.set_visible(false);
        about.set_halign(Align::End);
        let label = words("aside-answer", "…");
        self.talk.append(&asked);
        self.talk.append(&about);
        self.talk.append(&label);
        self.label.set(Some(label));
        self.answer.take();
        self.low.set(true);
        self.busy(true);
        let (panel, question) = (Rc::downgrade(self), question.to_string());
        let going = glib::spawn_future_local(async move {
            let Some(panel) = panel.upgrade() else { return };
            let read = if page { panel.read(page_most(panel.models.in_use().unwrap_or(""))).await } else { Read::default() };
            let mut sent = question.clone();
            if !read.text.is_empty() {
                let name = if read.title.is_empty() { &read.url } else { &read.title };
                about.set_label(&format!("{name}{}", if read.cut { " · only its first part, it is long" } else { "" }));
                about.set_visible(true);
                if read.text != panel.given.get() {
                    // Where it is, without what follows a ?: that can be a way in.
                    let at = read.url.split(['?', '#']).next().unwrap_or("");
                    let text = format!("{}{}", read.text, if read.cut { "\n\n[The page goes on.]" } else { "" });
                    sent = page_block(&read.title, at, &text) + &question;
                    panel.given.set(read.text);
                }
            } else if page {
                about.set_label("There was no page text to send");
                about.set_visible(true);
            }
            panel.turns.borrow_mut().push(("user", sent));
            let turns = panel.turns.borrow().clone();
            let said = panel.models.ask(turns, |text| panel.more(text)).await;
            panel.going.take();
            panel.over(said.map(String::from), &question);
        });
        self.going.replace(Some(going));
    }

    fn busy(&self, on: bool) {
        self.send.set_icon_name(if on { "media-playback-stop-symbolic" } else { "go-up-symbolic" });
        self.send.set_tooltip_text(Some(if on { "Stop" } else { "Ask (Enter)" }));
        self.quick.set_sensitive(!on);
    }

    fn more(self: &Rc<Self>, text: &str) {
        self.answer.borrow_mut().push_str(text);
        if !self.draw.is_running() {
            let panel = self;
            self.draw.start(SHOW_MS, clone!(#[weak] panel, move || panel.show()));
        }
    }

    fn show(&self) {
        let text = markup(self.answer.borrow().trim());
        if let Some(label) = self.label.get() {
            label.set_markup(if text.is_empty() { "…" } else { &text });
        }
    }

    /// The answer is there, or as much of it as there will be. `what`: a note, or what
    /// went wrong.
    fn over(&self, what: Result<String, String>, question: &str) {
        self.draw.stop();
        self.busy(false);
        let (trouble, mut what) = (what.is_err(), what.unwrap_or_else(|e| e));
        if !self.answer.borrow().trim().is_empty() {
            self.show();
            self.turns.borrow_mut().push(("assistant", self.answer.take()));
        } else {
            if let Some(label) = self.label.take() {
                label.set_visible(false);
            }
            if what.is_empty() {
                what = "No answer came".into();
            }
            let unanswered = {
                let mut turns = self.turns.borrow_mut();
                turns.last().is_some_and(|t| t.0 == "user").then(|| turns.pop()).flatten()
            };
            if let Some((_, sent)) = unanswered {
                if sent != question {
                    self.given.take(); // the page went with it
                }
                let b = self.entry.buffer();
                if b.char_count() == 0 && trouble {
                    b.set_text(question); // to be asked again
                }
            }
        }
        if !what.is_empty() {
            self.talk.append(&words("aside-note", &what));
        }
    }

    fn stop(&self) {
        if let Some(going) = self.going.take() {
            going.abort();
            self.over(Ok("Stopped".into()), "");
        }
    }

    /// The window is closing.
    pub fn gone(&self) {
        if let Some(going) = self.going.take() {
            going.abort();
        }
        self.draw.stop();
    }
}
