//! Ctrl+F: a word looked for in the page in front.

use gtk::{gdk, glib, glib::clone, prelude::*, Align};
use std::rc::{Rc, Weak};
use webkit::prelude::*;

use crate::held::Held;
use crate::page::run;
use crate::window::Window;

const MOST: u32 = 1000; // matches counted

// WebKit marks every match yellow and the one you are at in the palest grey.
const HERE: &str = "(() => { const s = window.__seekHere = window.__seekHere || new CSSStyleSheet();
s.replaceSync('::selection{background:#ff9632 !important;color:#000 !important}');
document.adoptedStyleSheets = [...document.adoptedStyleSheets.filter((x) => x !== s), s]; })()";
const GONE: &str = "if (window.__seekHere) document.adoptedStyleSheets = document.adoptedStyleSheets.filter((x) => x !== window.__seekHere)";

pub struct FindBar {
    pub root: gtk::Box,
    pub entry: gtk::SearchEntry,
    count: gtk::Label,
    window: Held<Weak<Window>>,
}

impl FindBar {
    pub fn new() -> Rc<Self> {
        let root = gtk::Box::builder().spacing(4).halign(Align::End).valign(Align::Start).margin_top(10).margin_end(12).visible(false);
        let bar = Rc::new(Self {
            root: root.css_classes(["find-bar"]).build(),
            entry: gtk::SearchEntry::builder().width_request(220).build(),
            count: gtk::Label::builder().css_classes(["dim"]).build(),
            window: Held::default(),
        });
        bar.root.append(&bar.entry);
        bar.root.append(&bar.count);
        bar.entry.connect_search_changed(clone!(#[weak] bar, move |e| bar.find(&e.text())));
        bar.entry.connect_activate(clone!(#[weak] bar, move |_| bar.step(1)));
        bar.entry.connect_next_match(clone!(#[weak] bar, move |_| bar.step(1)));
        bar.entry.connect_previous_match(clone!(#[weak] bar, move |_| bar.step(-1)));
        bar.entry.connect_stop_search(clone!(#[weak] bar, move |_| bar.close()));
        let keys = gtk::EventControllerKey::builder().propagation_phase(gtk::PropagationPhase::Capture).build();
        keys.connect_key_pressed(clone!(#[weak] bar, #[upgrade_or] glib::Propagation::Proceed, move |_, key, _, held| match key {
            gdk::Key::Escape => {
                bar.close();
                glib::Propagation::Stop
            }
            gdk::Key::Return | gdk::Key::KP_Enter if held.contains(gdk::ModifierType::SHIFT_MASK) => {
                bar.step(-1);
                glib::Propagation::Stop
            }
            _ => glib::Propagation::Proceed,
        }));
        bar.entry.add_controller(keys);
        let buttons: [(&str, &str, fn(&FindBar)); 3] = [
            ("go-up-symbolic", "Previous (Ctrl+Shift+G)", |b| b.step(-1)),
            ("go-down-symbolic", "Next (Ctrl+G)", |b| b.step(1)),
            ("window-close-symbolic", "Close (Esc)", |b| b.close()),
        ];
        for (icon, tip, act) in buttons {
            let b = gtk::Button::builder().icon_name(icon).tooltip_text(tip).css_classes(["flat"]).build();
            b.connect_clicked(clone!(#[weak] bar, move |_| act(&bar)));
            bar.root.append(&b);
        }
        bar
    }

    pub fn belongs_to(&self, window: &Rc<Window>) {
        self.window.set(Rc::downgrade(window));
    }

    fn view(&self) -> Option<webkit::WebView> {
        self.window.get().upgrade()?.page_tab()?.view()
    }

    pub fn open(&self) {
        self.root.set_visible(true);
        self.entry.grab_focus();
        self.entry.select_region(0, -1);
    }

    pub fn close(&self) {
        if self.root.is_visible() {
            self.root.set_visible(false);
            if let Some(view) = self.view() {
                self.over(&view);
                view.grab_focus();
            }
        }
    }

    fn over(&self, view: &webkit::WebView) {
        if let Some(found) = view.find_controller() {
            found.search_finish();
        }
        run(view, GONE);
    }

    /// Another page is in front: the same word there.
    pub fn again(&self) {
        if self.root.is_visible() {
            self.find(&self.entry.text());
        }
    }

    fn find(&self, text: &str) {
        let Some(view) = self.view() else { return };
        if text.is_empty() {
            self.count.set_label("");
            return self.over(&view);
        }
        if let Some(found) = view.find_controller() {
            let how = (webkit::FindOptions::CASE_INSENSITIVE | webkit::FindOptions::WRAP_AROUND).bits();
            found.count_matches(text, how, MOST);
            found.search(text, how, MOST);
            run(&view, HERE);
        }
    }

    pub fn step(&self, by: i32) {
        if let Some(found) = self.view().and_then(|v| v.find_controller()) {
            if by > 0 { found.search_next() } else { found.search_previous() }
        }
    }

    pub fn counted(&self, n: u32) {
        self.count.set_label(&match n {
            0 => "No matches".into(),
            1 => "1 match".into(),
            n => format!("{n} matches"),
        });
    }
}
