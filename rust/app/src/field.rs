//! The field: one place to type an address, a search, or an open tab's name.
//! Nothing typed here goes anywhere until Return: completions come only from
//! your own history and open tabs.

use adw::prelude::*;
use gtk::{gdk, glib, glib::clone, pango, Align, Orientation};
use seek_core::{address, history::bare};
use std::cell::{Cell, RefCell};
use std::rc::{Rc, Weak};

use crate::engine::{address_for, host_of, letter};
use crate::motion::ScaleBin;
use crate::pages;
use crate::settings_page;
use crate::tab::Tab;
use crate::window::Window;

const WIDTH: i32 = 560;
const READY: std::time::Duration = std::time::Duration::from_millis(60); // after the first key is drawn
const INSET: i32 = 7; // from the box's edge to its text, when it lies over the bar
const PLACES: usize = 5; // bookmarks and history rows, at most
const COMMANDS: usize = 4; // rows of Seek's own, at the end
const HISTORY: &str = "document-open-recent-symbolic";

#[derive(Clone, Copy, PartialEq)]
pub enum Mode {
    Here,
    New,
    /// A page beside this one.
    Beside,
    Tabs,
}

#[derive(Clone)]
enum Target {
    /// The address that was typed.
    Typed(String),
    Url(String),
    Tab(Rc<Tab>),
    /// Something of Seek's own.
    Act(Rc<dyn Fn(&Rc<Window>)>),
}

struct Row {
    icon: &'static str,
    title: String,
    note: String,
    target: Target,
}

pub struct Field {
    pub root: gtk::Box,
    bin: ScaleBin,
    /// The bookmarks folder named Home, as tiles, under an empty field.
    home: gtk::Grid,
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
        let all = gtk::Box::builder().orientation(Orientation::Vertical).css_classes(["field"]).build();
        let root = gtk::Box::builder().orientation(Orientation::Vertical).valign(Align::Start).visible(false).build();
        let bin = ScaleBin::new(&all);
        bin.set_hexpand(true);
        root.append(&bin);
        let entry = gtk::Entry::builder().hexpand(true).css_classes(["field-entry"]).build();
        let label = |class: &str| gtk::Label::builder().valign(Align::Center).visible(false).css_classes([class]).build();
        let (chip, hint) = (label("field-chip"), label("field-hint"));
        let line = gtk::Box::default();
        line.append(&chip);
        line.append(&entry);
        line.append(&hint);
        all.append(&line);
        let list = gtk::ListBox::builder().selection_mode(gtk::SelectionMode::Browse).css_classes(["field-list"]).build();
        all.append(&list);
        let home = gtk::Grid::builder().column_homogeneous(true).column_spacing(8).row_spacing(8).visible(false).css_classes(["field-home"]).build();
        all.append(&home);
        let field = Rc::new(Self {
            root,
            bin,
            home,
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
        if !self.root.is_visible() {
            self.root.set_visible(true);
            self.bin.come_in();
        }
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
        self.bin.settle();
        self.root.set_visible(false);
        if let Some(view) = self.window().and_then(|w| w.extras.peek.tab().or_else(|| w.active())).and_then(|t| t.view()) {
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
            (_, Mode::Beside) => "Open beside this page".into(),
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

    pub fn key(&self, key: gdk::Key, held: gdk::ModifierType) -> glib::Propagation {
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
                if self.list.selected_row().is_some() {
                    self.mode.set(Mode::New);
                    self.go(held.contains(M::CONTROL_MASK));
                }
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
        if last.is_empty() && !text.is_empty() {
            // A page is about to be asked for: what it needs is there by then.
            if let Some(w) = self.window() {
                glib::timeout_add_local_once(READY, move || drop(w.app.engine.settings().clone()));
            }
        }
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
                let (url, is_search) = address_for(text, &w.app.settings.borrow());
                rows.push(match is_search {
                    true => row("system-search-symbolic", format!("Search for “{typed}”"), &engine, Target::Url(url)),
                    false => row("go-next-symbolic", bare(&url).into(), "", Target::Typed(url)),
                });
            }
        } else if let Some(site) = self.site.get() {
            if !typed.is_empty() {
                rows.push(row("system-search-symbolic", format!("Search {} for “{typed}”", site.name), "", Target::Url(site.url(typed))));
            }
            let past = w.profile.get().history().borrow().searches(site, typed, if typed.is_empty() { 5 } else { 3 });
            let past = past.into_iter().filter(|p| p != typed);
            rows.extend(past.map(|p| row(HISTORY, p.clone(), site.name, Target::Url(site.url(&p)))));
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
            let (exact, near) = commands(&w, typed);
            rows.extend(exact);
            let mut seen = vec![bare(&url).trim_end_matches('/').to_string()];
            rows.push(match address::keyword(typed).filter(|_| is_search) {
                Some((site, words)) => row("system-search-symbolic", format!("Search {} for “{words}”", site.name), "", Target::Url(url)),
                None if is_search => row("system-search-symbolic", format!("Search for “{typed}”"), &engine, Target::Url(url)),
                None => row("go-next-symbolic", bare(&url).into(), "", Target::Typed(url)),
            });
            rows.extend(tabs(&w, typed).take(3));
            let kept = w.profile.get().marks().all.borrow().search(text, 3).into_iter().map(|b| ("user-bookmarks-symbolic", b));
            for (icon, (u, t)) in kept.chain(past.into_iter().map(|b| (HISTORY, b))) {
                let short = bare(&u).trim_end_matches('/').to_string();
                if seen.len() <= PLACES && !seen.contains(&short) {
                    let title = if t.is_empty() { bare(&u).into() } else { t };
                    rows.push(row(icon, title, bare(&u), Target::Url(u.clone())));
                    seen.push(short);
                }
            }
            if !is_search {
                rows.push(row("system-search-symbolic", format!("Search for “{typed}”"), "", Target::Url(search())));
            }
            rows.extend(near);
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
        self.fill_home(&w, matches!(self.mode.get(), Mode::New | Mode::Beside) && typed.is_empty() && self.site.get().is_none());
    }

    fn fill_home(&self, w: &Rc<Window>, on: bool) {
        while let Some(tile) = self.home.first_child() {
            self.home.remove(&tile);
        }
        let marks = w.profile.get().marks();
        let marks = marks.all.borrow();
        let sites = if on { marks.home() } else { vec![] };
        self.home.set_visible(!sites.is_empty());
        for (i, n) in sites.into_iter().enumerate() {
            let url = n.url().unwrap_or("").to_string();
            let face = gtk::Box::new(Orientation::Horizontal, 8);
            let first = letter(&url, &n.title).unwrap_or("·".into());
            face.append(&gtk::Label::builder().label(first).valign(Align::Center).css_classes(["home-letter"]).build());
            let name = if n.title.is_empty() { bare(&url).split('/').next().unwrap_or("") } else { &n.title };
            face.append(&gtk::Label::builder().label(name).xalign(0.0).hexpand(true).ellipsize(pango::EllipsizeMode::End).build());
            let b = gtk::Button::builder().child(&face).tooltip_text(bare(&url)).css_classes(["home-tile"]).build();
            b.connect_clicked(clone!(#[weak] w, move |_| {
                let url = url.clone();
                crate::actions::later(move || w.field.go_to(&w, Target::Url(url), false)); // the tile goes with the field
            }));
            self.home.attach(&b, i as i32 % 4, i as i32 / 4, 1, 1);
        }
    }

    fn go(&self, behind: bool) {
        let Some(w) = self.window() else { return };
        let at = self.list.selected_row().map(|r| r.index() as usize);
        let target = match at.and_then(|i| self.rows.borrow().get(i).map(|r| r.target.clone())) {
            Some(target) => target,
            None if self.entry.text().trim().is_empty() => return self.close(),
            None => Target::Typed(address_for(&self.entry.text(), &w.app.settings.borrow()).0),
        };
        self.go_to(&w, target, behind);
    }

    fn go_to(&self, w: &Rc<Window>, target: Target, behind: bool) {
        let mode = self.mode.get();
        let beside = w.active().filter(|_| mode == Mode::Beside);
        w.extras.peek.close(false); // going somewhere from the field: the Peek goes
        self.close();
        let typed = matches!(target, Target::Typed(_));
        let url = match target {
            Target::Act(act) => return act(w),
            Target::Tab(tab) => {
                if beside.is_some_and(|b| w.join(&b, &tab, 0.5, true)) {
                    return;
                }
                let Some(there) = tab.window() else { return };
                there.win.present();
                return there.show_tab(&tab);
            }
            Target::Url(url) | Target::Typed(url) => url,
        };
        if pages::kind_of(&url).is_some() {
            return w.open_page(&url);
        }
        // A pinned tab keeps to its own site.
        let stays = |t: &Rc<Tab>| !t.pinned.get() || t.home.get().is_some_and(|h| host_of(&url) == host_of(&h));
        match (beside, w.active().filter(|t| mode != Mode::New && stays(t))) {
            (Some(beside), _) => w.open_beside(&url, &beside),
            (_, Some(tab)) => {
                w.load(&tab, &url);
                w.select(&tab);
            }
            _ => drop(w.open_tab(&url, !behind)),
        }
        let profile = w.profile.get();
        if typed && !profile.private {
            profile.history().borrow_mut().visit(&url, "", true);
        }
    }
}

/// Seek's own pages, settings and spaces: (the one named in full, those with a word
/// starting so).
fn commands(w: &Rc<Window>, typed: &str) -> (Vec<Row>, Vec<Row>) {
    let typed = typed.to_lowercase();
    let act = |title: String, act: Rc<dyn Fn(&Rc<Window>)>| Row { icon: "preferences-system-symbolic", title, note: String::new(), target: Target::Act(act) };
    let pages = [
        ("Settings", "settings"), ("History", "history"), ("Downloads", "downloads"), ("Bookmarks", "bookmarks"), ("Passwords", "passwords"),
        ("Spaces", "spaces"), ("Bring Things Over", "import"), ("Closed Tabs", "closed"),
    ];
    let mut named: Vec<Row> = pages.iter().map(|(name, page)| act(name.to_string(), Rc::new(|w| w.open_page(page)))).collect();
    let others: [(&str, fn(&Rc<Window>)); 6] = [
        ("New Space", |w| w.new_space()),
        ("New Window", |w| drop(w.app.new_window(false))),
        ("New Private Window", |w| drop(w.app.new_window(true))),
        ("Translate This Page › Show Original", |w| if let Some(t) = w.active() { w.app.toggle_translation(&t) }),
        ("Collect Data › Scrape This Page", |w| w.show_collect(Some(true))),
        ("Keyboard Shortcuts", |w| crate::shortcuts::show(&w.win)),
    ];
    named.extend(others.into_iter().map(|(name, f)| act(name.into(), Rc::new(f))));
    named.extend(settings_page::sections().map(|(name, at)| act(format!("Settings › {name}"), Rc::new(move |w| w.open_page(&at)))));
    let here = w.space.get();
    if !here.is_empty() {
        for s in w.app.spaces.borrow().list.iter().filter(|s| s.id != here) {
            let id = s.id.clone();
            named.push(act(format!("Space › {}", s.name), Rc::new(move |w| w.go_space(&id, None))));
        }
    }
    let starts = |title: &str| typed.split_whitespace().all(|word| title.to_lowercase().split_whitespace().any(|part| part.starts_with(word)));
    let (exact, rest): (Vec<_>, Vec<_>) = named.into_iter().partition(|r| r.title.to_lowercase() == typed);
    let mut near: Vec<_> = rest.into_iter().filter(|r| typed.chars().count() > 1 && starts(&r.title)).collect();
    near.extend(settings_page::named(&typed).into_iter().map(|title| {
        let find = move |w: &Rc<Window>| {
            w.open_page("settings");
            if let Some(find) = w.active().and_then(|t| t.native.get()).and_then(|p| p.find.clone()) {
                find.set_text(title);
            }
        };
        act(format!("Settings › {title}"), Rc::new(find))
    }));
    near.truncate(COMMANDS);
    (exact, near)
}

/// Open tabs that have every word, in every window, the last used first; not the one
/// in front.
fn tabs(w: &Rc<Window>, typed: &str) -> impl Iterator<Item = Row> {
    let (typed, active) = (typed.to_lowercase(), w.active());
    let found = |t: &Rc<Tab>| {
        let all = format!("{} {}", t.title.get(), t.url.get()).to_lowercase();
        !active.as_ref().is_some_and(|a| Rc::ptr_eq(a, t)) && typed.split_whitespace().all(|x| all.contains(x))
    };
    let private = w.profile.get().private;
    let windows = w.app.windows.get();
    let all = windows.iter().filter(|x| x.profile.get().private == private).flat_map(|x| x.all_tabs());
    let mut found: Vec<_> = all.filter(|t| found(t)).collect();
    found.sort_by(|a, b| b.last_active.get().total_cmp(&a.last_active.get()));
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
