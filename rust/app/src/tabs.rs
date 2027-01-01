//! What a window does with its tabs: opened, shown, left, closed, had back; and
//! what plays in those out of sight.

use adw::prelude::*;
use gtk::{glib, glib::clone};
use seek_core::groups;
use serde_json::{json, Value};
use std::rc::{Rc, Weak};
use webkit::prelude::WebViewExt;

use crate::actions::later;
use crate::field::Mode;
use crate::group::Group;
use crate::page::run;
use crate::rows::seats;
use crate::tab::{now, Tab};
use crate::window::Window;
use crate::{covers, pages, pictures, weigh};

const PICTURE_MS: u64 = 1000; // after the last change of tab: a picture taken during a glide drops a frame
const CLOSED: usize = 30; // that Ctrl+Shift+T has back

pub struct Closed {
    record: Value,
    at: usize,
    pub space: String,
    group: Option<Rc<Group>>,
}

fn is(a: &Rc<Tab>, b: &Rc<Tab>) -> bool {
    Rc::ptr_eq(a, b)
}

impl Window {
    pub fn is_front(&self, tab: &Rc<Tab>) -> bool {
        self.active().is_some_and(|a| is(&a, tab))
    }

    // -- opening ------------------------------------------------------------------------

    pub fn open_tab(self: &Rc<Self>, url: &str, select: bool) -> Rc<Tab> {
        self.open_after(url, None, select)
    }

    /// After `after` and what was opened from it before. One that is in another space
    /// has it there.
    pub fn open_after(self: &Rc<Self>, url: &str, after: Option<&Rc<Tab>>, select: bool) -> Rc<Tab> {
        if let Some(main) = self.mains() {
            let tab = main.open_after(url, None, select);
            if select {
                main.win.present();
            }
            return tab;
        }
        let record = json!({"url": url, "title": "", "pinned": false});
        if let Some((after, away)) = after.and_then(|a| Some((a, self.space_of(a)?))) {
            let tab = self.in_space(&away, || self.add(&record, Some(after)));
            self.wake(&tab);
            self.app.save_soon();
            return tab;
        }
        let tab = self.add(&record, after);
        if select {
            self.leave(self.active().as_ref());
            self.set_active(Some(tab.clone())); // so the rows place the highlight on it at once
        }
        self.refresh_rows(true);
        if select {
            self.select(&tab);
        } else {
            self.wake(&tab);
        }
        tab
    }

    /// The window a little one's new tabs, and Seek's pages, go to: it has room for one.
    pub fn mains(self: &Rc<Self>) -> Option<Rc<Window>> {
        self.little.then(|| self.app.main_window(Some(&self.profile.get())))
    }

    /// In the tab in front; in a new one from a pin, or with none.
    pub fn open_here(self: &Rc<Self>, url: &str) -> Rc<Tab> {
        match self.active().filter(|t| !t.pinned.get()) {
            Some(tab) => {
                self.load(&tab, url);
                self.select(&tab);
                tab
            }
            None => self.open_after(url, self.active().as_ref(), true),
        }
    }

    /// A tab from a record, asleep. The column has it at the next refresh_rows.
    pub fn add(self: &Rc<Self>, record: &Value, after: Option<&Rc<Tab>>) -> Rc<Tab> {
        let tab = Tab::new(record, &self.profile.get());
        tab.say(Some(&glib::markup_escape_text(&tab.shown_title())));
        self.insert(&tab, after);
        tab
    }

    /// Into the row: after `after`, a pin after the pins, or last.
    pub fn insert(self: &Rc<Self>, tab: &Rc<Tab>, after: Option<&Rc<Tab>>) {
        tab.inside.set(Rc::downgrade(self));
        let tabs = self.tabs.get();
        let pins = tabs.iter().filter(|t| t.pinned.get()).count();
        let after = after.and_then(|a| Some((a, tabs.iter().position(|t| is(t, a))?)));
        let at = if tab.pinned.get() {
            pins
        } else if let Some((after, place)) = after {
            // Links opened from one tab line up after it, in the order opened.
            let from = |t: &Rc<Tab>| t.opener.get().upgrade().is_some_and(|o| is(&o, after));
            tab.opener.set(Rc::downgrade(after));
            if !after.pinned.get() {
                tab.group.set(after.group.get());
            }
            (place + 1 + tabs[place + 1..].iter().take_while(|t| from(t)).count()).max(pins)
        } else {
            tabs.len()
        };
        self.tabs.update(|tabs| tabs.insert(at, tab.clone()));
        self.stack.add_child(&tab.page);
    }

    /// Take a tab that already has its page (a kept peek, a tab from another window)
    /// into the column.
    pub fn adopt_tab(self: &Rc<Self>, tab: &Rc<Tab>, after: Option<&Rc<Tab>>) {
        if let Some((after, away)) = after.and_then(|a| Some((a, self.space_of(a)?))) {
            self.in_space(&away, || self.insert(tab, Some(after)));
            return self.app.save_soon();
        }
        if !self.space.get().is_empty() && !Rc::ptr_eq(&tab.profile, &self.profile.get()) {
            // A page can't change its sign-ins: to a space that has the same.
            let same = self.app.spaces.borrow().using(&tab.profile.key).first().map(|s| s.id.clone());
            if let Some(same) = same {
                self.go_space(&same, None);
            }
        }
        self.insert(tab, after);
        self.leave(self.active().as_ref());
        self.set_active(Some(tab.clone()));
        self.refresh_rows(true);
        self.select(tab);
    }

    pub fn favicon_for(self: &Rc<Self>, tab: &Rc<Tab>) {
        if tab.favicon.get().is_none() {
            tab.profile.favicon(&tab.url.get(), clone!(#[weak] tab, move |icon| if tab.favicon.get().is_none() {
                tab.favicon.set(Some(icon));
                if let Some(w) = tab.window() {
                    w.update_row(&tab);
                }
            }));
        }
    }

    // -- which is in front -------------------------------------------------------------------

    pub fn select(self: &Rc<Self>, tab: &Rc<Tab>) {
        if self.closing.get() || !self.has(tab) {
            return;
        }
        let before = self.active().filter(|a| !is(a, tab));
        self.set_active(Some(tab.clone()));
        self.site_card.close();
        tab.last_active.set(now());
        let was_front = before.clone();
        if let Some(before) = before {
            self.leave(Some(&before));
            self.update_row(&before);
            self.hide_link(); // of the page that was in front
        }
        self.extras.preview.hide();
        if !self.cover.is_of(tab) {
            if tab.asleep() { self.cover.lay(tab) } else { self.cover.lift(0) }
        }
        for t in tab.both() {
            t.ahead.set(None);
            self.wake(&t);
        }
        self.unhush(tab);
        match tab.pair.get() {
            Some(pair) => {
                pair.queue_allocate();
                self.stack.set_visible_child(&pair);
            }
            None => self.stack.set_visible_child(&tab.page),
        }
        self.column.select(Some(tab));
        self.update_row(tab);
        self.show();
        self.find.again();
        self.follow_collect();
        self.app.went(was_front, tab);
        if !self.field.root.is_visible() {
            if let Some(view) = tab.view() {
                view.grab_focus();
            } else if let Some(page) = tab.native.get() {
                let inside = gtk::prelude::GtkWindowExt::focus(&self.win).is_some_and(|f| f.is_ancestor(&page.root));
                if !inside {
                    // Not on the window's first button, as GTK would have it.
                    gtk::prelude::GtkWindowExt::set_focus(&self.win, None::<&gtk::Widget>);
                }
            }
        }
        self.app.save_soon();
    }

    /// The tab goes out of sight: from now on it's idle. It's pictured once no other has
    /// been chosen for a moment.
    pub fn leave(self: &Rc<Self>, tab: Option<&Rc<Tab>>) {
        let Some(tab) = tab else { return };
        tab.last_active.set(now());
        tab.left.set(now());
        let w = self;
        self.picture_timer.start(PICTURE_MS, clone!(#[weak] w, #[weak] tab, move || {
            if w.has(&tab) && !w.on_screen(&tab) {
                pictures::take(&tab, clone!(#[weak] w, move || pictures::forget(&w.tabs.get())));
            }
        }));
    }

    pub fn cycle(self: &Rc<Self>, step: i32) {
        let tabs = self.tabs.get();
        if !tabs.is_empty() {
            let at = tabs.iter().position(|t| self.is_front(t)).unwrap_or(0);
            self.select(&tabs[(at as i32 + step).rem_euclid(tabs.len() as i32) as usize]);
        }
    }

    /// The pointer rests on a tab: what its page holds, in its row (from Search, MIT).
    pub fn weigh(self: &Rc<Self>, tab: &Rc<Tab>) {
        if !self.app.is_on("tab_memory") || tab.view().is_none() {
            return;
        }
        let (w, tab) = (self.clone(), tab.clone());
        glib::spawn_future_local(async move {
            if let Some(got) = weigh::ask(vec![tab.clone()]).await.first() {
                w.column.say(&tab, &weigh::text(got.2));
            }
        });
    }

    pub fn pin_hover(self: &Rc<Self>, tab: Option<&Rc<Tab>>) {
        self.extras.preview.over(tab);
    }

    // -- closing -----------------------------------------------------------------------------------

    pub fn close_tab(self: &Rc<Self>, tab: &Rc<Tab>) {
        self.close(tab, false, true);
    }

    /// A pin too.
    pub fn close_for_good(self: &Rc<Self>, tab: &Rc<Tab>) {
        self.close(tab, true, true);
    }

    /// Not to be opened again with Ctrl+Shift+T.
    pub fn close_without_trace(self: &Rc<Self>, tab: &Rc<Tab>) {
        self.close(tab, true, false);
    }

    fn close(self: &Rc<Self>, tab: &Rc<Tab>, really: bool, traced: bool) {
        if self.closing.get() {
            return; // the window is going: its tabs are let go, not closed one by one
        }
        if self.extras.peek.tab().is_some_and(|t| is(&t, tab)) {
            return self.extras.peek.close(true); // a page in the peek closed itself
        }
        let Some(at) = self.tabs.get().iter().position(|t| is(t, tab)) else { return self.close_away(tab) };
        // Its video goes back into the tab first, without bringing the tab to the front.
        self.app.unfloat_if(tab);
        if tab.pinned.get() && !really {
            // A pin isn't closed by Ctrl+W: it's put down, and goes home next time.
            self.drop_view(tab);
            self.drop_native(tab);
            let home = tab.home.get().unwrap_or_else(|| tab.url.get());
            if home != tab.url.get() {
                tab.title.set(String::new()); // that was another page's
            }
            tab.url.set(home);
            tab.state.set(None);
            tab.picture.set(None);
            self.update_row(tab);
            let other = self.tabs.get().into_iter().find(|t| !t.pinned.get());
            if let Some(other) = other.filter(|_| self.is_front(tab)) {
                self.select(&other);
            }
            return;
        }
        if traced {
            let mut closed = self.closed.borrow_mut();
            closed.push(Closed { record: tab.record(self.on_screen(tab)), at, space: self.space.get(), group: tab.group.get() });
            if closed.len() > CLOSED {
                closed.remove(0);
            }
        }
        self.remove(tab, true);
    }

    /// Give a tab up, with its page as it is, for another window to adopt.
    pub fn take_out(self: &Rc<Self>, tab: &Rc<Tab>) {
        self.app.unfloat_if(tab);
        tab.close_dialogs();
        self.remove(tab, false);
        tab.group.set(None); // its group stays here
    }

    pub fn remove(self: &Rc<Self>, tab: &Rc<Tab>, close: bool) {
        let partner = tab.pair.get().and_then(|p| p.other(tab));
        self.separate(tab, false);
        covers::forget(tab);
        if self.cover.is_of(tab) {
            self.cover.lift(0);
        }
        let at = self.tabs.get().iter().position(|t| is(t, tab)).unwrap_or(0);
        self.tabs.update(|tabs| tabs.retain(|t| !is(t, tab)));
        let opener = tab.opener.get().upgrade().filter(|o| self.has(o));
        for t in self.tabs.get() {
            if t.opener.get().upgrade().is_some_and(|o| is(&o, tab)) {
                t.opener.set(Weak::new());
            }
        }
        let front = self.is_front(tab);
        if front {
            let tabs = self.tabs.get();
            self.set_active(partner.or(opener).or_else(|| tabs.get(at).or(tabs.last()).cloned()));
        }
        if close {
            self.let_go(tab);
        }
        self.stack.remove(&tab.page);
        self.refresh_rows(true);
        if front {
            match self.active() {
                Some(next) => self.select(&next),
                None => {
                    self.show_nothing();
                    self.emptied();
                }
            }
        }
        self.show_players();
    }

    fn emptied(self: &Rc<Self>) {
        if self.little {
            self.win.close();
        } else {
            self.field.open(Mode::New);
        }
    }

    /// It is closed: its page goes for good, and its turn to load.
    pub fn let_go(&self, tab: &Rc<Tab>) {
        self.drop_native(tab);
        self.drop_view(tab);
    }

    pub fn can_reopen(&self) -> bool {
        !self.closed.borrow().is_empty()
    }

    pub fn reopen(self: &Rc<Self>) {
        let last = self.closed.borrow_mut().pop();
        let Some(Closed { mut record, at, space, group }) = last else { return };
        if space != self.space.get() {
            self.go_space(&space, None); // with the sign-ins it had
        }
        record["pinned"] = false.into();
        let tab = self.add(&record, None);
        let ids = groups::put(&seats(&self.tabs.get()), tab.id, at);
        self.tabs.update(|tabs| tabs.sort_by_key(|t| ids.iter().position(|s| s.id == t.id)));
        tab.group.set(group.filter(|g| !g.pinned)); // back again with its first tab, if it had gone
        self.leave(self.active().as_ref());
        self.set_active(Some(tab.clone()));
        self.favicon_for(&tab);
        self.refresh_rows(true);
        self.select(&tab);
    }

    pub fn toggle_pin(self: &Rc<Self>, tab: &Rc<Tab>) {
        if self.little {
            return self.toast("Keep the page first: pins live in the main window");
        }
        if !self.has(tab) {
            return;
        }
        let pin = !tab.pinned.get();
        self.separate(tab, false);
        tab.pinned.set(pin);
        tab.group.set(None);
        tab.home.set(pin.then(|| tab.url.get()));
        self.tabs.update(|all| {
            all.retain(|t| !is(t, tab));
            let pins = all.iter().filter(|t| t.pinned.get()).count();
            all.insert(pins, tab.clone());
        });
        self.refresh_rows(true);
        self.toast(if pin { "Pinned" } else { "Unpinned" });
    }

    // -- what plays out of sight -------------------------------------------------------------------------

    pub fn show_players(self: &Rc<Self>) {
        let mut playing = vec![];
        for t in self.all_tabs() {
            if !t.audible() && !t.halted.get() {
                t.sounding.set(0.0);
            } else if t.sounding.get() == 0.0 {
                t.sounding.set(now());
            }
            if t.sounding.get() > 0.0 && !self.on_screen(&t) {
                playing.push(t);
            }
        }
        playing.sort_by(|a, b| b.sounding.get().total_cmp(&a.sounding.get()));
        self.column.set_players(&playing);
    }

    pub fn play_pause(self: &Rc<Self>, tab: &Rc<Tab>) {
        let Some(view) = tab.view() else { return };
        if tab.halted.get() {
            if !tab.hushed.get() {
                run(&view, "__seek.play()");
            }
            self.unhush(tab);
        } else {
            tab.halted.set(true);
            let none = None::<&gtk::gio::Cancellable>;
            view.evaluate_javascript("__seek.pause()", Some(crate::engine::WORLD), None, none, clone!(#[weak] tab, #[weak] view, move |said| {
                // Nothing to pause that can be reached (a player in a frame): quiet, then.
                if tab.halted.get() && tab.has(&view) && !said.is_ok_and(|n| n.to_double() > 0.0) {
                    tab.hushed.set(true);
                    view.set_is_muted(true);
                }
            }));
        }
        self.show_players();
    }

    pub fn mute(self: &Rc<Self>, tab: &Rc<Tab>) {
        let Some(view) = tab.view() else { return };
        view.set_is_muted(!tab.muted());
        tab.hushed.set(false);
        self.update_row(tab);
    }

    fn unhush(&self, tab: &Rc<Tab>) {
        if let Some(view) = tab.view().filter(|_| tab.hushed.get()) {
            view.set_is_muted(false);
        }
        tab.halted.set(false);
        tab.hushed.set(false);
    }

    // -- the session --------------------------------------------------------------------------------------

    fn record_row(&self, tabs: &[Rc<Tab>], active: Option<&Rc<Tab>>) -> Value {
        let at = |tab: &Rc<Tab>| tabs.iter().position(|t| is(t, tab));
        let split = |t: &Rc<Tab>| {
            let pair = t.pair.get()?;
            let both = pair.tabs();
            let [a, b] = both.as_slice() else { return None };
            is(a, t).then_some(())?;
            Some(json!([at(a)?, at(b)?, (pair.ratio() * 1e4).round() / 1e4]))
        };
        json!({
            "tabs": tabs.iter().map(|t| t.record(self.on_screen(t))).collect::<Vec<_>>(),
            "active": active.and_then(at).unwrap_or(0),
            "splits": tabs.iter().filter_map(split).collect::<Vec<_>>(),
            "groups": crate::rows::groups_of(tabs).iter().map(|g| g.record()).collect::<Vec<_>>(),
        })
    }

    pub fn record(&self) -> Value {
        let mut own = self.record_row(&self.tabs.get(), self.active().as_ref());
        let parked = self.parked.get().into_iter().filter(|(_, row)| !row.0.is_empty()).map(|(space, (tabs, active))| {
            let mut row = self.record_row(&tabs, active.as_ref());
            row["space"] = space.into();
            row
        });
        own["parked"] = parked.collect::<Vec<_>>().into();
        // A page in full screen folds the column only for as long as it lasts.
        let folded = self.folding.before.get().unwrap_or(self.folded.get());
        let (width, height) = self.win.default_size();
        own["folded"] = folded.into();
        own["sidebar"] = (!folded).into();
        own["size"] = json!([width, height]);
        own["space"] = self.space.get().into();
        own
    }

    /// A row as it was, from session::parse_window. Nothing loads.
    fn fill_row(self: &Rc<Self>, row: &Value) {
        let list = |key: &str| row[key].as_array().cloned().unwrap_or_default();
        let records = list("tabs");
        let tabs: Vec<_> = records.iter().map(|t| self.add(t, None)).collect();
        let groups: Vec<_> = row["groups"].as_object().into_iter().flatten().map(|(_, g)| Group::from(g)).collect();
        for (tab, record) in tabs.iter().zip(&records) {
            tab.group.set(groups.iter().find(|g| record["group"] == json!(g.id)).cloned());
            later(clone!(#[weak] tab, move || if let Some(w) = tab.window().filter(|w| w.has(&tab)) { w.favicon_for(&tab) }));
        }
        for split in list("splits") {
            let tab = |i: usize| split[i].as_u64().and_then(|i| tabs.get(i as usize)).filter(|t| !t.pinned.get());
            if let (Some(a), Some(b)) = (tab(0), tab(1)) {
                self.join(a, b, split[2].as_f64().unwrap_or(0.5), false);
            }
        }
        self.set_active(tabs.get(row["active"].as_u64().unwrap_or(0) as usize).or(tabs.last()).cloned());
    }

    /// Sized, folded and filled before it's shown: the first frame is the window as it
    /// was left.
    pub fn restore(self: &Rc<Self>, record: &Value) {
        let size = |i: usize| record["size"][i].as_i64().unwrap_or(seek_core::session::DEFAULT_SIZE[i]) as i32;
        self.win.set_default_size(size(0), size(1));
        if record["folded"] == json!(true) {
            self.fold(true);
        }
        for row in record["parked"].as_array().into_iter().flatten() {
            let space = row["space"].as_str().unwrap_or("").to_string();
            if self.app.spaces.borrow().get(&space).is_some() && space != self.space.get() {
                self.in_space(&space, || self.fill_row(row));
            }
        }
        self.fill_row(record);
        self.refresh_rows(false);
        match self.active() {
            Some(front) => self.select(&front),
            None => {
                self.show_nothing();
                self.field.open(Mode::New);
            }
        }
        self.win.present();
    }

    /// One of Seek's own pages ("history", or its address). From another of them it
    /// opens in the same tab, and Back returns; else in the tab that has it, or a new
    /// one.
    pub fn open_page(self: &Rc<Self>, page: &str) {
        if let Some(main) = self.mains() {
            main.open_page(page);
            return main.win.present();
        }
        let url = if page.starts_with(pages::SCHEME) { page.into() } else { format!("{}{page}", pages::SCHEME) };
        let (kind, here) = (pages::kind_of(&url), self.active());
        let of = |t: &Rc<Tab>| pages::kind_of(&t.url.get());
        let from_page = |t: &&Rc<Tab>| t.native.get().is_some() && !t.pinned.get() && of(t) != kind && of(t) != Some("welcome");
        if let Some(here) = here.as_ref().filter(from_page).filter(|_| kind != Some("welcome")) {
            return self.visit(here, &url);
        }
        match here.into_iter().chain(self.tabs.get()).find(|t| kind != Some("") && of(t) == kind) {
            Some(tab) => self.select(&tab),
            None => drop(self.open_tab(&url, true)),
        }
    }
}
