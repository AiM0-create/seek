//! seek://history, and seek://closed: the pages you visited, and the tabs that
//! closed themselves.

use adw::prelude::*;
use gtk::{glib, glib::clone};
use seek_core::history::{bare, day_name};
use std::cell::{Cell, RefCell};
use std::rc::{Rc, Weak};

use crate::ask::sure;
use crate::menu::Menu;
use crate::pages::{Here, Page};
use crate::plate::{self, Line, Listed};
use crate::tab::now;

const AT_ONCE: usize = 150; // rows, before "Show more"

struct History {
    here: Here,
    list: Listed,
    limit: Cell<usize>,
    typed: RefCell<String>,
}

pub fn make(here: Here) -> Page {
    let page = Rc::new_cyclic(|page: &Weak<History>| {
        let clear = Menu::new();
        let since: [(&str, fn() -> Option<f64>); 3] =
            [("The last hour", || Some(now() - 3600.0)), ("Today", || Some(midnight())), ("Everything…", || None)];
        for (text, since) in since {
            let page = page.clone();
            clear.item(text, "", move || if let Some(page) = page.upgrade() { page.clear(since()) });
        }
        let menu = gtk::MenuButton::builder().label("Clear…").valign(gtk::Align::Center).popover(&clear.popover).build();
        if let Some(button) = menu.first_child() {
            button.add_css_class("plate-pill");
        }
        let fill = clone!(#[strong] page, move || if let Some(page) = page.upgrade() { page.fill() });
        let list = Listed::new("History", "Search your history", &[menu.upcast()], fill);
        History { here: here.clone(), list, limit: Cell::new(AT_ONCE), typed: RefCell::default() }
    });
    Page::new(&here, page.clone(), &page.list.scroller, &page.list.scroller, &page.list.find)
}

impl History {
    fn clear(self: &Rc<Self>, since: Option<f64>) {
        let page = self;
        let go = clone!(#[weak] page, move || {
            page.here.with(|w, _| w.app.history.borrow_mut().clear(since));
            page.fill();
        });
        if since.is_some() {
            return go();
        }
        let text = "Every page you've visited is forgotten, and the address field stops suggesting them. This can't be undone.";
        sure(&self.list.body, "Clear all history?", text, "Clear", go);
    }

    fn fill(self: &Rc<Self>) {
        let Some((w, _)) = self.here.both() else { return };
        let text = self.list.text();
        if *self.typed.borrow() != text {
            self.typed.replace(text.clone());
            self.limit.set(AT_ONCE);
        }
        let entries = w.app.history.borrow().entries(&text, Some(self.limit.get() + 1));
        plate::empty(&self.list.groups);
        if entries.is_empty() {
            return self.list.nothing(if text.is_empty() { "Pages you visit are listed here" } else { "Nothing matches" });
        }
        let icons = w.app.engine.session.website_data_manager().and_then(|m| m.favicon_database());
        let mut day: Option<(String, gtk::Box, Rc<RefCell<Vec<String>>>)> = None;
        for (url, title, last) in entries.iter().take(self.limit.get()) {
            let name = day_name(*last, now());
            if day.as_ref().is_none_or(|d| d.0 != name) {
                let urls = Rc::new(RefCell::new(vec![]));
                let forget = clone!(#[weak(rename_to = page)] self, #[strong] urls, move || page.forget(urls.borrow().clone()));
                let forget = plate::door("user-trash-symbolic", &format!("Forget these pages ({name})"), forget);
                let card = self.list.group(&name, Some(&forget));
                day = Some((name, card, urls));
            }
            if let Some((_, card, urls)) = &day {
                urls.borrow_mut().push(url.clone());
                card.append(&self.row(url, title, *last, urls, icons.as_ref()));
            }
        }
        if entries.len() > self.limit.get() {
            let more = plate::pill("Show more", clone!(#[weak(rename_to = page)] self, move || {
                page.limit.set(page.limit.get() + AT_ONCE * 2);
                page.later();
            }));
            more.set_halign(gtk::Align::Center);
            self.list.groups.append(&more);
        }
    }

    /// Filled again once the button that asked for it is done: it goes too.
    fn later(self: &Rc<Self>) {
        let page = self;
        glib::idle_add_local_once(clone!(#[weak] page, move || page.fill()));
    }

    fn forget(self: &Rc<Self>, urls: Vec<String>) {
        self.here.with(|w, _| w.app.history.borrow_mut().delete(&urls, true));
        self.later();
    }

    fn row(self: &Rc<Self>, url: &str, title: &str, last: f64, urls: &Rc<RefCell<Vec<String>>>, icons: Option<&webkit::FaviconDatabase>) -> gtk::Box {
        let holder = gtk::Box::builder().valign(gtk::Align::Center).build();
        let letter = plate::letter(url, title);
        holder.append(&letter);
        let row = gtk::Box::default();
        let line = Line::new(if title.is_empty() { bare(url) } else { title }, bare(url)).address().start(&holder).end(&clock(last));
        row.append(&self.here.link(&line, url));
        let x = clone!(#[weak(rename_to = page)] self, #[weak] row, #[strong] urls, #[to_owned] url, move || {
            page.here.with(|w, _| w.app.history.borrow_mut().delete(std::slice::from_ref(&url), true));
            urls.borrow_mut().retain(|u| *u != url);
            if urls.borrow().is_empty() {
                return page.later();
            }
            glib::idle_add_local_once(move || if let Some(card) = row.parent().and_downcast::<gtk::Box>() { card.remove(&row) });
        });
        let x = plate::door("window-close-symbolic", "Forget this page", x);
        x.set_margin_end(8);
        row.append(&x);
        // The site's icon, if it was kept on this computer. Nothing is fetched.
        if let Some(icons) = icons.filter(|_| url.starts_with("http")) {
            icons.favicon(url, None::<&gtk::gio::Cancellable>, clone!(#[weak] holder, #[weak] letter, move |found| {
                if let (Ok(picture), true) = (found, letter.parent().is_some()) {
                    holder.remove(&letter);
                    holder.append(&gtk::Image::builder().paintable(&picture).pixel_size(18).build());
                }
            }));
        }
        row
    }
}

fn clock(when: f64) -> gtk::Label {
    let time = glib::DateTime::from_unix_local(when as i64).and_then(|t| t.format("%H:%M"));
    plate::label(&time.unwrap_or_default(), "plate-time")
}

fn midnight() -> f64 {
    let today = glib::DateTime::now_local().and_then(|t| glib::DateTime::from_local(t.year(), t.month(), t.day_of_month(), 0, 0, 0.0));
    today.map_or_else(|_| now(), |t| t.to_unix() as f64)
}

// -- the tabs that closed themselves (Settings, Tabs) -----------------------------------

struct Closed {
    here: Here,
    list: Listed,
}

pub fn make_closed(here: Here) -> Page {
    let page = Rc::new_cyclic(|page: &Weak<Closed>| {
        let clear = clone!(#[strong] page, move || {
            let Some(page) = page.upgrade() else { return };
            sure(&page.list.body, "Forget these tabs?", "This can't be undone.", "Clear", clone!(#[weak] page, move || {
                page.here.with(|w, _| w.app.set_archive(vec![]));
                page.fill();
            }));
        });
        let fill = clone!(#[strong] page, move || if let Some(page) = page.upgrade() { page.fill() });
        let list = Listed::new("Closed Tabs", "Search the tabs Seek closed", &[plate::pill("Clear…", clear).upcast()], fill);
        Closed { here: here.clone(), list }
    });
    Page::new(&here, page.clone(), &page.list.scroller, &page.list.scroller, &page.list.find)
}

impl Closed {
    fn fill(&self) {
        let Some(app) = self.here.app() else { return };
        plate::empty(&self.list.groups);
        let mut day: Option<(String, gtk::Box)> = None;
        for item in app.archive().into_iter().filter(|r| self.list.wants(&format!("{} {}", r.1, r.0))) {
            let (url, title, when) = item.clone();
            let name = day_name(when, now());
            if day.as_ref().is_none_or(|d| d.0 != name) {
                day = Some((name.clone(), self.list.group(&name, None)));
            }
            let line = Line::new(if title.is_empty() { bare(&url) } else { &title }, bare(&url)).address().end(&clock(when));
            let here = self.here.clone();
            let b = plate::pressed(&line, move || {
                let item = item.clone();
                here.soon(move |w, tab| {
                    w.app.set_archive(w.app.archive().into_iter().filter(|r| *r != item).collect());
                    w.open_beside(&item.0, tab, true);
                });
            });
            b.set_tooltip_text(Some("Open it again"));
            if let Some((_, card)) = &day {
                card.append(&b);
            }
        }
        if day.is_none() {
            let none = "Tabs that close themselves are kept here for 30 days. Settings, Tabs, says when they do.";
            self.list.nothing(if self.list.text().is_empty() { none } else { "Nothing matches" });
        }
    }
}
