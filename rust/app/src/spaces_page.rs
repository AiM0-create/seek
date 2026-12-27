//! seek://spaces: every space, in order, and the dialog that makes or changes one.
//! The buttons at the column's foot open the same dialog.

use adw::prelude::*;
use gtk::{gdk, glib, glib::clone};
use seek_core::spaces::{COLOURS, ICONS};
use std::cell::Cell;
use std::rc::{Rc, Weak};

use crate::ask::sure;
use crate::pages::{Here, Page};
use crate::plate::{self, Line, Listed};
use crate::window::Window;

/// Toggles, one of them on; and which that is.
fn choices(buttons: Vec<gtk::ToggleButton>, chosen: usize) -> (gtk::FlowBox, Rc<Cell<usize>>) {
    let flow = gtk::FlowBox::builder().selection_mode(gtk::SelectionMode::None).max_children_per_line(9).min_children_per_line(6).homogeneous(true).build();
    let now = Rc::new(Cell::new(chosen));
    for (i, b) in buttons.iter().enumerate() {
        b.set_group(buttons.first().filter(|_| i > 0));
        b.set_active(i == chosen);
        b.connect_toggled(clone!(#[strong] now, move |b| if b.is_active() { now.set(i) }));
        flow.append(b);
        if let Some(holder) = b.parent() {
            holder.set_focusable(false);
        }
    }
    (flow, now)
}

pub fn swatches(chosen: usize) -> (gtk::FlowBox, Rc<Cell<usize>>) {
    let one = |(i, name): (usize, &&str)| {
        let class = format!("colour-{i}");
        gtk::ToggleButton::builder().tooltip_text(*name).halign(gtk::Align::Center).css_classes(["swatch", &class]).build()
    };
    choices(COLOURS.iter().enumerate().map(one).collect(), chosen)
}

/// A new space, or this one changed.
pub fn edit(w: &Rc<Window>, space: Option<&str>) {
    let app = &w.app;
    let (was, used, count) = {
        let spaces = app.spaces.borrow();
        (space.and_then(|id| spaces.get(id)).cloned(), spaces.list.iter().map(|s| s.icon.clone()).collect::<Vec<_>>(), spaces.list.len())
    };
    let all = plate::vbox("space-edit", 14);
    let name = plate::name_entry(was.as_ref().map_or("", |s| &s.name), 40);
    all.append(&name);

    let theme = gdk::Display::default().map(|d| gtk::IconTheme::for_display(&d));
    let there = |i: &&str| theme.as_ref().is_some_and(|t| t.has_icon(&format!("{i}-symbolic"))) || was.as_ref().is_some_and(|s| s.icon == *i);
    let mut have: Vec<&str> = ICONS.into_iter().filter(there).collect();
    if have.is_empty() {
        have.push(ICONS[0]);
    }
    let button = |i: &&str| {
        let b = gtk::ToggleButton::builder().icon_name(format!("{i}-symbolic")).tooltip_text(i.replace('-', " ")).build();
        b.add_css_class("flat");
        b
    };
    let first = match &was {
        Some(s) => have.iter().position(|i| *i == s.icon),
        None => have.iter().position(|i| !used.iter().any(|u| u == i)),
    };
    let (icons, icon) = choices(have.iter().map(button).collect(), first.unwrap_or(0));
    all.append(&icons);
    let (flow, colour) = swatches(was.as_ref().map_or(0, |s| s.colour));
    all.append(&flow);

    let here = {
        let spaces = app.spaces.borrow();
        spaces.get(&w.space.get()).unwrap_or(&spaces.list[0]).clone()
    };
    let own = Rc::new(Cell::new(true));
    if was.is_none() {
        let said = plate::words("", "plate-detail");
        let say = clone!(#[weak] said, #[strong] own, #[strong(rename_to = name)] here.name, move |place: usize| {
            own.set(place == 0);
            said.set_label(&if place == 0 {
                "Signed out everywhere, with its own history and bookmarks".into()
            } else {
                format!("The same sign-ins, history and bookmarks as {name}")
            });
        });
        say(0);
        all.append(&plate::segmented(&["Its own sign-ins", "Shared"], 0, say));
        all.append(&said);
    }
    let (title, text, yes) = if was.is_some() { ("Edit Space", "", "Save") } else { ("New Space", "A row of tabs of its own", "Create") };
    let done = clone!(#[weak] w, move |name: String| {
        let (app, icon, colour) = (&w.app, have[icon.get()], colour.get());
        match &was {
            Some(was) => app.change_spaces(|all| if let Some(s) = all.list.iter_mut().find(|s| s.id == was.id) {
                s.name = if name.is_empty() { was.name.clone() } else { name };
                s.icon = icon.into();
                s.colour = colour;
            }),
            None => {
                let name = if name.is_empty() { format!("Space {}", count + 1) } else { name };
                let profile = (!own.get()).then_some(here.profile.as_str());
                let made = app.change_spaces(|all| all.add(&name, icon, colour, profile));
                let target = if w.space.get().is_empty() { app.main_window(None) } else { w.clone() };
                target.go_space(&made.id, None);
            }
        }
    });
    plate::form(&w.win, title, text, &all, yes, Some(&name), done);
}

pub fn delete(w: &Rc<Window>, id: &str) {
    let app = &w.app;
    let (space, alone) = {
        let spaces = app.spaces.borrow();
        let Some(space) = spaces.get(id).filter(|_| spaces.several()).cloned() else { return };
        let alone = spaces.using(&space.profile).len() == 1;
        (space, alone)
    };
    let tabs: usize = app.windows.get().iter().map(|w| w.row_of(id).len()).sum();
    let mut text = match tabs {
        0 => String::new(),
        1 => "Its 1 tab closes. ".into(),
        n => format!("Its {n} tabs close. "),
    };
    text += if alone {
        "Its sign-ins, history and bookmarks are erased, as no other space uses them. This can't be undone."
    } else {
        "Its sign-ins, history and bookmarks stay."
    };
    let id = id.to_string();
    sure(&w.win, &format!("Delete “{}”?", space.name), &text, "Delete", clone!(#[strong] app, move || app.delete_space(&id)));
}

struct Spaces {
    here: Here,
    list: Listed,
}

pub fn make(here: Here) -> Page {
    let page = Rc::new_cyclic(|page: &Weak<Spaces>| {
        let new = plate::pill("New Space…", clone!(#[strong] here, move || here.with(|w, _| edit(w, None))));
        let fill = clone!(#[strong] page, move || if let Some(page) = page.upgrade() { page.fill() });
        Spaces { here: here.clone(), list: Listed::new("Spaces", "Search your spaces", &[new.upcast()], fill) }
    });
    if let Some(app) = here.app() {
        app.spaces_watchers.add(clone!(#[weak] page, #[upgrade_or] false, move |_| {
            glib::idle_add_local_once(clone!(#[weak] page, move || page.fill()));
            true
        }));
    }
    page.fill();
    Page::new(&here, page.clone(), &page.list.scroller, &page.list.scroller, &page.list.find)
}

impl Spaces {
    fn fill(self: &Rc<Self>) {
        let Some(app) = self.here.app() else { return };
        plate::empty(&self.list.groups);
        let (spaces, several) = (app.spaces.borrow().list.clone(), app.spaces.borrow().several());
        let text = self.list.text().to_lowercase();
        let mut card = None;
        for (i, s) in spaces.iter().enumerate().filter(|(_, s)| s.name.to_lowercase().contains(&text)) {
            let others: Vec<_> = spaces.iter().filter(|x| x.id != s.id && x.profile == s.profile).map(|x| x.name.as_str()).collect();
            let detail = if others.is_empty() { "Its own sign-ins, history and bookmarks".into() } else { format!("Shares its sign-ins with {}", others.join(", ")) };
            let class = format!("colour-{}", s.colour);
            let icon = gtk::Image::builder().icon_name(format!("{}-symbolic", s.icon)).css_classes([class.as_str(), "space-icon"]).build();
            let mut line = Line::new(&s.name, &detail).start(&icon);
            let door = |icon: &str, tip: &str, act: fn(&Rc<Window>, &str)| {
                let id = s.id.clone();
                plate::door(icon, tip, clone!(#[strong(rename_to = here)] self.here, move || here.with(|w, _| act(w, &id))))
            };
            if several {
                let up = door("go-up-symbolic", "Earlier", |w, id| drop(w.app.change_spaces(|all| all.step(id, false))));
                up.set_sensitive(i > 0);
                let down = door("go-down-symbolic", "Later", |w, id| drop(w.app.change_spaces(|all| all.step(id, true))));
                down.set_sensitive(i + 1 < spaces.len());
                line = line.end(&up).end(&down);
            }
            line = line.end(&door("document-edit-symbolic", "Edit", |w, id| edit(w, Some(id))));
            if several {
                line = line.end(&door("user-trash-symbolic", "Delete…", delete));
            }
            card.get_or_insert_with(|| self.list.group("In the order of Ctrl+Alt+1 to 9", None)).append(&line.row);
        }
        if card.is_none() {
            self.list.nothing("Nothing matches");
        }
    }
}
