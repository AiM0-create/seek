//! The parts Seek's own pages are built from, with Search's measurements
//! (plate.css has the rest): cards of lines, pills, a stepper, a search field.

use adw::prelude::*;
use gtk::{gdk, glib, glib::clone, pango, Align, Orientation};
use std::cell::Cell;
use std::rc::Rc;

use crate::engine;

const FIND_MS: u32 = 120; // after typing stops

/// The pages' style sheet, read when the first of them opens.
pub fn load_css() {
    thread_local!(static READ: Cell<bool> = const { Cell::new(false) });
    if let Some(display) = gdk::Display::default().filter(|_| !READ.replace(true)) {
        let css = gtk::CssProvider::new();
        css.load_from_string(include_str!("../../../seek/plate.css"));
        gtk::style_context_add_provider_for_display(&display, &css, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION);
    }
}

pub fn label(text: &str, css: &str) -> gtk::Label {
    gtk::Label::builder().label(text).xalign(0.0).css_classes([css]).ellipsize(pango::EllipsizeMode::End).build()
}

/// One that goes on in the next line.
pub fn words(text: &str, css: &str) -> gtk::Label {
    gtk::Label::builder().label(text).xalign(0.0).css_classes([css]).wrap(true).wrap_mode(pango::WrapMode::WordChar).build()
}

pub fn vbox(css: &str, spacing: i32) -> gtk::Box {
    let all = gtk::Box::new(Orientation::Vertical, spacing);
    if !css.is_empty() {
        all.add_css_class(css);
    }
    all
}

pub fn empty(all: &gtk::Box) {
    while let Some(child) = all.first_child() {
        all.remove(&child);
    }
}

pub fn pill(text: &str, act: impl Fn() + 'static) -> gtk::Button {
    let b = gtk::Button::builder().label(text).valign(Align::Center).css_classes(["plate-pill"]).build();
    b.connect_clicked(move |_| act());
    b
}

pub fn main_pill(text: &str, act: impl Fn() + 'static) -> gtk::Button {
    let b = pill(text, act);
    b.add_css_class("main");
    b
}

pub fn door(icon: &str, tip: &str, act: impl Fn() + 'static) -> gtk::Button {
    let b = gtk::Button::builder().icon_name(icon).tooltip_text(tip).valign(Align::Center).css_classes(["plate-door"]).build();
    b.connect_clicked(move |_| act());
    b
}

pub fn switch(on: bool, act: impl Fn(bool) + 'static) -> gtk::Switch {
    let s = gtk::Switch::builder().active(on).valign(Align::Center).build();
    s.connect_active_notify(move |s| act(s.is_active()));
    s
}

/// `options` are their words, `chosen` and what `act` is told their places.
pub fn segmented(options: &[&str], chosen: usize, act: impl Fn(usize) + 'static) -> adw::ToggleGroup {
    let g = adw::ToggleGroup::builder().valign(Align::Center).homogeneous(true).can_shrink(false).build();
    for text in options {
        g.add(adw::Toggle::builder().label(*text).build());
    }
    g.set_active(chosen as u32);
    g.connect_active_notify(move |g| act(g.active() as usize));
    g
}

pub fn dropdown(options: &[&str], chosen: usize, act: impl Fn(usize) + 'static) -> gtk::DropDown {
    let d = gtk::DropDown::from_strings(options);
    d.set_valign(Align::Center);
    d.set_selected(chosen as u32);
    d.connect_selected_notify(move |d| act(d.selected() as usize));
    d
}

/// − value +, through `values`; a click on the value goes back to `default`.
pub fn steps(values: &'static [i64], chosen: i64, default: i64, text: fn(i64) -> String, act: impl Fn(i64) + 'static) -> gtk::Box {
    let all = gtk::Box::builder().valign(Align::Center).css_classes(["plate-steps"]).build();
    let at = Rc::new(Cell::new((0..values.len()).min_by_key(|i| (values[*i] - chosen).abs()).unwrap_or(0)));
    let (less, middle, more) = (gtk::Button::with_label("−"), gtk::Button::with_label(&text(chosen)), gtk::Button::with_label("+"));
    less.set_tooltip_text(Some("Less"));
    more.set_tooltip_text(Some("More"));
    middle.set_tooltip_text(Some(&format!("Back to {}", text(default))));
    middle.add_css_class("value");
    let ends = clone!(#[weak] less, #[weak] more, move |i: usize| {
        less.set_sensitive(i > 0);
        more.set_sensitive(i + 1 < values.len());
    });
    ends(at.get());
    let act = Rc::new(act);
    let home = values.iter().position(|v| *v == default);
    let go = |to: fn(usize) -> usize, home: Option<usize>| {
        let (at, act, ends) = (at.clone(), act.clone(), ends.clone());
        clone!(#[weak] middle, move |_: &gtk::Button| {
            let i = home.unwrap_or_else(|| to(at.get())).min(values.len() - 1);
            at.set(i);
            middle.set_label(&text(values[i]));
            ends(i);
            act(values[i]);
        })
    };
    less.connect_clicked(go(|i| i.saturating_sub(1), None));
    more.connect_clicked(go(|i| i + 1, None));
    middle.connect_clicked(go(|i| i, home));
    for b in [&less, &middle, &more] {
        all.append(b);
    }
    all
}

/// A field for a name of at most so many letters.
pub fn name_entry(text: &str, most: usize) -> gtk::Entry {
    gtk::Entry::builder().text(text).max_length(most as i32).placeholder_text("Name").build()
}

/// A question with something to fill in. done() with what is in `entry`, trimmed,
/// once it is agreed to; Return agrees.
pub fn form(
    parent: &impl IsA<gtk::Widget>, title: &str, text: &str, content: &impl IsA<gtk::Widget>, yes: &str, entry: Option<&gtk::Entry>,
    done: impl FnOnce(String) + 'static,
) -> adw::AlertDialog {
    let d = adw::AlertDialog::new(Some(title), Some(text).filter(|t| !t.is_empty()));
    d.set_extra_child(Some(content));
    d.add_responses(&[("cancel", "Cancel"), ("yes", yes)]);
    d.set_response_appearance("yes", adw::ResponseAppearance::Suggested);
    d.set_default_response(Some("yes"));
    d.set_close_response("cancel");
    let entry = entry.cloned();
    if let Some(e) = &entry {
        e.set_activates_default(true);
    }
    let field = entry.clone();
    d.clone().choose(Some(parent), None::<&gtk::gio::Cancellable>, move |said| if said == "yes" {
        done(field.map(|e| e.text().trim().to_string()).unwrap_or_default());
    });
    if let Some(e) = entry {
        e.grab_focus();
    }
    d
}

/// What an import says it brought.
pub fn came(new: usize, had: usize, what: &str) -> String {
    let there = if had > 0 { format!(", {} already here", grouped(had)) } else { String::new() };
    format!("{} new {what}{}{there}", grouped(new), if new == 1 { "" } else { "s" })
}

/// 12,345
pub fn grouped(n: usize) -> String {
    let digits = n.to_string();
    let mut out = String::new();
    for (i, c) in digits.chars().enumerate() {
        if i > 0 && (digits.len() - i) % 3 == 0 {
            out.push(',');
        }
        out.push(c);
    }
    out
}

/// A row of a card: a title, a quieter line under it, what goes at its end.
#[derive(Clone)]
pub struct Line {
    pub row: gtk::Box,
    pub words: gtk::Box,
    pub detail: gtk::Label,
}

impl Line {
    pub fn new(title: &str, detail: &str) -> Self {
        let row = gtk::Box::builder().spacing(12).css_classes(["plate-line"]).build();
        let all = vbox("", 1);
        all.set_hexpand(true);
        all.set_valign(Align::Center);
        let (title, small) = (label(title, "plate-title"), words(detail, "plate-detail"));
        small.set_lines(3);
        small.set_ellipsize(pango::EllipsizeMode::End);
        small.set_visible(!detail.is_empty());
        all.append(&title);
        all.append(&small);
        row.append(&all);
        Self { row, words: all, detail: small }
    }

    pub fn start(self, w: &impl IsA<gtk::Widget>) -> Self {
        self.row.prepend(w);
        self
    }

    pub fn end(self, w: &impl IsA<gtk::Widget>) -> Self {
        self.row.append(w);
        self
    }

    /// An address: the end of it matters as much as its beginning.
    pub fn address(self) -> Self {
        self.detail.set_wrap(false);
        self.detail.set_ellipsize(pango::EllipsizeMode::Middle);
        self
    }
}

/// A row that does something when it's pressed.
pub fn pressed(line: &Line, act: impl Fn() + 'static) -> gtk::Button {
    let b = gtk::Button::builder().child(&line.row).hexpand(true).css_classes(["plate-row"]).build();
    b.connect_clicked(move |_| act());
    b
}

/// A search field; act() once typing has stopped.
pub fn hunt(hint: &str, act: impl Fn() + 'static) -> gtk::SearchEntry {
    let e = gtk::SearchEntry::builder().placeholder_text(hint).search_delay(FIND_MS).css_classes(["plate-hunt"]).build();
    e.connect_search_changed(move |_| act());
    e.connect_stop_search(|e| e.set_text(""));
    e
}

pub fn letter(url: &str, title: &str) -> gtk::Label {
    let text = engine::letter(url, title).unwrap_or("·".into());
    gtk::Label::builder().label(text).valign(Align::Center).css_classes(["plate-letter"]).build()
}

/// A centred column that scrolls.
pub fn column(child: &impl IsA<gtk::Widget>, width: i32) -> gtk::ScrolledWindow {
    let clamp = adw::Clamp::builder().maximum_size(width).tightening_threshold(width).child(child).build();
    gtk::ScrolledWindow::builder().hscrollbar_policy(gtk::PolicyType::Never).hexpand(true).vexpand(true).child(&clamp).build()
}

/// A heading with something at its end, a search field, and groups.
pub struct Listed {
    pub body: gtk::Box,
    pub find: gtk::SearchEntry,
    pub groups: gtk::Box,
    pub scroller: gtk::ScrolledWindow,
}

impl Listed {
    /// `fill` when it's shown, and when what is looked for changes.
    pub fn new(title: &str, hint: &str, ends: &[gtk::Widget], fill: impl Fn() + Clone + 'static) -> Self {
        let body = vbox("plate-column", 18);
        let head = gtk::Box::new(Orientation::Horizontal, 8);
        let name = label(title, "plate-heading");
        name.set_hexpand(true);
        head.append(&name);
        ends.iter().for_each(|e| head.append(e));
        body.append(&head);
        let find = hunt(hint, fill.clone());
        body.append(&find);
        let groups = vbox("", 18);
        body.append(&groups);
        let scroller = column(&body, 640);
        scroller.connect_map(move |_| fill());
        Self { body, find, groups, scroller }
    }

    pub fn group(&self, name: &str, end: Option<&gtk::Button>) -> gtk::Box {
        let (all, card) = (vbox("", 6), vbox("plate-card", 0));
        let head = gtk::Box::default();
        let name = label(name, "plate-group");
        name.set_hexpand(true);
        head.append(&name);
        end.iter().for_each(|e| head.append(*e));
        card.set_overflow(gtk::Overflow::Hidden);
        all.append(&head);
        all.append(&card);
        self.groups.append(&all);
        card
    }

    pub fn nothing(&self, text: &str) {
        let said = words(text, "plate-nothing");
        said.set_halign(Align::Center);
        said.set_justify(gtk::Justification::Center);
        self.groups.append(&said);
    }

    pub fn text(&self) -> String {
        self.find.text().trim().to_string()
    }

    /// Whether every word looked for is in it.
    pub fn wants(&self, text: &str) -> bool {
        let text = text.to_lowercase();
        self.find.text().to_lowercase().split_whitespace().all(|w| text.contains(w))
    }

    /// Filled from nothing, and back to where it was scrolled.
    pub fn refill(&self, fill: impl FnOnce()) {
        let at = self.scroller.vadjustment();
        let was = at.value();
        empty(&self.groups);
        fill();
        glib::idle_add_local_once(move || at.set_value(was));
    }
}
