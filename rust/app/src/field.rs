//! The field: one place to type an address, a search, or an open tab's name.
//! Nothing typed here goes anywhere until Return: completions come only from
//! your own history and open tabs.

use adw::prelude::*;
use gtk::{gdk, glib, glib::clone, pango, Align, Orientation};
use seek_core::{address, history::bare};
use std::cell::{Cell, RefCell};
use std::rc::{Rc, Weak};

use crate::engine::address_for;
use crate::tab::Tab;
use crate::window::Window;

const WIDTH: i32 = 560;
const INSET: i32 = 7; // from the box's edge to its text, when it lies over the bar
const PLACES: usize = 5;

#[derive(Clone, Copy, PartialEq)]
pub enum Mode {
    Here,
    New,
    Tabs,
}

enum Target {
    Url(String),
    Tab(Rc<Tab>),
}

struct Row {
    icon: &'static str,
    title: String,
    note: String,
    target: Target,
}

pub struct Field {
    pub root: gtk::Box,
    pub entry: gtk::Entry,
    list: gtk::ListBox,
    hint: gtk::Label,
    chip: gtk::Label,
    mode: Cell<Mode>,
    site: Cell<Option<&'static address::Site>>, // searched instead of the web
    rows: RefCell<Vec<Row>>,
    typed: RefCell<String>,
    completing: Cell<bool>,
    erasing: Cell<bool>,
    window: RefCell<Weak<Window>>,
}

impl Field {
    pub fn new() -> Rc<Self> {
        let root = gtk::Box::builder().orientation(Orientation::Vertical).css_classes(["field"]).valign(Align::Start).visible(false).build();
        let entry = gtk::Entry::builder().hexpand(true).css_classes(["field-entry"]).build();
        let label = |class: &str| gtk::Label::builder().valign(Align::Center).visible(false).css_classes([class]).build();
        let (chip, hint) = (label("field-chip"), label("field-hint"));
        let line = gtk::Box::default();
        line.append(&chip);
        line.append(&entry);
        line.append(&hint);
        root.append(&line);
        let list = gtk::ListBox::builder().selection_mode(gtk::SelectionMode::Browse).css_classes(["field-list"]).build();
        root.append(&list);
        let field = Rc::new(Self {
            root,
            entry,
            list,
            hint,
            chip,
            mode: Cell::new(Mode::Here),
            site: Cell::new(None),
            rows: RefCell::default(),
            typed: RefCell::default(),
            completing: Cell::new(false),
            erasing: Cell::new(false),
            window: RefCell::default(),
        });
        field.entry.connect_changed(clone!(#[weak] field, move |_| field.changed()));
        field.entry.connect_activate(clone!(#[weak] field, move |_| field.go(false)));
        field.list.connect_row_activated(clone!(#[weak] field, move |list, row| {
            list.select_row(Some(row));
            field.go(false);
        }));
        let keys = gtk::EventControllerKey::builder().propagation_phase(gtk::PropagationPhase::Capture).build();
        keys.connect_key_pressed(clone!(#[weak] field, #[upgrade_or] glib::Propagation::Proceed, move |_, key, _, held| field.key(key, held)));
        field.entry.add_controller(keys);
        let focus = gtk::EventControllerFocus::new();
        // Clicking elsewhere puts it away; going to another app leaves it.
        focus.connect_leave(clone!(#[weak] field, move |_| {
            glib::timeout_add_local_once(std::time::Duration::from_millis(120), move || {
                let Some(w) = field.window() else { return };
                let inside = gtk::prelude::GtkWindowExt::focus(&w.win).is_some_and(|f| f.is_ancestor(&field.root));
                if w.win.is_active() && !inside {
                    field.close();
                }
            });
        }));
        field.entry.add_controller(focus);
        field
    }

    pub fn belongs_to(&self, window: &Rc<Window>) {
        self.window.replace(Rc::downgrade(window));
    }

    fn window(&self) -> Option<Rc<Window>> {
        self.window.borrow().upgrade()
    }

    pub fn open(&self, mode: Mode) {
        let Some(w) = self.window() else { return };
        if mode == Mode::Tabs && self.root.is_visible() && self.mode.get() == Mode::Tabs {
            return self.step(1); // Ctrl+K again: the next one down
        }
        self.mode.set(mode);
        let text = w.active().filter(|_| mode == Mode::Here).map(|t| t.url.get()).unwrap_or_default();
        self.set_site(None);
        self.set_text(&text);
        self.place(&w);
        // Kept to the bar while a new window settles: it has no size yet.
        let until = std::time::Instant::now() + std::time::Duration::from_secs(1);
        self.root.add_tick_callback(move |root, _| {
            w.field.place(&w);
            if root.is_visible() && std::time::Instant::now() < until { glib::ControlFlow::Continue } else { glib::ControlFlow::Break }
        });
        self.root.set_visible(true);
        self.entry.grab_focus();
        self.entry.select_region(0, -1);
        self.fill("", false);
    }

    /// In the middle, near the top; or over the bar's own address, when that is
    /// what is being edited.
    pub fn place(&self, w: &Window) {
        let over = self.mode.get() == Mode::Here || self.mode.get() == Mode::New && w.active().is_none();
        match w.bar.spot(&w.card).filter(|_| over) {
            Some((x, y, width)) => {
                self.root.add_css_class("in-bar");
                self.root.set_halign(Align::Start);
                self.root.set_margin_start((x - INSET).max(0));
                self.root.set_margin_top((y - INSET).max(0));
                self.root.set_width_request(width + 2 * INSET);
            }
            None => {
                self.root.remove_css_class("in-bar");
                self.root.set_halign(Align::Center);
                self.root.set_margin_start(0);
                self.root.set_margin_top(48);
                self.root.set_width_request(WIDTH);
            }
        }
    }

    pub fn close(&self) {
        if !self.root.is_visible() {
            return;
        }
        self.root.set_visible(false);
        if let Some(view) = self.window().and_then(|w| w.active()).and_then(|t| t.view()) {
            view.grab_focus();
        }
    }

    fn set_text(&self, text: &str) {
        self.completing.set(true);
        self.entry.set_text(text);
        self.completing.set(false);
        self.typed.replace(String::new());
    }

    fn set_site(&self, site: Option<&'static address::Site>) {
        self.site.set(site);
        self.chip.set_visible(site.is_some());
        self.chip.set_label(site.map_or("", |s| s.name));
        let asks = match (site, self.mode.get()) {
            (Some(s), _) => format!("Search {}", s.name),
            (_, Mode::Tabs) => "Find an open tab".into(),
            _ => "Search or enter address".into(),
        };
        self.entry.set_placeholder_text(Some(&asks));
    }

    /// What was typed, without the ending filled in after it.
    fn own(&self) -> String {
        let text = self.entry.text();
        match self.entry.selection_bounds() {
            Some((from, to)) if from > 0 && to as usize == text.chars().count() => text.chars().take(from as usize).collect(),
            _ => text.into(),
        }
    }

    fn offered(&self) -> Option<&'static address::Site> {
        if self.mode.get() == Mode::Tabs || self.site.get().is_some() {
            return None;
        }
        let w = self.window()?;
        address::site_for(&self.own(), |h| w.profile.get().history().borrow_mut().visits(h))
    }

    fn step(&self, by: i32) {
        let n = self.rows.borrow().len() as i32;
        if n > 0 {
            let at = self.list.selected_row().map_or(-1, |r| r.index());
            self.list.select_row(self.list.row_at_index((at + by).rem_euclid(n)).as_ref());
        }
    }

    fn key(&self, key: gdk::Key, held: gdk::ModifierType) -> glib::Propagation {
        use gdk::ModifierType as M;
        self.erasing.set(matches!(key, gdk::Key::BackSpace | gdk::Key::Delete)); // what was just removed isn't completed back
        match key {
            gdk::Key::Escape => {
                if self.site.get().is_some() {
                    self.set_site(None);
                    self.fill(&self.entry.text(), false);
                } else {
                    self.close();
                }
            }
            gdk::Key::BackSpace if self.site.get().is_some() && self.entry.text().is_empty() => {
                self.set_site(None);
                self.fill("", false);
            }
            gdk::Key::Down => self.step(1),
            gdk::Key::Up => self.step(-1),
            gdk::Key::Tab if !held.contains(M::CONTROL_MASK) => match self.offered() {
                Some(site) => {
                    self.set_site(Some(site));
                    self.set_text("");
                    self.fill("", false);
                }
                None => self.step(1),
            },
            // Alt: in a new tab; Ctrl: in one behind this.
            gdk::Key::Return | gdk::Key::KP_Enter if held.intersects(M::ALT_MASK | M::CONTROL_MASK) => {
                self.mode.set(Mode::New);
                self.go(held.contains(M::CONTROL_MASK));
            }
            _ => return glib::Propagation::Proceed,
        }
        glib::Propagation::Stop
    }

    fn changed(&self) {
        if self.completing.get() {
            return;
        }
        let text = self.entry.text().to_string();
        let last = self.typed.replace(text.clone());
        self.fill(&text, !self.erasing.get() && text.len() > last.len() && text.starts_with(&last));
    }

    fn fill(&self, text: &str, complete: bool) {
        let Some(w) = self.window() else { return };
        let typed = text.trim();
        let row = |icon, title: String, note: &str, target| Row { icon, title, note: note.into(), target };
        let search = || w.app.settings.borrow().search_url(typed);
        let engine = w.app.search_name();
        let mut rows = vec![];
        if self.mode.get() == Mode::Tabs {
            let most = if typed.is_empty() { 6 } else { 12 };
            rows.extend(tabs(&w, typed).take(most));
            if !typed.is_empty() {
                rows.push(row("system-search-symbolic", format!("Search for “{typed}”"), &engine, Target::Url(search())));
            }
        } else if let Some(site) = self.site.get() {
            if !typed.is_empty() {
                rows.push(row("system-search-symbolic", format!("Search {} for “{typed}”", site.name), "", Target::Url(site.url(typed))));
            }
            let past = w.profile.get().history().borrow().searches(site, typed, if typed.is_empty() { 5 } else { 3 });
            let past = past.into_iter().filter(|p| p != typed);
            rows.extend(past.map(|p| row("document-open-recent-symbolic", p.clone(), site.name, Target::Url(site.url(&p)))));
        } else if !typed.is_empty() {
            let (mut url, mut is_search) = address_for(text, &w.app.settings.borrow());
            let past = w.profile.get().history().borrow_mut().search(text, 8);
            if let Some((first, _)) = past.first().filter(|_| complete && !text.contains(' ') && !text.contains("://")) {
                // Finish the address from history, as it is typed.
                let (whole, low) = (bare(first).trim_end_matches('/'), typed.to_lowercase());
                if whole.to_lowercase().starts_with(&low) {
                    let cut = if low.contains('/') { whole } else { whole.split('/').next().unwrap_or(whole) };
                    let found = if cut == whole { first.clone() } else { address_for(cut, &w.app.settings.borrow()).0 };
                    let (long, short) = (cut.chars().count(), text.chars().count());
                    if long > short && address::parse(cut).is_some() {
                        let mut at = short as i32;
                        let rest: String = cut.chars().skip(short).collect();
                        self.completing.set(true);
                        self.entry.insert_text(&rest, &mut at);
                        self.entry.select_region(short as i32, -1);
                        self.completing.set(false);
                        (url, is_search) = (found, false);
                    } else if cut.eq_ignore_ascii_case(&low) && !is_search {
                        url = found;
                    }
                }
            }
            let mut seen = vec![bare(&url).trim_end_matches('/').to_string()];
            rows.push(match address::keyword(typed).filter(|_| is_search) {
                Some((site, words)) => row("system-search-symbolic", format!("Search {} for “{words}”", site.name), "", Target::Url(url)),
                None if is_search => row("system-search-symbolic", format!("Search for “{typed}”"), &engine, Target::Url(url)),
                None => row("go-next-symbolic", bare(&url).into(), "", Target::Url(url)),
            });
            rows.extend(tabs(&w, typed).take(3));
            for (u, t) in past {
                let short = bare(&u).trim_end_matches('/').to_string();
                if seen.len() <= PLACES && !seen.contains(&short) {
                    let title = if t.is_empty() { bare(&u).into() } else { t };
                    rows.push(row("document-open-recent-symbolic", title, bare(&u), Target::Url(u.clone())));
                    seen.push(short);
                }
            }
            if !is_search {
                rows.push(row("system-search-symbolic", format!("Search for “{typed}”"), "", Target::Url(search())));
            }
        }
        self.list.remove_all();
        for r in &rows {
            self.list.append(&line(r));
        }
        self.list.set_visible(!rows.is_empty());
        self.rows.replace(rows);
        self.list.select_row(self.list.row_at_index(0).as_ref());
        let site = self.offered();
        self.hint.set_visible(site.is_some());
        self.hint.set_label(&site.map(|s| format!("Tab to search {}", s.name)).unwrap_or_default());
    }

    fn go(&self, behind: bool) {
        let Some(w) = self.window() else { return };
        let at = self.list.selected_row().map(|r| r.index() as usize);
        let target = match at.and_then(|i| self.rows.borrow().get(i).map(|r| match &r.target {
            Target::Url(u) => Target::Url(u.clone()),
            Target::Tab(t) => Target::Tab(t.clone()),
        })) {
            Some(target) => target,
            None if self.entry.text().trim().is_empty() => return self.close(),
            None => Target::Url(address_for(&self.entry.text(), &w.app.settings.borrow()).0),
        };
        self.close();
        match target {
            Target::Tab(tab) => w.select(&tab),
            Target::Url(url) => match w.active().filter(|t| self.mode.get() == Mode::Here && !t.pinned.get()) {
                Some(tab) => w.load(&tab, &url),
                None => drop(w.open_tab(&url, !behind)),
            },
        }
    }
}

/// Open tabs that have every word, but the one in front.
fn tabs(w: &Rc<Window>, typed: &str) -> impl Iterator<Item = Row> {
    let (typed, active) = (typed.to_lowercase(), w.active());
    let found = |t: &Rc<Tab>| {
        let all = format!("{} {}", t.title.get(), t.url.get()).to_lowercase();
        !active.as_ref().is_some_and(|a| Rc::ptr_eq(a, t)) && typed.split_whitespace().all(|x| all.contains(x))
    };
    let found: Vec<_> = w.tabs.get().iter().filter(|t| found(t)).cloned().collect();
    found.into_iter().map(|t| Row { icon: "view-paged-symbolic", title: t.shown_title(), note: "Switch to tab".into(), target: Target::Tab(t) })
}

fn line(row: &Row) -> gtk::ListBoxRow {
    let all = gtk::Box::builder().spacing(10).css_classes(["field-row"]).build();
    all.append(&gtk::Image::from_icon_name(row.icon));
    all.append(&gtk::Label::builder().label(&row.title).xalign(0.0).hexpand(true).ellipsize(pango::EllipsizeMode::End).build());
    if !row.note.is_empty() {
        let note = gtk::Label::builder().label(&row.note).xalign(1.0).max_width_chars(36).css_classes(["dim"]);
        all.append(&note.ellipsize(pango::EllipsizeMode::Middle).build());
    }
    gtk::ListBoxRow::builder().child(&all).build()
}
