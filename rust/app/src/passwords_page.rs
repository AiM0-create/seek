//! seek://passwords: every account kept, by site. A password is read from the keyring
//! only when it's shown or copied.

use adw::prelude::*;
use gtk::{gio, glib, glib::clone, Align};
use seek_core::address;
use seek_core::passwords::{from_csv, place, Kept};
use serde_json::json;
use std::cell::RefCell;
use std::rc::{Rc, Weak};

use crate::actions::later;
use crate::ask::sure;
use crate::engine::base_domain;
use crate::pages::{Here, Page};
use crate::passwords::{Count, Passwords};
use crate::plate::{self, came, grouped, Line, Listed};
use crate::timer::Timer;

const SHOWN_MS: u64 = 15_000;
const DOTS: &str = "••••••••••"; // always ten: its length is nobody's business
const LISTED: usize = 300; // rows at once; the search finds the rest
const FILE_MOST: i64 = 16 << 20;

struct List {
    here: Here,
    list: Listed,
    passwords: Rc<Passwords>,
    /// Those that can be read now, and when that ends.
    shown: RefCell<Vec<(gtk::Label, gtk::Button, Timer)>>,
}

pub fn make(here: Here) -> Page {
    let passwords = here.app().expect("a page is in a window").passwords();
    let page = Rc::new_cyclic(|page: &Weak<List>| {
        let act = |act: fn(&Rc<List>)| clone!(#[strong] page, move || if let Some(page) = page.upgrade() { act(&page) });
        let add = gtk::MenuButton::builder().label("Add").valign(Align::Center).build();
        if let Some(inside) = add.first_child() {
            inside.add_css_class("plate-pill");
        }
        let pop = gtk::Popover::new();
        add.set_popover(Some(&pop));
        add.set_create_popup_func(clone!(#[strong] page, #[weak] pop, move |_| if let Some(page) = page.upgrade() { page.adding(&pop) }));
        let ends = [add.upcast(), plate::pill("Import…", act(|p| p.choose())).upcast()];
        List {
            here: here.clone(),
            list: Listed::new("Passwords", "Search your passwords", &ends, act(|p| p.fill(false))),
            passwords: passwords.clone(),
            shown: RefCell::default(),
        }
    });
    page.list.scroller.connect_unmap(clone!(#[weak] page, move |_| page.hide_all()));
    passwords.store.watchers.add(clone!(#[weak] page, #[upgrade_or] false, move |_| {
        later(clone!(#[weak] page, move || page.fill(false)));
        true
    }));
    Page::new(&here, page.clone(), &page.list.scroller, &page.list.scroller, &page.list.find)
}

impl List {
    fn fill(self: &Rc<Self>, unlock: bool) {
        if !self.list.scroller.is_mapped() {
            return;
        }
        let page = self.clone();
        glib::spawn_future_local(async move {
            let rows = page.passwords.store.list(unlock).await;
            page.hide_all();
            page.list.refill(|| page.listed(rows));
        });
    }

    fn listed(self: &Rc<Self>, mut rows: Vec<Kept>) {
        rows.retain(|r| self.list.wants(&format!("{} {}", r.host, r.user)));
        rows.sort_by_cached_key(|r| (base_domain(&r.host), r.host.clone(), r.user.to_lowercase()));
        let (page, locked, looking) = (self, self.passwords.store.locked.get(), !self.list.text().is_empty());
        if locked {
            let unlock = plate::main_pill("Unlock", clone!(#[weak] page, move || page.fill(true)));
            self.list.group("Locked", None).append(&Line::new("The keyring is locked", "It asks for its own password").end(&unlock).row);
        }
        if !rows.is_empty() {
            let said = format!("{} password{}, in the desktop's keyring", grouped(rows.len()), if rows.len() == 1 { "" } else { "s" });
            self.list.groups.append(&plate::label(&said, "plate-detail"));
        } else if !locked {
            self.list.nothing(if looking { "Nothing matches" } else { "Sign in somewhere and Seek offers to keep the password" });
        }
        let mut last: Option<(String, gtk::Box)> = None;
        for r in rows.iter().take(LISTED) {
            let site = base_domain(&r.host);
            let card = match last.take().filter(|l| l.0 == site) {
                Some((_, card)) => card,
                None => self.list.group(&site, None),
            };
            card.append(&self.row(r));
            last = Some((site, card));
        }
        if rows.len() > LISTED {
            let rest = plate::label("Search to find the rest", "plate-nothing");
            rest.set_halign(Align::Center);
            self.list.groups.append(&rest);
        }
        let never = self.never();
        if !never.is_empty() && !looking {
            let card = self.list.group("Never asked about", None);
            for host in never {
                let again = clone!(#[weak] page, #[strong] host, move || page.ask_again(&host));
                card.append(&Line::new(&host, "").end(&plate::door("window-close-symbolic", "Ask again", again)).row);
            }
        }
    }

    fn row(self: &Rc<Self>, r: &Kept) -> gtk::Box {
        let secret = plate::label(DOTS, "plate-secret");
        secret.set_max_width_chars(28);
        let page = self;
        let show = plate::door("view-reveal-symbolic", "Show for 15 seconds", || {});
        show.connect_clicked(clone!(#[weak] page, #[weak] secret, #[strong] r, move |b| page.show(&r, &secret, b)));
        let copy = plate::door("edit-copy-symbolic", "Copy password", clone!(#[weak] page, #[strong] r, move || {
            page.read(&r, |page, password| page.here.with(|w, _| {
                w.win.clipboard().set_text(&password);
                w.toast("Password copied");
            }));
        }));
        let delete = plate::door("user-trash-symbolic", "Delete", clone!(#[weak] page, #[strong] r, move || page.delete(&r)));
        let place = format!("{}{}", r.host, if r.scheme == "http" { " · not encrypted (http)" } else { "" });
        let line = Line::new(if r.user.is_empty() { "No username" } else { &r.user }, &place);
        line.start(&plate::letter(&format!("https://{}/", r.host), &r.host)).end(&secret).end(&show).end(&copy).end(&delete).row
    }

    // -- one of them -------------------------------------------------------------------

    fn read(self: &Rc<Self>, r: &Kept, act: impl FnOnce(&Rc<Self>, String) + 'static) {
        let (page, r) = (self.clone(), r.clone());
        glib::spawn_future_local(async move {
            match page.passwords.store.secret(&r).await {
                Some(password) => act(&page, password),
                None => page.here.with(|w, _| w.toast("The keyring didn't give it")),
            }
        });
    }

    fn is_shown(&self, secret: &gtk::Label) -> bool {
        self.shown.borrow().iter().any(|s| s.0 == *secret)
    }

    fn show(self: &Rc<Self>, r: &Kept, secret: &gtk::Label, show: &gtk::Button) {
        if self.is_shown(secret) {
            return self.hide(secret);
        }
        let (secret, show) = (secret.clone(), show.clone());
        self.read(r, move |page, password| {
            if secret.root().is_none() || page.is_shown(&secret) {
                return;
            }
            secret.set_label(&password);
            show.set_icon_name("view-conceal-symbolic");
            let timer = Timer::default();
            timer.start(SHOWN_MS, clone!(#[weak] page, #[weak] secret, move || page.hide(&secret)));
            page.shown.borrow_mut().push((secret, show, timer));
        });
    }

    fn hide(&self, secret: &gtk::Label) {
        self.shown.borrow_mut().retain(|(s, show, _)| {
            if s == secret {
                s.set_label(DOTS);
                show.set_icon_name("view-reveal-symbolic");
            }
            s != secret
        });
    }

    fn hide_all(&self) {
        for (secret, show, _) in self.shown.take() {
            secret.set_label(DOTS);
            show.set_icon_name("view-reveal-symbolic");
        }
    }

    fn delete(&self, r: &Kept) {
        let text = format!("{} on {}. This can't be undone.", if r.user.is_empty() { "The account" } else { &r.user }, r.host);
        let (passwords, r) = (self.passwords.clone(), r.clone());
        let go = move || drop(glib::spawn_future_local(async move { passwords.store.forget(&r).await }));
        self.here.with(|w, _| sure(&w.win, "Delete this password?", &text, "Delete", go));
    }

    fn never(&self) -> Vec<String> {
        let kept = self.here.app().map(|a| a.settings.borrow().values["passwords_never"].clone());
        kept.and_then(|k| serde_json::from_value(k).ok()).unwrap_or_default()
    }

    fn ask_again(self: &Rc<Self>, host: &str) {
        let mut all = self.never();
        all.retain(|h| h != host);
        if let Some(app) = self.here.app() {
            app.set("passwords_never", json!(all));
        }
        let page = self;
        later(clone!(#[weak] page, move || page.fill(false)));
    }

    // -- more of them --------------------------------------------------------------------

    fn adding(self: &Rc<Self>, pop: &gtk::Popover) {
        let all = plate::vbox("plate-edit", 8);
        let site = gtk::Entry::builder().placeholder_text("Website").width_chars(30).build();
        let user = gtk::Entry::builder().placeholder_text("Username or email").build();
        let password = gtk::PasswordEntry::builder().placeholder_text("Password").show_peek_icon(true).build();
        all.append(&site);
        all.append(&user);
        all.append(&password);
        let page = self;
        let save = clone!(#[weak] page, #[weak] pop, #[weak] site, #[weak] user, #[weak] password, move || {
            let found = address::parse(&site.text()).and_then(|a| place(&a));
            let mark = |w: &gtk::Widget, ok: bool| if ok { w.remove_css_class("error") } else { w.add_css_class("error") };
            mark(site.upcast_ref(), found.is_some());
            mark(password.upcast_ref(), !password.text().is_empty());
            let Some((host, scheme)) = found.filter(|_| !password.text().is_empty()) else { return };
            let (user, word) = (user.text().trim().to_string(), password.text());
            glib::spawn_future_local(async move {
                let ok = page.passwords.store.save(&host, &user, &scheme, &word, true).await;
                page.here.with(|w, _| w.toast(if ok { "Saved in your keyring" } else { "The keyring refused it" }));
            });
            pop.popdown();
        });
        site.connect_activate(clone!(#[strong] save, move |_| save()));
        user.connect_activate(clone!(#[strong] save, move |_| save()));
        password.connect_activate(clone!(#[strong] save, move |_| save()));
        let done = plate::main_pill("Save", save);
        done.set_halign(Align::End);
        all.append(&done);
        pop.set_child(Some(&all));
    }

    fn choose(self: &Rc<Self>) {
        let (page, dialog) = (self, gtk::FileDialog::builder().title("Passwords file (CSV)").build());
        self.here.with(|w, _| dialog.open(Some(&w.win), None::<&gio::Cancellable>, clone!(#[weak] page, move |file| {
            let Ok(file) = file else { return };
            let none = None::<&gio::Cancellable>;
            let size = file.query_info("standard::size", gio::FileQueryInfoFlags::NONE, none).map(|i| i.size());
            if size.is_ok_and(|s| s > FILE_MOST) {
                return page.here.with(|w, _| w.toast("That file is too big to be passwords"));
            }
            if let Ok((data, _)) = file.load_contents(none) {
                page.bring(&String::from_utf8_lossy(&data));
            }
        })));
    }

    /// The CSV another browser or password manager exports.
    fn bring(self: &Rc<Self>, text: &str) {
        let Some((found, _)) = from_csv(text).filter(|f| !f.0.is_empty()) else {
            return self.here.with(|w, _| w.toast("There are no passwords in that file"));
        };
        let page = self.clone();
        glib::spawn_future_local(async move {
            let said = told(&page.passwords.store.save_many(found).await, "refused");
            page.here.with(|w, _| w.toast(&format!("{said}. Delete the file: it isn't protected")));
        });
    }
}

/// What an import of passwords did, in words.
pub fn told(count: &Count, refused: &str) -> String {
    let mut said = came(count.new, count.had, "password");
    for (n, what) in [(count.updated, "updated"), (count.refused, refused)] {
        if n > 0 {
            said += &format!(", {} {what}", grouped(n));
        }
    }
    said
}
