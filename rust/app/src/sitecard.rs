//! The site card: what belongs to the page you are on, in one place. The site and
//! how private the connection is, its address, its zoom, whether the blocker works
//! there, what it was allowed this session, what you've hidden on it, and the few
//! things you do to a page.
//!
//! It never takes the keys: the caret stays where it was, in the address field or
//! the page. Esc, a click anywhere else, or one of its actions puts it away.

use gtk::{gdk, glib, glib::clone, pango, prelude::*, Align, Orientation, PositionType};
use seek_core::{folders, names::display, sitecard as words};
use serde_json::json;
use std::cell::Cell;
use std::rc::{Rc, Weak};
use webkit::prelude::*;

use crate::engine::host_of;
use crate::folders_card;
use crate::held::Held;
use crate::motion::ScaleBin;
use crate::page::run;
use crate::tab::Tab;
use crate::window::Window;

const LEAST: i32 = 340; // high, however small the window: it may reach outside it
const WIDTH: i32 = 320;
const GAP: i32 = 6; // from what it hangs from

pub struct SiteCard {
    popover: gtk::Popover,
    view: gtk::Viewport,
    scroller: gtk::ScrolledWindow,
    bin: ScaleBin,
    window: Held<Weak<Window>>,
    pub tab: Held<Option<Rc<Tab>>>,
    anchor: Held<Option<gtk::Widget>>,
    /// The hidden things' list is open.
    expanded: Cell<bool>,
    /// (site, selector) shown on the page while its row is hovered.
    revealed: Held<Option<(String, String)>>,
}

fn label(text: &str, css: &str) -> gtk::Label {
    // Asks for little and takes the row: the card stays as wide as it is.
    let label = gtk::Label::builder().label(text).xalign(0.0).css_classes([css]).max_width_chars(1).hexpand(true);
    label.ellipsize(pango::EllipsizeMode::End).build()
}

fn wrapped(text: &str, css: &str, mode: pango::WrapMode) -> gtk::Label {
    let label = gtk::Label::builder().label(text).xalign(0.0).css_classes([css]).max_width_chars(1).hexpand(true);
    label.wrap(true).wrap_mode(mode).build()
}

fn button(child: &impl IsA<gtk::Widget>, tip: &str, css: &str) -> gtk::Button {
    let b = gtk::Button::builder().child(child).valign(Align::Center).css_classes(["flat", css]).focus_on_click(false).build();
    if !tip.is_empty() {
        b.set_tooltip_text(Some(tip));
    }
    b
}

fn pill(text: &str, tip: &str) -> gtk::Button {
    button(&gtk::Label::new(Some(text)), tip, "card-pill")
}

fn row(css: &str, vertical: bool, spacing: i32) -> gtk::Box {
    let way = if vertical { Orientation::Vertical } else { Orientation::Horizontal };
    gtk::Box::builder().orientation(way).spacing(spacing).css_classes(["card-row", css]).build()
}

/// Two lines, one over the other: what it is, and how it is now.
fn both(text: &str, now: &gtk::Label) -> gtk::Box {
    let all = gtk::Box::builder().orientation(Orientation::Vertical).spacing(1).hexpand(true).build();
    all.append(&label(text, "card-text"));
    all.append(now);
    all
}

fn switch(on: bool, act: impl Fn(bool) + 'static) -> gtk::Switch {
    let s = gtk::Switch::builder().focus_on_click(false).valign(Align::Center).active(on).build();
    s.connect_active_notify(move |s| act(s.is_active()));
    s
}

fn percent(tab: &Tab) -> String {
    format!("{:.0}%", tab.view().map_or(1.0, |v| v.zoom_level()) * 100.0)
}

impl SiteCard {
    pub fn new() -> Rc<Self> {
        let view = gtk::Viewport::builder().scroll_to_focus(true).build();
        // With its lists open it can be taller than a small screen, and GTK closes a
        // popover that has no room: it scrolls instead.
        let scroller = gtk::ScrolledWindow::builder().child(&view).hscrollbar_policy(gtk::PolicyType::Never);
        let scroller = scroller.propagate_natural_height(true).propagate_natural_width(true).build();
        let bin = ScaleBin::new(&scroller);
        let popover = gtk::Popover::builder().autohide(false).has_arrow(false).focusable(false).css_classes(["site-card"]).child(&bin).build();
        let card = Rc::new(Self {
            popover,
            view,
            scroller,
            bin,
            window: Held::default(),
            tab: Held::default(),
            anchor: Held::default(),
            expanded: Cell::new(false),
            revealed: Held::default(),
        });
        card.popover.connect_closed(clone!(#[weak] card, move |_| card.closed()));
        card
    }

    pub fn belongs_to(&self, window: &Rc<Window>) {
        self.window.set(Rc::downgrade(window));
    }

    // -- opening and closing ---------------------------------------------------

    pub fn is_open(&self) -> bool {
        self.popover.is_visible() && self.tab.get().is_some()
    }

    /// For this tab, hanging from `anchor` (a row, the site at the column's foot,
    /// the lock), or from the page's top corner.
    pub fn open(self: &Rc<Self>, tab: &Rc<Tab>, anchor: Option<&gtk::Widget>, side: PositionType) {
        let Some(w) = self.window.get().upgrade() else { return };
        // Its parent has no gestures of its own: a click inside a popover also goes
        // through its parent's, and a row's would take it for a click on the row.
        let root = w.all();
        if self.popover.parent().as_ref() != Some(root) {
            self.popover.set_parent(root);
        }
        self.tab.set(Some(tab.clone()));
        self.anchor.set(anchor.cloned());
        let (rect, side) = self.place(&w, anchor.map(|a| (a, side)));
        self.popover.set_pointing_to(Some(&rect));
        self.popover.set_position(side);
        // Beside a row, its top lines up with the row's; a little off what it hangs from.
        let beside = matches!(side, PositionType::Left | PositionType::Right);
        self.popover.set_valign(if beside { Align::Start } else { Align::Fill });
        self.popover.set_halign(if beside { Align::Fill } else { Align::Start });
        let (x, y) = match side {
            PositionType::Right => (GAP, -6),
            PositionType::Left => (-GAP, -6),
            PositionType::Top => (0, -GAP),
            _ => (0, GAP),
        };
        self.popover.set_offset(x, y);
        let tall = w.win.height();
        let room = match side {
            PositionType::Bottom => tall - rect.y() - rect.height(),
            PositionType::Top => rect.y(),
            _ => tall,
        };
        self.scroller.set_max_content_height((room - 2 * GAP - 16).max(LEAST));
        self.rebuild();
        self.scroller.vadjustment().set_value(0.0);
        self.popover.popup();
        self.bin.come_in();
    }

    /// Where a card hanging from this goes, in the window: beside it, or in the page's
    /// top corner when it isn't there.
    pub fn place(&self, w: &Window, from: Option<(&gtk::Widget, PositionType)>) -> (gdk::Rectangle, PositionType) {
        let root = w.all();
        if let Some((b, side)) = from.filter(|(a, _)| a.is_mapped()).and_then(|(a, side)| Some((a.compute_bounds(root)?, side))) {
            return (gdk::Rectangle::new(b.x() as i32, b.y() as i32, (b.width() as i32).max(1), (b.height() as i32).max(1)), side);
        }
        let corner = w.card.compute_bounds(root).map_or((8, 8), |b| (b.x() as i32, b.y() as i32));
        (gdk::Rectangle::new(corner.0 + 24, corner.1 + 8, 1, 1), PositionType::Bottom)
    }

    /// Whether `widget` is what opened the card, or inside it.
    pub fn hangs_from(&self, widget: Option<&gtk::Widget>) -> bool {
        self.anchor.get().zip(widget).is_some_and(|(a, w)| *w == a || w.is_ancestor(&a))
    }

    pub fn close(&self) {
        if self.popover.is_visible() {
            self.popover.popdown(); // "closed" does the rest
        } else {
            self.closed();
        }
    }

    fn closed(&self) {
        self.unreveal();
        self.bin.settle();
        self.tab.set(None);
        self.anchor.set(None);
        self.expanded.set(false);
    }

    /// The window goes, and what hangs from it.
    pub fn end(&self) {
        self.closed();
        if self.popover.parent().is_some() {
            self.popover.unparent();
        }
    }

    // -- what's on it -------------------------------------------------------------

    pub fn rebuild(self: &Rc<Self>) {
        let (Some(w), Some(tab)) = (self.window.get().upgrade(), self.tab.get()) else { return };
        let all = gtk::Box::builder().orientation(Orientation::Vertical).css_classes(["site-card-box"]).width_request(WIDTH).build();
        let url = tab.url.get();
        let host = host_of(&url);
        let site = (url.starts_with("http://") || url.starts_with("https://")) && !host.is_empty();
        self.head(&all, &url, &tab.title.get());
        self.connection(&all, &url, &tab);
        self.address(&all, &url);
        self.zoom(&all, &w, &tab);
        if site {
            self.blocking(&all, &w, &host);
            self.dusk(&all, &w, &tab);
            self.awake(&all, &w, &host);
            self.sound(&all, &w, &host);
            self.folder(&all, &w, &host);
        }
        if !host.is_empty() {
            self.permissions(&all, &w, &host);
            self.hidden(&all, &w, &host);
        }
        self.actions(&all, &w, &tab);
        self.view.set_child(Some(&all));
    }

    /// Again, once the press that asked for it is over.
    fn again(self: &Rc<Self>) {
        let card = self;
        glib::idle_add_local_once(clone!(#[weak] card, move || card.rebuild()));
    }

    /// One of the card's actions: the card goes first, then it's done (a print
    /// dialog or the find bar shouldn't come up under it).
    fn act(self: &Rc<Self>, act: impl Fn(&Rc<Window>, &Rc<Tab>) + 'static) -> impl Fn(&gtk::Button) {
        let (card, act) = (self, Rc::new(act));
        clone!(#[weak] card, move |_: &gtk::Button| {
            let (Some(w), Some(tab)) = (card.window.get().upgrade(), card.tab.get()) else { return };
            card.close();
            glib::idle_add_local_once(clone!(#[strong] act, move || act(&w, &tab)));
        })
    }

    fn head(&self, all: &gtk::Box, url: &str, title: &str) {
        let (name, under) = words::heading(url, title);
        let head = row("card-head", true, 1);
        head.append(&label(&name, "card-name"));
        let under = label(&display(&under), "card-host");
        under.set_ellipsize(pango::EllipsizeMode::Middle);
        head.append(&under);
        all.append(&head);
    }

    fn connection(&self, all: &gtk::Box, url: &str, tab: &Tab) {
        let Some((kind, said, icon)) = words::connection(url, url.starts_with("https://") && !tab.safe()) else { return };
        let line = row("card-connection", false, 10);
        line.append(&gtk::Image::builder().icon_name(icon).pixel_size(14).valign(Align::Start).css_classes(["lock", kind]).build());
        line.append(&wrapped(said, "card-text", pango::WrapMode::WordChar));
        all.append(&line);
    }

    fn address(self: &Rc<Self>, all: &gtk::Box, url: &str) {
        let line = row("card-address-row", false, 8);
        let address = wrapped(url, "card-address", pango::WrapMode::Char);
        address.set_lines(3);
        address.set_ellipsize(pango::EllipsizeMode::End);
        address.set_selectable(true);
        address.set_valign(Align::Center);
        let copy = pill("Copy", "Copy the address (Ctrl+Shift+C)");
        copy.connect_clicked(self.act(|w, tab| w.copy_url(tab)));
        line.append(&address);
        line.append(&copy);
        all.append(&line);
    }

    fn zoom(&self, all: &gtk::Box, w: &Rc<Window>, tab: &Rc<Tab>) {
        let line = row("card-zoom", false, 8);
        line.append(&label("Zoom", "card-text"));
        let now = gtk::Label::new(Some(&percent(tab)));
        let less = button(&gtk::Image::from_icon_name("list-remove-symbolic"), "Zoom Out (Ctrl+−)", "card-step");
        let middle = button(&now, "Actual Size (Ctrl+0)", "card-percent");
        let more = button(&gtk::Image::from_icon_name("list-add-symbolic"), "Zoom In (Ctrl++)", "card-step");
        for (b, by) in [(&less, -0.1), (&middle, 0.0), (&more, 0.1)] {
            b.set_sensitive(tab.view().is_some());
            b.connect_clicked(clone!(#[weak] w, #[weak] tab, #[weak] now, move |_| {
                w.zoom(by, &tab);
                now.set_label(&percent(&tab));
            }));
            line.append(b);
        }
        all.append(&line);
    }

    fn blocking(&self, all: &gtk::Box, w: &Rc<Window>, host: &str) {
        let line = row("card-blocking", false, 8);
        line.append(&both("Block ads and trackers", &label(&w.app.shield.in_short(), "card-dim")));
        let on = !w.app.shield.is_allowed(host);
        let blocks = switch(on, clone!(#[weak] w, #[to_owned] host, move |on| if w.app.shield.is_allowed(&host) == on { w.set_blocking(&host, on) }));
        line.append(&blocks);
        all.append(&line);
    }

    /// Dark pages, for this site.
    fn dusk(&self, all: &gtk::Box, w: &Rc<Window>, tab: &Rc<Tab>) {
        if !w.app.dusk.active(&w.app) || tab.reading.get() {
            return;
        }
        let line = row("card-dusk", false, 8);
        line.append(&label("Darken this site", "card-text"));
        line.append(&switch(tab.shade.darkened.get(), clone!(#[weak] w, #[weak] tab, move |on| w.app.dusk.choose(&w.app, &tab, on))));
        all.append(&line);
    }

    fn awake(&self, all: &gtk::Box, w: &Rc<Window>, host: &str) {
        let line = row("card-awake", false, 8);
        let text = label("Keep this site awake", "card-text");
        text.set_tooltip_text(Some("Its tabs never sleep or close by themselves. They hold their memory for as long as they're open"));
        line.append(&text);
        line.append(&switch(w.app.awake_for(&w.profile.get(), host), clone!(#[weak] w, #[to_owned] host, move |on| w.app.keep_awake(&w.profile.get(), &host, on))));
        all.append(&line);
    }

    /// Once you have listened to something there.
    fn sound(&self, all: &gtk::Box, w: &Rc<Window>, host: &str) {
        let Some(on) = w.app.sound_for(host) else { return };
        let line = row("card-sound", false, 8);
        let text = label("Start with sound", "card-text");
        text.set_tooltip_text(Some("Its videos play as the page opens. Off, they wait for a click"));
        line.append(&text);
        line.append(&switch(on, clone!(#[weak] w, #[to_owned] host, move |on| w.app.let_sound(&host, on))));
        all.append(&line);
    }

    /// Where its downloads go.
    fn folder(self: &Rc<Self>, all: &gtk::Box, w: &Rc<Window>, host: &str) {
        let line = row("card-folder", false, 8);
        let (of, rules) = {
            let settings = w.app.settings.borrow();
            (folders::site_for(&settings.values, host), folders::rules(&settings.values))
        };
        let now = rules.get(&of).cloned().unwrap_or_else(|| w.app.downloads_folder().to_string_lossy().into_owned());
        let now = label(&folders::short(&now), "card-dim");
        now.set_ellipsize(pango::EllipsizeMode::Middle);
        line.append(&both("Save downloads in", &now));
        if !of.is_empty() {
            let reset = pill("Reset", &format!("Save downloads from {} as usual again", display(&of)));
            reset.connect_clicked(clone!(#[weak(rename_to = card)] self, #[weak] w, move |_| {
                folders_card::set_site(&w.app, &of, None);
                card.again();
            }));
            line.append(&reset);
        }
        let choose = pill("Choose…", "");
        let host = host.to_string();
        choose.connect_clicked(self.act(move |w, _| folders_card::choose_for(w, &host, || {})));
        line.append(&choose);
        all.append(&line);
    }

    /// What the site was allowed or refused this session.
    fn permissions(self: &Rc<Self>, all: &gtk::Box, w: &Rc<Window>, host: &str) {
        let given = w.profile.get().permissions.of(host);
        if given.is_empty() {
            return;
        }
        let part = row("card-permissions", true, 0);
        part.append(&label("Permissions", "card-section-title"));
        for (kind, name, may) in given {
            let line = gtk::Box::builder().spacing(8).css_classes(["card-line"]).build();
            line.append(&label(name, "card-text"));
            line.append(&gtk::Label::builder().label(if may { "Allowed" } else { "Refused" }).css_classes(["card-dim"]).build());
            let forget = pill("Forget", &format!("Ask again next time {} wants your {}", display(host), name.to_lowercase()));
            forget.connect_clicked(clone!(#[weak(rename_to = card)] self, #[weak] w, #[to_owned] host, move |_| {
                w.profile.get().permissions.forget(&host, kind);
                card.again();
            }));
            line.append(&forget);
            part.append(&line);
        }
        all.append(&part);
    }

    /// What you've hidden on the site.
    fn hidden(self: &Rc<Self>, all: &gtk::Box, w: &Rc<Window>, host: &str) {
        let Some(hidden) = w.app.hidden.get().remove(host).filter(|h| !h.is_empty()) else { return };
        let part = row("card-hidden", true, 0);
        let inside = gtk::Box::new(Orientation::Horizontal, 8);
        inside.append(&label(&words::hidden_count(hidden.len()), "card-text"));
        let arrow = if self.expanded.get() { "pan-down-symbolic" } else { "pan-end-symbolic" };
        inside.append(&gtk::Image::builder().icon_name(arrow).css_classes(["card-dim"]).build());
        let toggle = button(&inside, "", "card-disclosure");
        toggle.connect_clicked(clone!(#[weak(rename_to = card)] self, move |_| {
            card.expanded.set(!card.expanded.get());
            card.again();
        }));
        part.append(&toggle);
        let list = gtk::Box::builder().orientation(Orientation::Vertical).visible(self.expanded.get()).build();
        let back = |text: &str, sel: Option<String>| {
            let b = pill(text, "");
            b.connect_clicked(clone!(#[weak(rename_to = card)] self, #[weak] w, #[to_owned] host, move |_| {
                card.unreveal();
                w.app.unhide(&host, sel.as_deref());
                card.again();
            }));
            b
        };
        for sel in hidden {
            let line = gtk::Box::builder().spacing(8).css_classes(["card-line", "card-hidden-row"]).tooltip_text(&sel).build();
            line.append(&label(&words::describe_selector(&sel), "card-text"));
            line.append(&back("Bring back", Some(sel.clone())));
            let over = gtk::EventControllerMotion::new();
            over.connect_enter(clone!(#[weak(rename_to = card)] self, #[to_owned] host, move |_, _, _| card.reveal(&host, &sel)));
            over.connect_leave(clone!(#[weak(rename_to = card)] self, move |_| card.unreveal()));
            line.add_controller(over);
            list.append(&line);
        }
        let every = back("Bring back all", None);
        every.add_css_class("card-all");
        every.set_halign(Align::End);
        list.append(&every);
        part.append(&list);
        all.append(&part);
    }

    /// Lift the rule hiding `sel` and outline what it hides, while the pointer is
    /// on its row.
    fn reveal(&self, host: &str, sel: &str) {
        let (Some(w), Some(tab)) = (self.window.get().upgrade(), self.tab.get()) else { return };
        let what = (host.to_string(), sel.to_string());
        self.revealed.set(Some(what.clone()));
        w.app.show_hidden(Some(what));
        if let Some(view) = tab.view() {
            run(&view, &format!("__seek.outline({})", json!(sel)));
        }
    }

    fn unreveal(&self) {
        if self.revealed.take().is_none() {
            return;
        }
        if let Some(w) = self.window.get().upgrade() {
            w.app.show_hidden(None);
        }
        if let Some(view) = self.tab.get().and_then(|t| t.view()) {
            run(&view, "__seek.outline(null)");
        }
    }

    /// What you do to the page.
    fn actions(self: &Rc<Self>, all: &gtk::Box, _w: &Rc<Window>, tab: &Rc<Tab>) {
        let line = row("card-actions", false, 0);
        line.set_homogeneous(true);
        let page = tab.view().is_some();
        let pin = if tab.pinned.get() { ("Unpin", "Unpin Tab") } else { ("Pin", "Pin Tab (Ctrl+D)") };
        type Act = fn(&Rc<Window>, &Rc<Tab>);
        let each: [(&str, &str, &str, Act, bool); 5] = [
            ("x-office-document-symbolic", "Reader", "Reading Mode (Ctrl+Shift+R)", |w, t| w.toggle_reader(t), page),
            ("view-conceal-symbolic", "Hide", "Hide Elements… (Ctrl+Shift+H)", |w, t| w.start_hiding(t), page),
            ("edit-find-symbolic", "Find", "Find on Page (Ctrl+F)", |w, _| w.open_find(), page),
            ("printer-symbolic", "Print", "Print… (Ctrl+P)", |w, t| w.print_page(t), page),
            ("view-pin-symbolic", pin.0, pin.1, |w, t| w.toggle_pin(t), true),
        ];
        for (icon, name, tip, act, ok) in each {
            let inside = gtk::Box::new(Orientation::Vertical, 3);
            inside.append(&gtk::Image::builder().icon_name(icon).pixel_size(16).build());
            let name = label(name, "card-action-label");
            name.set_xalign(0.5);
            inside.append(&name);
            let b = button(&inside, tip, "card-action");
            b.set_sensitive(ok);
            b.connect_clicked(self.act(act));
            line.append(&b);
        }
        all.append(&line);
    }
}
