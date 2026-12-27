//! What a sign-in shows in the window: the accounts under its box, and the offer to
//! keep a password. Neither takes the caret from the page.

use gtk::{gdk, glib, glib::clone, graphene, prelude::*, Align, Orientation};
use seek_core::passwords::Kept;
use std::cell::{Cell, RefCell};
use std::rc::{Rc, Weak};
use std::time::{Duration, Instant};
use webkit::prelude::WebViewExt;

use crate::actions::later;
use crate::engine::base_domain;
use crate::held::Held;
use crate::page::run;
use crate::passwords::Passwords;
use crate::plate;
use crate::tab::Tab;
use crate::timer::Timer;
use crate::window::Window;

const SHOWN: Duration = Duration::from_millis(500); // a list that has only just appeared takes no click meant for the page
const GOING_MS: u64 = 150; // a click on the list may move the caret first
const OFFER_MS: u64 = 60_000; // a password isn't held for longer, waiting for an answer
const MOST: usize = 6;

type Same = (u64, String, Vec<Kept>, bool, bool, bool);

#[derive(Default)]
pub struct SignIn {
    window: Held<Weak<Window>>,
    pop: Held<Option<gtk::Popover>>,
    same: RefCell<Option<Same>>,
    tab: Held<Option<Rc<Tab>>>,
    rows: Held<Vec<(gtk::Button, Rc<dyn Fn()>)>>,
    at: Cell<Option<usize>>,
    url: Held<String>,
    since: Cell<Option<Instant>>,
    going: Timer,
    /// The offer.
    card: Held<Option<gtk::Box>>,
    offered: Timer,
}

impl SignIn {
    pub fn new() -> Rc<Self> {
        Rc::new(Self::default())
    }

    pub fn belongs_to(self: &Rc<Self>, w: &Rc<Window>) {
        self.window.set(Rc::downgrade(w));
        let own = self;
        w.win.connect_focus_widget_notify(clone!(#[weak] own, move |win| {
            let view = own.tab.get().map(|t| t.view().map(|v| v.upcast::<gtk::Widget>()));
            if view.is_some_and(|v| gtk::prelude::GtkWindowExt::focus(win) != v) {
                own.close();
            }
        }));
    }

    fn passwords(&self) -> Option<Rc<Passwords>> {
        Some(self.window.get().upgrade()?.app.passwords())
    }

    // -- the accounts ----------------------------------------------------------------

    /// Show `accounts` under the box at `rect` (the page's own pixels); with `fresh`,
    /// a new password for it too.
    pub fn hang(self: &Rc<Self>, tab: &Rc<Tab>, rect: [f64; 4], accounts: Vec<Kept>, name_only: bool, locked: bool, fresh: bool) {
        let (Some(w), Some(view), Some(passwords)) = (self.window.get().upgrade(), tab.view(), self.passwords()) else { return };
        if !view.is_mapped() || gtk::prelude::GtkWindowExt::focus(&w.win).as_ref() != Some(view.upcast_ref()) {
            return;
        }
        self.going.stop();
        let [x, y, width, height] = rect.map(|n| (n * view.zoom_level()) as f32);
        let Some(at) = view.compute_point(&w.card, &graphene::Point::new(x, y)) else { return };
        let spot = gdk::Rectangle::new(at.x() as i32, at.y() as i32, (width as i32).max(1), (height as i32).max(1));
        let url = tab.forms.url.get();
        let same = Some((tab.id, url.clone(), accounts.clone(), name_only, locked, fresh));
        if let Some(pop) = self.pop.get().filter(|_| *self.same.borrow() == same) {
            return pop.set_pointing_to(Some(&spot)); // it scrolled
        }
        self.close();
        self.same.replace(same);
        self.tab.set(Some(tab.clone()));
        self.url.set(url.clone());
        let all = plate::vbox("menu-box", 0);
        for kept in accounts.into_iter().take(MOST) {
            let name = if kept.user.is_empty() { "No username" } else { &kept.user }.to_string();
            let host = kept.host.clone();
            self.row(&all, &name, &host, clone!(#[strong] passwords, #[weak] tab, #[strong] url, move || passwords.fill(&tab, &url, kept.clone(), name_only)));
        }
        if fresh {
            let act = clone!(#[strong] passwords, #[weak] tab, #[strong] url, move || passwords.suggest(&tab, &url));
            self.row(&all, "Use a strong password", "Seek makes it and keeps it in your keyring", act);
        }
        if locked {
            self.row(&all, "Unlock your passwords", "The keyring asks for its own password", clone!(#[weak] tab, move || {
                let passwords = passwords.clone();
                glib::spawn_future_local(async move {
                    passwords.store.list(true).await;
                    if let Some(view) = tab.view() {
                        run(&view, "window.__seekForms && window.__seekForms.look()");
                    }
                });
            }));
        }
        let pop = gtk::Popover::builder().autohide(false).has_arrow(false).can_focus(false).position(gtk::PositionType::Bottom);
        let pop = pop.halign(Align::Start).child(&all).css_classes(["accounts"]).width_request((width as i32).clamp(220, 360)).build();
        pop.set_offset(0, 4);
        pop.set_parent(&w.card);
        pop.set_pointing_to(Some(&spot));
        self.pop.set(Some(pop.clone()));
        self.since.set(Some(Instant::now()));
        pop.popup();
    }

    fn row(self: &Rc<Self>, all: &gtk::Box, title: &str, detail: &str, act: impl Fn() + 'static) {
        let words = plate::vbox("", 1);
        words.append(&plate::label(title, "account-name"));
        words.append(&plate::label(detail, "dim"));
        let b = gtk::Button::builder().child(&words).can_focus(false).focus_on_click(false).css_classes(["flat", "menu-item"]).build();
        let (own, i) = (self, self.rows.get().len());
        b.connect_clicked(clone!(#[weak] own, move |_| own.pick(i)));
        self.rows.update(|rows| rows.push((b.clone(), Rc::new(act))));
        all.append(&b);
    }

    fn pick(&self, i: usize) {
        let Some(tab) = self.tab.get().filter(|_| self.since.get().is_some_and(|s| s.elapsed() >= SHOWN)) else { return };
        let (Some((_, act)), url) = (self.rows.get().get(i).cloned(), self.url.get()) else { return };
        self.close();
        if tab.forms.url.get() == url {
            act();
        }
    }

    /// The arrows, Return and Escape, while the list is up.
    fn key(&self, key: gdk::Key) -> bool {
        use gdk::Key as K;
        let rows = self.rows.get();
        match key {
            K::Escape => {
                if let Some(view) = self.tab.get().and_then(|t| t.view()) {
                    run(&view, "window.__seekForms && window.__seekForms.away()");
                }
                self.close();
            }
            K::Down | K::Up if !rows.is_empty() => {
                let n = rows.len();
                let at = match (self.at.get(), key) {
                    (None, K::Down) => 0,
                    (None, _) => n - 1,
                    (Some(i), K::Down) => (i + 1) % n,
                    (Some(i), _) => (i + n - 1) % n,
                };
                self.at.set(Some(at));
                for (i, (b, _)) in rows.iter().enumerate() {
                    if i == at { b.add_css_class("chosen") } else { b.remove_css_class("chosen") }
                }
            }
            K::Return | K::KP_Enter => match self.at.get() {
                Some(i) => self.pick(i),
                None => return false,
            },
            _ => return false,
        }
        true
    }

    /// Put it away if it is that tab's; `soon`: unless it is wanted again at once.
    pub fn close_for(self: &Rc<Self>, tab: &Rc<Tab>, soon: bool) {
        Passwords::no_caret(tab);
        if !self.tab.get().is_some_and(|t| Rc::ptr_eq(&t, tab)) {
            return;
        }
        if !soon {
            self.close();
        } else if !self.going.is_running() {
            let own = self;
            self.going.start(GOING_MS, clone!(#[weak] own, move || own.close()));
        }
    }

    /// Put the list away.
    pub fn close(&self) {
        self.going.stop();
        self.tab.set(None);
        self.rows.take();
        self.at.set(None);
        self.same.replace(None);
        if let Some(pop) = self.pop.take() {
            pop.popdown();
            later(move || {
                // After the click that asked.
                pop.set_child(None::<&gtk::Widget>);
                pop.unparent();
            });
        }
    }

    // -- the offer ------------------------------------------------------------------

    pub fn offer(self: &Rc<Self>, host: &str, user: &str, scheme: &str, password: &str, changed: bool) {
        let (Some(w), Some(passwords)) = (self.window.get().upgrade(), self.passwords()) else { return };
        self.drop_offer();
        plate::load_css();
        let card = gtk::Box::builder().orientation(Orientation::Vertical).spacing(10).halign(Align::End).valign(Align::Start);
        let card = card.margin_top(10).margin_end(12).css_classes(["find-bar", "save-offer"]).build();
        let name = base_domain(host);
        let title = if changed { format!("Update the password for {name}?") } else { format!("Save the password for {name}?") };
        for (text, css) in [(title.as_str(), "account-name"), (if user.is_empty() { "No username" } else { user }, "dim")] {
            let words = plate::label(text, css);
            words.set_max_width_chars(44);
            card.append(&words);
        }
        let buttons = gtk::Box::new(Orientation::Horizontal, 6);
        let own = self;
        let button = |text: &str, act: Box<dyn Fn()>| {
            let b = plate::pill(text, clone!(#[weak] own, move || {
                own.drop_offer();
                act();
            }));
            b.set_focus_on_click(false);
            buttons.append(&b);
            b
        };
        let kept = [host, user, scheme, password].map(String::from);
        let save = button(if changed { "Update" } else { "Save" }, Box::new(clone!(#[strong] passwords, #[weak] w, move || {
            let (passwords, [host, user, scheme, password]) = (passwords.clone(), kept.clone());
            glib::spawn_future_local(async move {
                let ok = passwords.store.save(&host, &user, &scheme, &password, true).await;
                w.toast(if ok { "Saved in your keyring" } else { "The keyring refused it" });
            });
        })));
        save.add_css_class("main");
        button("Not Now", Box::new(|| {}));
        let host = host.to_string();
        button("Never for This Site", Box::new(move || passwords.never(&host)));
        card.append(&buttons);
        w.card.add_overlay(&card);
        self.card.set(Some(card));
        self.offered.start(OFFER_MS, clone!(#[weak] own, move || own.drop_offer()));
    }

    pub fn drop_offer(&self) {
        self.offered.stop();
        let w = self.window.get().upgrade();
        if let (Some(card), Some(w)) = (self.card.take(), w) {
            later(move || if card.parent().is_some() { w.card.remove_overlay(&card) });
        }
    }
}

impl Window {
    pub fn signin_key(&self, key: gdk::Key, held: gdk::ModifierType) -> bool {
        let signin = &self.extras.signin;
        signin.pop.get().is_some() && held.is_empty() && signin.key(key)
    }
}
