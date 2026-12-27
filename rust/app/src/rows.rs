//! What a window does with its tabs as a row: the spaces each with a row of its
//! own, the groups and folders in one, and two tabs side by side.

use adw::prelude::*;
use gtk::{gdk, glib, glib::clone, Align};
use seek_core::groups::{self, Line, Seat};
use seek_core::spaces::COLOURS;
use serde_json::json;
use std::rc::Rc;

use crate::actions::later;
use crate::column::AFTER_DRAG;
use crate::engine::{base_domain, host_of};
use crate::field::Mode;
use crate::group::Group;
use crate::group_edit;
use crate::held::Held;
use crate::menu::Menu;
use crate::spaces_page;
use crate::split::Pair;
use crate::tab::Tab;
use crate::window::Window;

const DROP_EDGE: f64 = 120.0; // a tab dropped this close to the page's side opens beside it

/// A row of tabs, and which was in front.
pub type Row = (Vec<Rc<Tab>>, Option<Rc<Tab>>);

/// The tabs as the moves of seek_core::groups see them.
pub fn seats(tabs: &[Rc<Tab>]) -> Vec<Seat> {
    let both = |t: &Rc<Tab>| t.both().iter().map(|x| x.id).collect();
    tabs.iter().map(|t| Seat { id: t.id, pinned: t.pinned.get(), group: t.group.get().map(|g| g.id.clone()), both: both(t) }).collect()
}

pub fn groups_of(tabs: &[Rc<Tab>]) -> Vec<Rc<Group>> {
    let mut out: Vec<Rc<Group>> = vec![];
    for g in tabs.iter().filter_map(|t| t.group.get()) {
        if !out.iter().any(|x| Rc::ptr_eq(x, &g)) {
            out.push(g);
        }
    }
    out
}

fn is(a: &Rc<Tab>, b: &Rc<Tab>) -> bool {
    Rc::ptr_eq(a, b)
}

fn site(tab: &Tab) -> Option<String> {
    let host = Some(host_of(&tab.url.get())).filter(|h| !h.is_empty() && tab.url.get().starts_with("http"))?;
    Some(base_domain(&host).chars().take(groups::MOST).collect())
}

impl Window {
    /// The order and the groups that a move has given.
    fn settle(&self, row: &[Seat]) {
        let (tabs, groups) = (self.tabs.get(), groups_of(&self.tabs.get()));
        let mut out = vec![];
        for s in row {
            let Some(tab) = tabs.iter().find(|t| t.id == s.id) else { continue };
            tab.group.set(s.group.as_ref().and_then(|id| groups.iter().find(|g| g.id == *id)).cloned());
            out.push(tab.clone());
        }
        self.tabs.set(out);
    }

    pub fn refresh_rows(self: &Rc<Self>, animate: bool) {
        self.settle(&groups::arranged(&groups::together(&seats(&self.tabs.get()))));
        self.column.set_tabs(self.tabs.get(), self.active().as_ref(), animate && self.win.is_mapped());
        self.app.save_soon();
    }

    // -- spaces -----------------------------------------------------------------------------

    /// Every tab of the window, its other spaces' too.
    pub fn all_tabs(&self) -> Vec<Rc<Tab>> {
        let mut all = self.tabs.get();
        all.extend(self.parked.get().into_values().flat_map(|r| r.0));
        all
    }

    /// The id of the space `tab` is parked in; None for one on screen.
    pub fn space_of(&self, tab: &Rc<Tab>) -> Option<String> {
        self.parked.get().into_iter().find(|(_, r)| r.0.iter().any(|t| is(t, tab))).map(|(id, _)| id)
    }

    pub fn row_of(&self, space: &str) -> Vec<Rc<Tab>> {
        if space == self.space.get() { self.tabs.get() } else { self.parked.get().remove(space).unwrap_or_default().0 }
    }

    /// Another space's row and sign-ins in place of these, with nothing drawn.
    fn swap(&self, space: &str) {
        let Some(profile) = self.app.profile_of(space) else { return };
        let row = self.parked.update(|parked| {
            let row = parked.remove(space).unwrap_or_default();
            parked.insert(self.space.get(), (self.tabs.get(), self.active()));
            row
        });
        self.tabs.set(row.0);
        self.set_active(row.1);
        self.space.set(space.into());
        self.profile.set(profile);
    }

    /// For filling a row that stays out of sight.
    pub fn in_space<R>(&self, space: &str, act: impl FnOnce() -> R) -> R {
        let back = self.space.get();
        self.swap(space);
        let said = act();
        self.swap(&back);
        said
    }

    /// Show a space. Its tabs are as they were left: awake, playing. `side`: where
    /// its row comes in from, 1 the right.
    pub fn go_space(self: &Rc<Self>, space: &str, side: Option<i32>) {
        let here = self.space.get();
        let order: Vec<_> = self.app.spaces.borrow().list.iter().map(|s| s.id.clone()).collect();
        let at = |id: &str| order.iter().position(|x| x == id);
        if self.closing.get() || here.is_empty() || here == space || at(space).is_none() {
            return;
        }
        let side = side.unwrap_or(if at(space) > at(&here) { 1 } else { -1 });
        self.field.close();
        self.left();
        self.find.close();
        self.leave(self.active().as_ref());
        self.swap(space);
        self.spaces_changed();
        self.refresh_rows(false);
        self.column.slide_in(side);
        for t in self.tabs.get().iter().filter(|t| t.asleep() && t.favicon.get().is_none()) {
            self.favicon_for(t);
        }
        match self.active() {
            Some(tab) => self.select(&tab),
            None => {
                self.show_nothing();
                self.field.open(Mode::New);
            }
        }
        self.show_players();
    }

    /// The next space, or the one before; false past the ends.
    pub fn step_space(self: &Rc<Self>, step: i32) -> bool {
        let next = {
            let spaces = self.app.spaces.borrow();
            let at = spaces.list.iter().position(|s| s.id == self.space.get());
            at.and_then(|i| spaces.list.get(usize::try_from(i as i32 + step).ok()?)).map(|s| s.id.clone())
        };
        next.is_some_and(|id| {
            self.go_space(&id, Some(step));
            true
        })
    }

    /// The tab in front, in whichever space it is.
    pub fn show_tab(self: &Rc<Self>, tab: &Rc<Tab>) {
        match self.space_of(tab) {
            Some(away) => {
                self.parked.update(|p| if let Some(row) = p.get_mut(&away) { row.1 = Some(tab.clone()) });
                self.go_space(&away, None);
            }
            None => self.select(tab),
        }
    }

    pub fn new_space(self: &Rc<Self>) {
        spaces_page::edit(self, None);
    }

    pub fn space_menu(self: &Rc<Self>, space: &str, button: &gtk::Widget) {
        let (w, menu) = (self, Menu::new());
        let id = space.to_string();
        menu.item("Edit…", "", clone!(#[weak] w, #[strong] id, move || spaces_page::edit(&w, Some(&id))));
        if self.app.spaces.borrow().several() {
            menu.item("Delete…", "", clone!(#[weak] w, #[strong] id, move || spaces_page::delete(&w, &id)));
        }
        menu.item("New Space…", "", clone!(#[weak] w, move || w.new_space()));
        menu.item("All Spaces", "", clone!(#[weak] w, move || w.open_page("spaces")));
        menu.popover.set_parent(button);
        menu.popover.connect_closed(|p| later(clone!(#[weak] p, move || p.unparent())));
        menu.popover.popup();
    }

    /// The buttons at the column's foot, and the colour of the chrome.
    pub fn spaces_changed(self: &Rc<Self>) {
        let (list, here) = (self.app.spaces.borrow().list.clone(), self.space.get());
        let colour = list.iter().find(|s| s.id == here).map(|s| s.colour);
        self.column.set_spaces(list, &here);
        for i in 1..COLOURS.len() {
            if colour == Some(i) { self.win.add_css_class(&format!("wash-{i}")) } else { self.win.remove_css_class(&format!("wash-{i}")) }
        }
        self.follow_marks();
    }

    /// A tab, with its page where the sign-ins are the same; else its address is
    /// opened there anew.
    pub fn move_to_space(self: &Rc<Self>, tab: &Rc<Tab>, space: &str) {
        let found = self.app.spaces.borrow().get(space).cloned();
        let (Some(to), Some(profile)) = (found, self.app.profile_of(space)) else { return };
        if !self.has(tab) || space == self.space.get() {
            return;
        }
        let same = Rc::ptr_eq(&tab.profile, &profile);
        self.separate(tab, false);
        let record = tab.record(false);
        if same { self.take_out(tab) } else { self.remove(tab, true) }
        self.in_space(space, || {
            let tab = if same {
                self.insert(tab, None);
                tab.clone()
            } else {
                self.add(&json!({"url": record["url"], "title": record["title"], "home": record["home"], "pinned": record["pinned"]}), None)
            };
            if self.active().is_none() {
                self.set_active(Some(tab));
            }
        });
        self.app.save_soon();
        self.toast(&format!("Moved to {}", to.name));
    }

    /// A page in another space closed itself.
    pub fn close_away(self: &Rc<Self>, tab: &Rc<Tab>) {
        let Some(away) = self.space_of(tab) else { return };
        self.app.unfloat_if(tab);
        self.separate(tab, false);
        crate::covers::forget(tab);
        self.parked.update(|parked| if let Some((tabs, active)) = parked.get_mut(&away) {
            let at = tabs.iter().position(|t| is(t, tab)).unwrap_or(0);
            tabs.retain(|t| !is(t, tab));
            if active.as_ref().is_some_and(|a| is(a, tab)) {
                *active = tabs.get(at).or(tabs.last()).cloned();
            }
        });
        self.let_go(tab);
        self.app.save_soon();
    }

    /// The space is being deleted: its tabs close.
    pub fn drop_space(self: &Rc<Self>, space: &str) {
        if self.space.get().is_empty() {
            return;
        }
        if self.space.get() == space && !self.step_space(-1) {
            self.step_space(1);
        }
        for t in self.row_of(space) {
            self.close_away(&t);
        }
        self.parked.update(|p| p.remove(space));
        self.closed.borrow_mut().retain(|c| c.space != space);
    }

    // -- groups and folders --------------------------------------------------------------------

    /// Ask for a name, then put the tab in a group (a pin: in a folder).
    pub fn new_group(self: &Rc<Self>, tab: &Rc<Tab>) {
        if !self.has(tab) {
            return;
        }
        let pinned = tab.pinned.get();
        let done = clone!(#[weak(rename_to = w)] self, #[weak] tab, move |name: String, colour| {
            if w.has(&tab) && tab.pinned.get() == pinned {
                w.put_in(&tab, &Group::new(&name, colour, pinned));
            }
        });
        group_edit::edit(&self.win, if pinned { "Folder" } else { "Group" }, None, self.free_colour(), done);
    }

    fn free_colour(&self) -> i64 {
        let used: Vec<_> = groups_of(&self.tabs.get()).iter().map(|g| g.colour.get()).collect();
        (1..groups::COLOURS).min_by_key(|c| used.iter().filter(|u| *u == c).count()).unwrap_or(1)
    }

    /// The loose tabs of each site with two or more, in a group of its own.
    pub fn group_by_site(self: &Rc<Self>) {
        let (tabs, all) = (self.tabs.get(), groups_of(&self.tabs.get()));
        let tab = |id: u64| tabs.iter().find(|t| t.id == id);
        let named = |id: &str| all.iter().find(|g| g.id == id).map(|g| g.name.get()).unwrap_or_default();
        let found = groups::by_site(&seats(&tabs), |id| tab(id).and_then(|t| site(t)), named);
        if found.is_empty() {
            return self.toast("No two loose tabs are on the same site");
        }
        for (name, group, ids) in &found {
            let group = group.as_ref().and_then(|id| all.iter().find(|g| g.id == *id)).cloned();
            let group = group.unwrap_or_else(|| Group::new(name, self.free_colour(), false));
            for t in ids.iter().filter_map(|id| tab(*id)) {
                t.both().iter().for_each(|x| x.group.set(Some(group.clone()))); // the two of a split stay together
            }
        }
        self.refresh_rows(true);
        let (n, g) = (found.iter().map(|f| f.2.len()).sum::<usize>(), found.len());
        self.toast(&format!("{n} tab{} in {g} group{}", if n == 1 { "" } else { "s" }, if g == 1 { "" } else { "s" }));
    }

    pub fn ungroup_all(self: &Rc<Self>) {
        self.tabs.get().iter().filter(|t| !t.pinned.get()).for_each(|t| t.group.set(None));
        self.refresh_rows(true);
    }

    /// A link of `tab`'s page in a new tab, in a group with it if that is wanted.
    pub fn open_from(self: &Rc<Self>, url: &str, tab: &Rc<Tab>, select: bool) -> Rc<Tab> {
        if self.app.is_on("group_links") && self.has(tab) && !tab.pinned.get() && tab.group.get().is_none() {
            if let Some(name) = site(tab) {
                let group = Group::new(&name, self.free_colour(), false);
                tab.both().iter().for_each(|t| t.group.set(Some(group.clone())));
            }
        }
        self.open_after(url, Some(tab), select)
    }

    /// [(url, title)] as a new group: the first in front, the others asleep until they
    /// are looked at.
    pub fn open_group(self: &Rc<Self>, name: &str, sites: &[(String, String)]) {
        let group = Group::new(if name.is_empty() { "Group" } else { name }, self.free_colour(), false);
        let open = |(url, title): &(String, String)| self.add(&json!({"url": url, "title": title}), None);
        let tabs: Vec<_> = sites.iter().map(open).collect();
        tabs.iter().for_each(|t| t.group.set(Some(group.clone())));
        self.refresh_rows(true);
        if let Some(first) = tabs.first() {
            self.select(first);
        }
    }

    /// The tab goes last in the group.
    pub fn put_in(self: &Rc<Self>, tab: &Rc<Tab>, group: &Rc<Group>) {
        let inside = |t: &Rc<Tab>| t.group.get().is_some_and(|g| Rc::ptr_eq(&g, group));
        if !self.has(tab) || inside(tab) {
            return;
        }
        let tabs = self.tabs.get();
        let last = tabs.iter().filter(|t| !is(t, tab)).enumerate().filter(|(_, t)| inside(t)).last().map(|(i, _)| i + 1);
        let at = last.or_else(|| tabs.iter().position(|t| is(t, tab))).unwrap_or(0); // a new group: where the tab is
        self.move_tab(tab, at, Some(group.clone()));
    }

    /// `index`: its place among the others. The two of a split go together. `group`: the
    /// one it is in from now on; into a folder, it's pinned.
    pub fn move_tab(self: &Rc<Self>, tab: &Rc<Tab>, index: usize, group: Option<Rc<Group>>) {
        let folder = group.as_ref().is_some_and(|g| g.pinned);
        if !self.has(tab) || tab.pinned.get() && !folder {
            return;
        }
        if folder && !tab.pinned.get() {
            self.separate(tab, false);
            tab.pinned.set(true);
            tab.home.set(Some(tab.url.get()));
        }
        tab.both().iter().for_each(|t| t.group.set(group.clone()));
        self.settle(&groups::put(&seats(&self.tabs.get()), tab.id, index));
        self.refresh_rows(true);
    }

    /// Out of its group, to just after it.
    fn take_from_group(self: &Rc<Self>, tab: &Rc<Tab>) {
        if self.has(tab) && tab.group.get().is_some() {
            self.settle(&groups::put_out(&seats(&self.tabs.get()), tab.id));
            self.refresh_rows(true);
        }
    }

    /// The whole group, to where the tab `before` is, or its group; None: last.
    pub fn move_group(self: &Rc<Self>, group: &Rc<Group>, before: Option<&Rc<Tab>>) {
        let own = |t: &Rc<Tab>| t.group.get().is_some_and(|g| Rc::ptr_eq(&g, group));
        if before.is_some_and(|b| own(b) || b.pinned.get() != group.pinned) || before.is_none() && group.pinned {
            return;
        }
        self.settle(&groups::moved(&seats(&self.tabs.get()), &group.id, before.map(|t| t.id)));
        self.refresh_rows(true);
    }

    /// One place up or down.
    pub fn move_active(self: &Rc<Self>, down: bool) {
        let Some(tab) = self.active().filter(|t| !t.pinned.get()) else { return };
        let (tabs, all) = (self.tabs.get(), groups_of(&self.tabs.get()));
        let folded = |id: &str| all.iter().any(|g| g.id == id && g.collapsed.get());
        if let Some(row) = groups::stepped(&seats(&tabs), tab.id, down, folded) {
            self.settle(&row);
            self.refresh_rows(true);
        }
    }

    pub fn group_action(self: &Rc<Self>, group: &Rc<Group>, action: &str) {
        let inside = |t: &Rc<Tab>| t.group.get().is_some_and(|g| Rc::ptr_eq(&g, group));
        let tabs = self.tabs.get();
        let members: Vec<_> = tabs.iter().filter(|t| inside(t)).cloned().collect();
        let Some(last) = members.last() else { return };
        match action {
            "fold" => {
                group.collapsed.set(!group.collapsed.get());
                self.refresh_rows(true);
            }
            "edit" => {
                let done = clone!(#[weak(rename_to = w)] self, #[strong] group, move |name: String, colour| {
                    group.name.set(name);
                    group.colour.set(colour);
                    w.refresh_rows(false);
                });
                group_edit::edit(&self.win, group.word(), Some(group), 0, done);
            }
            "ungroup" => {
                members.iter().for_each(|t| t.group.set(None));
                self.refresh_rows(true);
            }
            "close" => {
                let front = self.active().filter(|a| inside(a));
                if front.is_some() {
                    // Go elsewhere first, or each one closed would wake the next.
                    let i = tabs.iter().position(|t| is(t, last)).map_or(0, |i| i + 1);
                    if let Some(other) = tabs[i..].iter().chain(tabs[..i].iter().rev()).find(|t| !inside(t)) {
                        self.select(other);
                    }
                }
                let front = self.active();
                let (behind, first): (Vec<_>, Vec<_>) = members.into_iter().partition(|t| !front.as_ref().is_some_and(|a| is(a, t)));
                behind.iter().chain(&first).for_each(|t| self.close_for_good(t));
            }
            _ => {}
        }
    }

    pub fn tab_action(self: &Rc<Self>, tab: &Rc<Tab>, action: &str) {
        if let Some(id) = action.strip_prefix("group:") {
            if let Some(group) = groups_of(&self.tabs.get()).iter().find(|g| g.id == id) {
                self.put_in(tab, group);
            }
            return;
        }
        if let Some(id) = action.strip_prefix("space:") {
            return self.move_to_space(tab, id);
        }
        match action {
            "pin" => self.toggle_pin(tab),
            "group-new" => self.new_group(tab),
            "group-out" => self.take_from_group(tab),
            "duplicate" => drop(self.open_after(&tab.url.get(), Some(tab), false)),
            "mute" => if let Some(v) = tab.view() { webkit::prelude::WebViewExt::set_is_muted(&v, !webkit::prelude::WebViewExt::is_muted(&v)) },
            "sleep" if !self.on_screen(tab) => {
                glib::spawn_future_local(self.clone().put_to_sleep(tab.clone()));
            }
            "beside" => if let Some(front) = self.active() { self.join(&front, tab, 0.5, true); },
            "separate" => self.separate(tab, true),
            "window" => self.tear_off(tab),
            "close-below" => {
                let at = self.tabs.get().iter().position(|t| is(t, tab));
                let below = self.tabs.get().split_off(at.map_or(0, |i| i + 1));
                below.iter().filter(|t| !t.pinned.get()).for_each(|t| self.close_tab(t));
            }
            "close" => self.close_for_good(tab),
            "site-info" => {
                if !self.active().is_some_and(|a| is(&a, tab)) {
                    self.select(tab);
                }
                self.open_site_card(tab, self.column.anchor_for(tab));
            }
            _ => {}
        }
    }

    // -- side by side ------------------------------------------------------------------------------

    /// Show two tabs side by side. False if they can't be.
    pub fn join(self: &Rc<Self>, first: &Rc<Tab>, second: &Rc<Tab>, ratio: f64, select: bool) -> bool {
        if is(first, second) || !self.has(first) || !self.has(second) {
            return false;
        }
        if first.pinned.get() || second.pinned.get() {
            self.toast("A pinned tab can't be shown beside another");
            return false;
        }
        for t in [first, second] {
            self.separate(t, false);
        }
        for t in [first, second] {
            self.stack.remove(&t.page);
        }
        let pair = Pair::new(first, second, ratio);
        first.pair.set(Some(pair.clone()));
        second.pair.set(Some(pair.clone()));
        self.stack.add_child(&pair);
        // Lined up after the tab in front, whichever of them that is.
        let front = self.active();
        let front = |t: &Rc<Tab>| front.as_ref().is_some_and(|a| is(a, t));
        let (lead, other) = if front(second) { (second, first) } else { (first, second) };
        other.group.set(lead.group.get());
        self.tabs.update(|tabs| {
            tabs.retain(|t| !is(t, other));
            let at = tabs.iter().position(|t| is(t, lead)).map_or(tabs.len(), |i| i + 1);
            tabs.insert(at, other.clone());
        });
        if select {
            self.refresh_rows(true);
            self.select(if front(lead) { lead } else { second });
        }
        true
    }

    /// Take a split apart: two tabs again.
    pub fn separate(self: &Rc<Self>, tab: &Rc<Tab>, refresh: bool) {
        let Some(pair) = tab.pair.get() else { return };
        let tabs = pair.tabs();
        pair.take_apart();
        for t in &tabs {
            t.pair.set(None);
            self.stack.add_child(&t.page);
        }
        if let Some(front) = self.active().filter(|a| tabs.iter().any(|t| is(t, a))) {
            self.stack.set_visible_child(&front.page);
        }
        self.stack.remove(&pair);
        if refresh {
            self.refresh_rows(true);
        }
    }

    /// A new tab beside `tab`, or just a new one where it can't be.
    pub fn open_beside(self: &Rc<Self>, url: &str, tab: &Rc<Tab>) {
        if !self.has(tab) || tab.pinned.get() {
            self.open_after(url, Some(tab), true);
            return;
        }
        let new = self.open_after(url, Some(tab), false);
        self.join(tab, &new, 0.5, true);
        self.select(&new);
    }

    // -- dragged between windows, and out of them ----------------------------------------------------

    /// The tab under way over this window: one of its own, or another window's that can
    /// live here. None for any other.
    pub fn dragged(self: &Rc<Self>) -> Option<Rc<Tab>> {
        let (w, tab) = self.app.windows.get().iter().find_map(|w| {
            let id = w.column.dragging.get()?;
            Some((w.clone(), w.tabs.get().into_iter().find(|t| t.id == id)?))
        })?;
        let fits = || !self.little && !tab.pinned.get() && w.profile.get().private == self.profile.get().private;
        (Rc::ptr_eq(&w, self) || fits()).then_some(tab)
    }

    /// Take the tab dragged here from another window, to where `onto` is.
    pub fn tab_in(self: &Rc<Self>, id: &str, onto: Option<Line>) -> bool {
        let Some(tab) = self.dragged().filter(|t| t.id.to_string() == id && !self.has(t)) else { return false };
        let w = self;
        glib::timeout_add_local_once(AFTER_DRAG, clone!(#[weak] w, move || w.bring(&tab, onto))); // the row the drag began in goes
        true
    }

    /// A tab of another window into this one, its page as it is. The window it leaves
    /// closes if that was its last.
    pub fn bring(self: &Rc<Self>, tab: &Rc<Tab>, onto: Option<Line>) {
        let Some(old) = tab.window().filter(|o| !Rc::ptr_eq(o, self) && !o.closing.get() && o.has(tab)) else { return };
        if self.closing.get() {
            return;
        }
        old.take_out(tab);
        self.adopt_tab(tab, None);
        match onto {
            Some(Line::Heading(id)) => if let Some(g) = groups_of(&self.tabs.get()).iter().find(|g| g.id == id) { self.put_in(tab, g) },
            Some(Line::Tab(id)) => {
                let rest: Vec<_> = self.tabs.get().into_iter().filter(|t| !is(t, tab)).collect();
                if let Some(at) = rest.iter().position(|t| t.id == id) {
                    self.move_tab(tab, at, rest[at].group.get());
                }
            }
            None => {}
        }
        self.win.present();
        if old.all_tabs().is_empty() {
            old.win.close();
        }
    }

    /// What letting the dragged tab go at x over the page does: its side and the tab it
    /// opens beside, or a window of its own. None for nothing.
    fn drop_place(self: &Rc<Self>, x: f64) -> Option<(Align, Option<Rc<Tab>>)> {
        let (tab, width) = (self.dragged().filter(|t| !t.pinned.get())?, f64::from(self.card.width()));
        let away = !self.has(&tab);
        let apart = |on: bool| on.then_some((Align::Center, None));
        let Some(mut front) = self.active() else { return apart(away) };
        let band = DROP_EDGE.min(width * 0.4);
        let side = match x {
            x if x < band => Align::Start,
            x if x > width - band => Align::End,
            _ => return apart(away || self.tabs.get().len() > 1),
        };
        if is(&front, &tab) {
            // The tab in front goes beside the one before it.
            let mut others = self.tabs.get();
            others.retain(|t| !is(t, &tab) && !t.pinned.get() && t.pair.get().is_none());
            match others.into_iter().max_by(|a, b| a.last_active.get().total_cmp(&b.last_active.get())) {
                Some(other) => front = other,
                None => return apart(away),
            }
        }
        if front.pinned.get() || front.pair.get().is_some() || tab.pair.get().is_some() {
            return apart(away);
        }
        Some((side, Some(front)))
    }

    /// Where a tab dragged out of the column can go.
    pub fn watch_drops(self: &Rc<Self>) {
        let w = self;
        let text = glib::Type::STRING;
        let drop = gtk::DropTarget::new(text, gdk::DragAction::MOVE);
        drop.set_propagation_phase(gtk::PropagationPhase::Capture); // before the page takes it for its own
        drop.connect_accept(clone!(#[weak] w, #[upgrade_or] false, move |_, _| w.dragged().is_some()));
        drop.connect_motion(clone!(#[weak] w, #[upgrade_or] gdk::DragAction::empty(), move |_, x, _| {
            let place = w.drop_place(x);
            w.drop_hint.set_visible(place.is_some());
            if let Some((side, by)) = place {
                let apart = by.is_none();
                w.drop_hint.set_halign(side);
                w.drop_hint.set_valign(if apart { Align::Center } else { Align::Fill });
                w.drop_hint.set_size_request(w.card.width() / 2, if apart { w.card.height() / 2 } else { -1 });
                w.card.queue_allocate();
            }
            gdk::DragAction::MOVE
        }));
        drop.connect_leave(clone!(#[weak] w, move |_| w.drop_hint.set_visible(false)));
        drop.connect_drop(clone!(#[weak] w, #[upgrade_or] false, move |_, _, x, _| {
            w.drop_hint.set_visible(false);
            if let (Some((side, by)), Some(tab)) = (w.drop_place(x), w.dragged()) {
                glib::timeout_add_local_once(AFTER_DRAG, move || {
                    let away = !w.has(&tab);
                    if away {
                        w.bring(&tab, None);
                    }
                    match by {
                        Some(by) if side == Align::Start => drop_beside(&w, &tab, &by),
                        Some(by) => drop_beside(&w, &by, &tab),
                        None if !away => w.tear_off(&tab),
                        None => {}
                    }
                });
            }
            true
        }));
        self.card.add_controller(drop);
        // Anywhere else in the window a dragged tab stays where it was.
        let stay = gtk::DropTarget::new(text, gdk::DragAction::MOVE);
        stay.connect_accept(clone!(#[weak] w, #[upgrade_or] false, move |_, _| w.dragged().is_some()));
        stay.connect_drop(clone!(#[weak] w, #[upgrade_or] false, move |_, id, _, _| {
            w.tab_in(&id.get::<String>().unwrap_or_default(), None);
            true
        }));
        self.root.add_controller(stay);
        // Escape takes the drag out of the window too, but at the very moment it ends.
        let inside = gtk::DropControllerMotion::new();
        inside.connect_enter(clone!(#[weak] w, move |_, _, _| w.drag_left.set(None)));
        inside.connect_leave(clone!(#[weak] w, move |_| w.drag_left.set(Some(std::time::Instant::now()))));
        self.root.add_controller(inside);
    }

    /// Whether the drag is outside the window.
    pub fn left_with_tab(&self) -> bool {
        self.drag_left.get().is_some_and(|t| t.elapsed().as_millis() > 80)
    }

    /// The tab in a new window, its page as it is.
    pub fn tear_off(self: &Rc<Self>, tab: &Rc<Tab>) {
        if !self.has(tab) || self.tabs.get().len() < 2 || tab.pinned.get() {
            return;
        }
        let new = self.app.window(self.profile.get().private, Some(&self.space.get()));
        new.win.set_default_size(self.win.width(), self.win.height());
        self.take_out(tab);
        new.adopt_tab(tab, None);
        new.win.present();
    }
}

fn drop_beside(w: &Rc<Window>, first: &Rc<Tab>, second: &Rc<Tab>) {
    w.join(first, second, 0.5, true);
}

pub type Parked = Held<std::collections::BTreeMap<String, Row>>;
