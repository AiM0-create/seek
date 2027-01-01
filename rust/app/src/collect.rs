//! The panel under the page that collects what the page lists, as a table to copy or
//! save: products, results, the rows of a table. seek/collect.js finds and reads them,
//! seek_core::collect writes them. Laid out after 21st.dev's Data Table Toolbar
//! (skovhm) and Data Grid Table (ReUI), in Seek's colours.
//!
//! Going on to more pages is done slowly and up to a number the person chose: Seek
//! presses the site's own "next", as they would.

use adw::prelude::*;
use gtk::{gio, glib, glib::clone, pango, Align};
use seek_core::collect::{choice, file_name, forget, question, recipes, remember, Place, Recipe, Table};
use serde_json::json;
use std::cell::{Cell, RefCell};
use std::future::Future;
use std::rc::{Rc, Weak};
use std::time::Duration;
use webkit::prelude::WebViewExt;

use crate::app::App;
use crate::engine::{host_of, WORLD};
use crate::held::Held;
use crate::menu::Menu;
use crate::page::run;
use crate::plate;
use crate::tab::Tab;
use crate::window::Window;

const SCRIPT: &str = include_str!("../../../seek/collect.js");
const HEIGHT: i32 = 320; // and no more than this much of a small window:
const SHARE: f64 = 0.42;
const FILE: &str = "collect.json";
const PAUSE: u64 = 1200; // between two pages, for the site's sake
const LOOK: u64 = 400;
const WAIT: u64 = 14_000; // for the next page to come
const WAIT_SCROLL: u64 = 4_000;
const SETTLE: u64 = 500;
const LATE: [u64; 2] = [1500, 3000];
const ASKED_OF: usize = 4; // tables a model chooses from
const PAGES: [(&str, usize); 4] = [("The Next Page", 1), ("Up to 10 Pages", 10), ("Up to 50 Pages", 50), ("Up to 200 Pages", 200)];

pub struct Collect {
    pub root: gtk::Box,
    window: Weak<Window>,
    which: gtk::DropDown,
    names: gtk::StringList,
    filling: Cell<bool>,
    columns: gtk::MenuButton,
    lines: gtk::Box,
    more: gtk::MenuButton,
    stop: gtk::Button,
    save: gtk::MenuButton,
    copy: gtk::Button,
    wish: gtk::Entry,
    said: gtk::Label,
    sheet: gtk::ColumnView,
    rows: gio::ListStore,
    nothing: gtk::Label,
    stack: gtk::Stack,
    /// What the page has to choose from, and the one shown.
    places: Held<Vec<Place>>,
    at: Cell<usize>,
    table: RefCell<Table>,
    /// The tab and address they are from.
    tab: RefCell<Weak<Tab>>,
    url: Held<String>,
    /// It was read while it was still coming: again once it has.
    early: Cell<bool>,
    /// A column was changed: nothing takes its place by itself.
    touched: Cell<bool>,
    going: RefCell<Option<glib::JoinHandle<()>>>,
    paging: Cell<bool>,
}

async fn wait(ms: u64) {
    glib::timeout_future(Duration::from_millis(ms)).await;
}

/// What a line of collect.js says, as text; None where the page is going, or gone.
async fn page_says(view: &webkit::WebView, code: &str) -> Option<String> {
    view.evaluate_javascript_future(SCRIPT, Some(WORLD), None).await.ok()?;
    let said = view.call_async_javascript_function_future(&format!("return await __collect.{code}"), None, Some(WORLD), None).await.ok()?;
    said.is_string().then(|| said.to_str().into())
}

fn what(place: &Place, table: Option<&Table>) -> String {
    let mut out = json!(place);
    if let Some(t) = table {
        out["columns"] = json!(t.columns);
    }
    out.to_string()
}

async fn read(view: &webkit::WebView, place: &Place, as_in: Option<&Table>) -> Option<Table> {
    serde_json::from_str(&page_says(view, &format!("read({})", what(place, as_in))).await?).ok()
}

fn count(n: usize, one: &str) -> String {
    format!("{} {one}{}", plate::grouped(n), if n == 1 { "" } else { "s" })
}

impl App {
    fn recipes(&self) -> Vec<Recipe> {
        self.store.borrow().read(&self.folders.data.join(FILE)).map(|v| recipes(&v)).unwrap_or_default()
    }

    fn keep_recipes(&self, change: impl FnOnce(&mut Vec<Recipe>)) {
        let mut all = self.recipes();
        change(&mut all);
        self.store.borrow_mut().write(&self.folders.data.join(FILE), json!(all), true);
    }
}

impl Collect {
    pub fn new(w: &Rc<Window>) -> Rc<Self> {
        plate::load_css();
        let names = gtk::StringList::new(&[]);
        let button = |label: &str, tip: &str| gtk::MenuButton::builder().label(label).tooltip_text(tip).valign(Align::Center).css_classes(["collect-menu"]).build();
        let panel = Rc::new_cyclic(|panel: &Weak<Self>| {
            let act = |act: fn(&Rc<Self>)| clone!(#[strong] panel, move || if let Some(p) = panel.upgrade() { act(&p) });
            Self {
                root: gtk::Box::builder().orientation(gtk::Orientation::Vertical).css_classes(["plate", "collect"]).height_request(HEIGHT).vexpand(false).build(),
                window: Rc::downgrade(w),
                which: gtk::DropDown::builder().model(&names).valign(Align::Center).tooltip_text("What to collect from this page").build(),
                names,
                filling: Cell::new(false),
                columns: button("Columns", "Choose the columns and their names"),
                lines: plate::vbox("", 2),
                more: button("More Pages", "Go on to the next pages and collect those too"),
                stop: plate::main_pill("Stop", act(Self::halt)),
                save: button("Save", "Save the table as a file"),
                copy: plate::pill("Copy", act(Self::copy)),
                wish: gtk::Entry::builder().placeholder_text("Or say what you want: names and prices").width_chars(34).max_length(500).valign(Align::Center).build(),
                said: plate::label("", "plate-detail"),
                sheet: gtk::ColumnView::builder().show_row_separators(true).css_classes(["collect-sheet"]).build(),
                rows: gio::ListStore::new::<glib::BoxedAnyObject>(),
                nothing: plate::words("", "plate-nothing"),
                stack: gtk::Stack::builder().vexpand(true).build(),
                places: Held::default(),
                at: Cell::new(0),
                table: RefCell::default(),
                tab: RefCell::default(),
                url: Held::default(),
                early: Cell::new(false),
                touched: Cell::new(false),
                going: RefCell::default(),
                paging: Cell::new(false),
            }
        });
        panel.lay_out(w);
        panel
    }

    fn lay_out(self: &Rc<Self>, w: &Rc<Window>) {
        let panel = self;
        if let Some(surface) = w.win.surface() {
            surface.connect_height_notify(clone!(#[weak] panel, move |_| panel.fit()));
        }
        // In a narrow window the buttons go on in a second line.
        let head = adw::WrapBox::builder().child_spacing(6).line_spacing(6).css_classes(["collect-head"]).build();
        self.which.update_property(&[gtk::accessible::Property::Label("What to collect")]);
        head.append(&self.which);
        head.append(&plate::pill("Pick on the Page", clone!(#[weak] panel, move || panel.pick())));
        head.append(&self.columns);
        head.append(&self.more);
        head.append(&self.stop);
        head.append(&self.copy);
        head.append(&self.save);
        self.stop.set_visible(false);
        self.copy.set_tooltip_text(Some("Copy the table, to paste in a spreadsheet"));
        let top = gtk::Box::builder().spacing(6).build();
        head.set_hexpand(true);
        top.append(&head);
        let close = plate::door("window-close-symbolic", "Close (Ctrl+Shift+X)", clone!(#[weak] panel, move || panel.shut()));
        close.set_valign(Align::Start);
        close.set_margin_top(8);
        close.set_margin_end(8);
        top.append(&close);
        self.root.append(&top);

        self.which.connect_selected_notify(clone!(#[weak] panel, move |d| if !panel.filling.get() {
            panel.choose(d.selected() as usize);
        }));
        let none = gtk::NoSelection::new(Some(self.rows.clone()));
        self.sheet.set_model(Some(&none));
        let sheet = gtk::ScrolledWindow::builder().child(&self.sheet).build();
        self.nothing.set_halign(Align::Center);
        self.nothing.set_valign(Align::Center);
        self.nothing.set_justify(gtk::Justification::Center);
        self.stack.add_named(&sheet, Some("sheet"));
        let nothing = gtk::ScrolledWindow::builder().hscrollbar_policy(gtk::PolicyType::Never).child(&self.nothing).build();
        self.stack.add_named(&nothing, Some("nothing"));
        self.root.append(&self.stack);

        let foot = gtk::Box::builder().spacing(12).css_classes(["collect-foot"]).build();
        self.said.set_hexpand(true);
        foot.append(&self.said);
        self.wish.connect_activate(clone!(#[weak] panel, move |e| panel.ask(e.text().trim())));
        foot.append(&self.wish);
        self.root.append(&foot);

        let scroller = gtk::ScrolledWindow::builder().hscrollbar_policy(gtk::PolicyType::Never).propagate_natural_height(true).max_content_height(380);
        self.lines.add_css_class("plate");
        self.lines.set_width_request(340);
        self.columns.set_popover(Some(&gtk::Popover::builder().child(&scroller.child(&self.lines).build()).build()));
        self.columns.set_create_popup_func(clone!(#[weak] panel, move |_| panel.fill_columns()));
        let pages = Menu::new();
        for (name, n) in PAGES {
            pages.item(name, "", clone!(#[weak] panel, move || panel.go_on(n)));
        }
        self.more.set_popover(Some(&pages.popover));
        let files = Menu::new();
        for (name, kind) in [("Spreadsheet (CSV)", "csv"), ("JSON", "json"), ("Markdown", "md")] {
            files.item(name, "", clone!(#[weak] panel, move || panel.save(kind)));
        }
        self.save.set_popover(Some(&files.popover));
        let keys = gtk::EventControllerKey::new();
        keys.connect_key_pressed(clone!(#[weak] panel, #[upgrade_or] glib::Propagation::Proceed, move |_, key, _, _| {
            if key != gtk::gdk::Key::Escape {
                return glib::Propagation::Proceed;
            }
            if panel.going.borrow().is_some() { panel.halt() } else { panel.shut() }
            glib::Propagation::Stop
        }));
        self.root.add_controller(keys);
        let models = w.app.models();
        models.watchers.add(clone!(#[weak] panel, #[upgrade_or] false, move |_| {
            panel.fill_wish();
            true
        }));
        self.fill_wish();
        self.fit();
    }

    pub fn fit(&self) {
        let high = self.window.upgrade().and_then(|w| w.win.surface()).map_or(0, |s| s.height());
        self.root.set_height_request(if high > 0 { HEIGHT.min((f64::from(high) * SHARE) as i32) } else { HEIGHT });
    }

    /// The line to ask in, once a model is there to answer.
    fn fill_wish(&self) {
        let Some(w) = self.window.upgrade() else { return };
        let models = w.app.models();
        let model = models.in_use().map(|m| (models.model(m), models.base(m))).filter(|(m, _)| !m.is_empty());
        self.wish.set_visible(model.is_some());
        if let Some((model, base)) = model {
            let at = host_of(&base);
            let to = if ["localhost", "127.0.0.1", "::1"].contains(&at.as_str()) { "on this computer".into() } else { format!("at {at}") };
            self.wish.set_tooltip_text(Some(&format!("{model}, {to}, chooses the columns. It is sent your words and three values of each column.")));
        }
    }

    // -- one thing at a time ------------------------------------------------------------

    fn start(self: &Rc<Self>, act: impl Future<Output = ()> + 'static) {
        self.drop_going();
        let panel = Rc::downgrade(self);
        // It begins once this is over (spawned, it waits its turn), so it's kept first.
        let task = glib::spawn_future_local(async move {
            act.await;
            if let Some(panel) = panel.upgrade() {
                panel.going.take();
                panel.paged(false);
            }
        });
        self.going.replace(Some(task));
    }

    fn drop_going(&self) {
        let going = self.going.take();
        if let Some(going) = going {
            going.abort();
            if let Some(view) = self.view() {
                run(&view, "window.__collect && __collect.stop()");
            }
        }
        self.paged(false);
    }

    fn halt(self: &Rc<Self>) {
        self.drop_going();
        self.tell("Stopped");
    }

    fn paged(&self, on: bool) {
        self.paging.set(on);
        self.stop.set_visible(on);
        self.more_ready();
    }

    /// Greyed out while it goes on, not hidden: its menu is still closing.
    fn more_ready(&self) {
        let list = self.places.get().get(self.at.get()).is_some_and(|p| p.kind != "page");
        self.more.set_sensitive(list && !self.paging.get() && !self.table.borrow().rows.is_empty());
    }

    fn shut(&self) {
        if let Some(w) = self.window.upgrade() {
            w.show_collect(Some(false));
        }
    }

    /// The panel is put away, or its window is closing.
    pub fn gone(&self) {
        self.drop_going();
        self.rows.remove_all();
        self.table.take();
        self.url.take();
    }

    fn view(&self) -> Option<webkit::WebView> {
        self.tab.borrow().upgrade()?.view()
    }

    fn page(&self) -> Option<(webkit::WebView, Place)> {
        Some((self.view()?, self.places.get().get(self.at.get())?.clone()))
    }

    // -- what the page has -------------------------------------------------------------

    /// Another page is in front, or has come. What is being gathered over many pages
    /// goes on.
    pub fn follow(self: &Rc<Self>) {
        let Some(tab) = self.window.upgrade().and_then(|w| w.active()) else { return };
        let same = self.tab.borrow().upgrade().is_some_and(|t| Rc::ptr_eq(&t, &tab)) && self.url.get() == tab.url.get();
        if !self.paging.get() && (!same || self.early.get() && tab.view().is_some_and(|v| !v.is_loading())) {
            self.look();
        }
    }

    pub fn look(self: &Rc<Self>) {
        self.drop_going();
        let Some(tab) = self.window.upgrade().and_then(|w| w.active()) else { return };
        self.tab.replace(Rc::downgrade(&tab));
        self.url.set(tab.url.get());
        self.places.take();
        self.show(Table::default());
        self.fill_places();
        let Some(view) = tab.view().filter(|_| tab.url.get().starts_with("http") && !tab.failed.get()) else {
            return self.none("Open a page with a list on it: products, search results, a table.");
        };
        self.none("Looking…");
        self.touched.set(false);
        self.early.set(view.is_loading());
        if self.early.get() && tab.here.get() != tab.url.get() {
            return; // what is there is still the page before it
        }
        let (panel, host) = (Rc::downgrade(self), host_of(&tab.url.get()));
        self.start(async move {
            let said = page_says(&view, "lists()").await.and_then(|s| serde_json::from_str::<Vec<Place>>(&s).ok());
            let Some(mut places) = said else {
                if let Some(p) = panel.upgrade() { p.none("This page can't be read yet. Press Ctrl+Shift+X again once it has come.") }
                return;
            };
            // What was kept for this site comes first, where the page has it.
            let kept = panel.upgrade().and_then(|p| p.window.upgrade()).map(|w| w.app.recipes()).unwrap_or_default();
            for r in kept.into_iter().filter(|r| r.host == host) {
                let found = read(&view, &r.place, Some(&Table { columns: r.columns.clone(), rows: vec![] })).await.filter(|t| !t.rows.is_empty());
                let (Some(table), Some(p)) = (found, panel.upgrade()) else { continue };
                places.retain(|o| o.sel != r.place.sel || o.kind != r.place.kind);
                places.insert(0, Place { n: table.rows.len(), ..r.place });
                p.places.set(places);
                p.at.set(0);
                p.fill_places();
                return p.show(table);
            }
            let Some(p) = panel.upgrade() else { return };
            p.places.set(places);
            p.at.set(0);
            p.fill_places();
            p.read_chosen(&view).await;
            drop(p);
            // Many pages fetch their list once they are there.
            for ms in LATE {
                wait(ms).await;
                let now = page_says(&view, "lists()").await.and_then(|s| serde_json::from_str::<Vec<Place>>(&s).ok());
                let (Some(p), Some(now)) = (panel.upgrade(), now) else { return };
                if p.touched.get() {
                    return;
                }
                let was = p.places.get();
                if now.first() != was.first() {
                    p.places.set(now);
                    p.at.set(0);
                    p.fill_places();
                    p.read_chosen(&view).await;
                }
            }
        });
    }

    fn fill_places(&self) {
        self.filling.set(true);
        let places = self.places.get();
        let name = |p: &Place| {
            let label: String = p.label.chars().take(28).collect();
            match p.kind.as_str() {
                "page" => "About this page".to_string(),
                kind => format!("{} · {}", if label.is_empty() { if kind == "table" { "Table" } else { "List" } } else { &label }, plate::grouped(p.n)),
            }
        };
        let names: Vec<String> = places.iter().map(name).collect();
        self.names.splice(0, self.names.n_items(), &names.iter().map(String::as_str).collect::<Vec<_>>());
        self.which.set_selected(self.at.get() as u32);
        self.which.set_visible(!places.is_empty());
        self.filling.set(false);
    }

    async fn read_chosen(self: &Rc<Self>, view: &webkit::WebView) {
        let Some(place) = self.places.get().get(self.at.get()).cloned() else { return };
        match read(view, &place, None).await {
            Some(table) if !table.rows.is_empty() => {
                self.show(table);
                run(view, &format!("__collect.flash({})", what(&place, None)));
            }
            _ => self.none("There is nothing to collect here. Pick on the Page lets you show what you want."),
        }
    }

    fn choose(self: &Rc<Self>, at: usize) {
        if at >= self.places.get().len() {
            return;
        }
        self.at.set(at);
        let (panel, Some(view)) = (Rc::downgrade(self), self.view()) else { return };
        self.start(async move {
            if let Some(p) = panel.upgrade() {
                p.read_chosen(&view).await;
            }
        });
    }

    /// A click on the page shows what is meant.
    fn pick(self: &Rc<Self>) {
        let Some(view) = self.view() else { return };
        view.grab_focus();
        self.tell("Click one of the things on the page. Esc stops.");
        let panel = Rc::downgrade(self);
        self.start(async move {
            let said = page_says(&view, "pick()").await.and_then(|s| serde_json::from_str::<Place>(&s).ok());
            let Some(p) = panel.upgrade() else { return };
            let Some(place) = said else { return p.sum() };
            p.places.update(|all| {
                all.retain(|o| o.sel != place.sel || o.kind != place.kind);
                all.insert(0, place);
            });
            p.at.set(0);
            p.fill_places();
            p.read_chosen(&view).await;
        });
    }

    // -- the table ----------------------------------------------------------------------

    fn none(&self, text: &str) {
        self.nothing.set_label(text);
        self.stack.set_visible_child_name("nothing");
        self.tell("");
    }

    fn tell(&self, text: &str) {
        self.said.set_label(text);
    }

    fn sum(&self) {
        let table = self.table.borrow();
        let text = if table.rows.is_empty() { String::new() } else { format!("{} · {}", count(table.rows.len(), "row"), count(table.shown().len(), "column")) };
        drop(table);
        self.tell(&text);
    }

    fn show(&self, table: Table) {
        let some = !table.rows.is_empty();
        self.table.replace(table);
        for w in [self.columns.upcast_ref::<gtk::Widget>(), self.copy.upcast_ref(), self.save.upcast_ref()] {
            w.set_sensitive(some);
        }
        self.more_ready();
        self.draw();
        self.sum();
        if some {
            self.stack.set_visible_child_name("sheet");
        }
    }

    fn draw(&self) {
        self.rows.remove_all();
        while let Some(old) = self.sheet.columns().item(0).and_downcast::<gtk::ColumnViewColumn>() {
            self.sheet.remove_column(&old);
        }
        let (columns, shown) = { let t = self.table.borrow(); (t.columns.clone(), t.shown()) };
        for i in shown {
            let (cells, c) = (gtk::SignalListItemFactory::new(), &columns[i]);
            cells.connect_setup(|_, item| if let Some(item) = item.downcast_ref::<gtk::ListItem>() {
                item.set_child(Some(&gtk::Label::builder().xalign(0.0).ellipsize(pango::EllipsizeMode::End).single_line_mode(true).build()));
            });
            cells.connect_bind(move |_, item| {
                let Some(item) = item.downcast_ref::<gtk::ListItem>() else { return };
                let (Some(label), Some(row)) = (item.child().and_downcast::<gtk::Label>(), item.item().and_downcast::<glib::BoxedAnyObject>()) else { return };
                let row = row.borrow::<Vec<String>>();
                let text = row.get(i).map_or("", String::as_str);
                label.set_label(text);
                label.set_tooltip_text(Some(text).filter(|t| t.chars().count() > 20));
            });
            let wide = match c.kind.as_str() { "price" | "date" => 120, "link" | "picture" => 200, _ if c.name == "Name" => 280, _ => 180 };
            let column = gtk::ColumnViewColumn::builder().title(&c.name).factory(&cells).resizable(true).fixed_width(wide).build();
            self.sheet.append_column(&column);
        }
        self.add_lines(0);
    }

    /// The table's rows from `from` on, shown too.
    fn add_lines(&self, from: usize) {
        let new: Vec<glib::BoxedAnyObject> = self.table.borrow().rows[from..].iter().cloned().map(glib::BoxedAnyObject::new).collect();
        self.rows.extend_from_slice(&new);
    }

    fn host(&self) -> String {
        host_of(&self.url.get())
    }

    fn kept(&self) -> bool {
        let (host, place) = (self.host(), self.places.get().get(self.at.get()).cloned().unwrap_or_default());
        self.window.upgrade().is_some_and(|w| w.app.recipes().iter().any(|r| r.host == host && r.place.sel == place.sel && r.place.kind == place.kind))
    }

    fn keep(&self, on: bool) {
        let (Some(w), Some(place)) = (self.window.upgrade(), self.places.get().get(self.at.get()).cloned()) else { return };
        let (host, columns) = (self.host(), self.table.borrow().columns.clone());
        w.app.keep_recipes(|all| if on { remember(all, Recipe { host, place, columns }) } else { forget(all, &host, &place) });
    }

    fn changed(&self) {
        self.touched.set(true);
        self.draw();
        self.sum();
        if self.kept() {
            self.keep(true);
        }
    }

    fn fill_columns(self: &Rc<Self>) {
        plate::empty(&self.lines);
        let (panel, table) = (self, self.table.borrow().clone());
        for (i, c) in table.columns.iter().enumerate() {
            let row = gtk::Box::builder().spacing(8).css_classes(["collect-column"]).build();
            let tick = gtk::CheckButton::builder().active(c.shown).valign(Align::Center).tooltip_text("In the table").build();
            tick.connect_toggled(clone!(#[weak] panel, move |t| {
                if let Some(c) = panel.table.borrow_mut().columns.get_mut(i) {
                    c.shown = t.is_active();
                }
                panel.changed();
            }));
            row.append(&tick);
            let all = plate::vbox("", 2);
            all.set_hexpand(true);
            let name = plate::name_entry(&c.name, 60);
            let named = clone!(#[weak] panel, move |e: &gtk::Entry| {
                let was = panel.table.borrow().columns.get(i).map(|c| c.name.clone()).unwrap_or_default();
                if was != e.text().trim() {
                    panel.table.borrow_mut().rename(i, &e.text());
                    let now = panel.table.borrow().columns.get(i).map(|c| c.name.clone()).unwrap_or_default();
                    e.set_text(&now);
                    panel.changed();
                }
            });
            name.connect_activate(named.clone());
            let left = gtk::EventControllerFocus::new();
            left.connect_leave(clone!(#[weak] name, move |_| named(&name)));
            name.add_controller(left);
            all.append(&name);
            let first = table.rows.iter().filter_map(|r| r.get(i)).find(|v| !v.is_empty()).cloned().unwrap_or_default();
            all.append(&plate::label(&first.chars().take(90).collect::<String>(), "plate-detail"));
            row.append(&all);
            self.lines.append(&row);
        }
        let (private, page) = (self.tab.borrow().upgrade().is_none_or(|t| t.profile.private), self.places.get().get(self.at.get()).is_none_or(|p| p.kind == "page"));
        if !private && !page {
            let keep = plate::switch(self.kept(), clone!(#[weak] panel, move |on| panel.keep(on)));
            let line = plate::Line::new(&format!("Remember for {}", self.host()), "These columns are ready the next time you collect there").end(&keep);
            self.lines.append(&line.row);
        }
    }

    // -- more pages ------------------------------------------------------------------------

    fn go_on(self: &Rc<Self>, most: usize) {
        let (Some((view, place)), Some(tab)) = (self.page(), self.tab.borrow().upgrade()) else { return };
        let (panel, host) = (Rc::downgrade(self), self.host());
        self.start(async move {
            let (mut pages, mut still) = (0, 0);
            let why = loop {
                let Some(p) = panel.upgrade() else { return };
                if pages >= most {
                    break "";
                }
                p.tell(&format!("{} · {}", count(p.table.borrow().rows.len(), "row"), if most == 1 { "going on…".into() } else { format!("page {} of up to {most}…", pages + 2) }));
                let how = page_says(&view, &format!("advance({})", what(&place, None))).await.unwrap_or_default();
                let limit = match how.as_str() { "press" => WAIT, "scroll" => WAIT_SCROLL, _ => break "that was the last page" };
                let (mut waited, mut new) = (0, 0);
                while waited < limit && new == 0 {
                    wait(LOOK).await;
                    waited += LOOK;
                    if !tab.has(&view) {
                        break;
                    }
                    if host_of(&view.uri().unwrap_or_default()) != host {
                        break;
                    }
                    if view.is_loading() && waited < limit / 2 {
                        continue;
                    }
                    let like = Table { columns: p.table.borrow().columns.clone(), rows: vec![] };
                    let Some(mut got) = read(&view, &place, Some(&like)).await else { continue };
                    if p.table.borrow().clone().add(got.rows.clone()) == 0 {
                        continue;
                    }
                    wait(SETTLE).await; // the rest of it
                    if let Some(all) = read(&view, &place, Some(&like)).await.filter(|t| t.rows.len() >= got.rows.len()) {
                        got = all;
                    }
                    let from = p.table.borrow().rows.len();
                    new = p.table.borrow_mut().add(got.rows);
                    p.add_lines(from);
                }
                if !tab.has(&view) {
                    break "the page was closed";
                }
                if host_of(&view.uri().unwrap_or_default()) != host {
                    break "it went to another site, so Seek stopped";
                }
                p.url.set(tab.url.get());
                if new == 0 {
                    still += 1;
                    if how == "press" || still > 1 {
                        break "there is no more";
                    }
                    continue;
                }
                still = 0;
                pages += 1;
                wait(PAUSE).await;
            };
            if let Some(p) = panel.upgrade() {
                p.sum();
                let had = p.said.label();
                p.tell(&format!("{had}{}{why}", if why.is_empty() { "" } else { " · " }));
            }
        });
        self.paged(true);
    }

    // -- a model chooses ---------------------------------------------------------------------

    fn ask(self: &Rc<Self>, wish: &str) {
        let (Some(view), Some(w)) = (self.view(), self.window.upgrade()) else { return };
        if wish.is_empty() {
            return;
        }
        let (panel, models, wish) = (Rc::downgrade(self), w.app.models(), wish.to_string());
        self.tell("Choosing the columns…");
        self.start(async move {
            let places: Vec<Place> = panel.upgrade().map(|p| p.places.get()).unwrap_or_default().into_iter().collect();
            let mut lists = vec![];
            for place in places {
                if lists.len() < ASKED_OF || place.kind == "page" {
                    if let Some(table) = read(&view, &place, None).await.filter(|t| !t.rows.is_empty()) {
                        lists.push((place, table));
                    }
                }
            }
            let answer = RefCell::new(String::new());
            let said = models.ask(vec![("user", question(&wish, &lists))], |text| answer.borrow_mut().push_str(text)).await;
            let Some(p) = panel.upgrade() else { return };
            if let Err(why) = said {
                return p.tell(&why);
            }
            let Some((i, chosen)) = choice(&answer.take(), &lists) else {
                return p.tell("The model found nothing like that on this page");
            };
            let (place, mut table) = lists.swap_remove(i);
            table.arrange(&chosen);
            p.at.set(p.places.get().iter().position(|o| *o == place).unwrap_or(0));
            p.fill_places();
            p.show(table);
            run(&view, &format!("__collect.flash({})", what(&place, None)));
        });
    }

    // -- out of Seek ---------------------------------------------------------------------------

    pub fn written(&self, kind: &str) -> String {
        let t = self.table.borrow();
        match kind {
            "csv" => t.csv(),
            "json" => t.json(),
            "md" => t.markdown(),
            _ => t.tabbed(),
        }
    }

    fn copy(self: &Rc<Self>) {
        self.root.clipboard().set_text(&self.written("tabbed"));
        if let Some(w) = self.window.upgrade() {
            w.toast(&format!("{} copied", count(self.table.borrow().rows.len(), "row")));
        }
    }

    fn save(&self, kind: &str) {
        let (Some(w), text) = (self.window.upgrade(), self.written(kind)) else { return };
        let title = self.tab.borrow().upgrade().map(|t| t.title.get().to_string()).unwrap_or_default();
        let folder = gio::File::for_path(w.app.downloads_folder());
        let dialog = gtk::FileDialog::builder().title("Save the table").initial_name(format!("{}.{kind}", file_name(&title))).initial_folder(&folder).build();
        dialog.save(Some(&w.win), None::<&gio::Cancellable>, clone!(#[weak] w, move |file| {
            let Ok(file) = file else { return }; // put away
            let name = file.basename().unwrap_or_default();
            match file.replace_contents(text.as_bytes(), None, false, gio::FileCreateFlags::REPLACE_DESTINATION, None::<&gio::Cancellable>) {
                Ok(_) => w.toast(&format!("Saved {}", name.display())),
                Err(e) => w.toast(&format!("Couldn't save it: {}", e.message())),
            }
        }));
    }
}
