//! seek://bookmarks: every folder and what is in it, found by a word, and changed
//! in place.

use adw::prelude::*;
use gtk::{gdk, gio, glib, glib::clone, Align};
use seek_core::bookmarks::{from_html, Node, HOME};
use seek_core::history::bare;
use std::rc::{Rc, Weak};

use crate::actions::later;
use crate::ask::sure;
use crate::marks::{editor, let_go, open_folder};
use crate::pages::{Here, Page};
use crate::plate::{self, Line, Listed};
use crate::profile::Marks;
use crate::tab::Tab;
use crate::window::Window;

const FILE_MOST: i64 = 64 << 20;
const LISTED: usize = 500; // rows at once; the search finds the rest

struct Bookmarks {
    here: Here,
    list: Listed,
    marks: Option<Rc<Marks>>,
}

pub fn make(here: Here) -> Page {
    let page = Rc::new_cyclic(|page: &Weak<Bookmarks>| {
        let act = |act: fn(&Rc<Bookmarks>)| clone!(#[strong] page, move || if let Some(page) = page.upgrade() { act(&page) });
        let ends = [
            plate::pill("New Folder", act(|p| p.new_folder())).upcast(),
            plate::pill("Import…", act(|p| p.here.with(|w, tab| choose_file(w, tab, |_| {})))).upcast(),
            plate::pill("Export…", act(|p| p.export())).upcast(),
        ];
        Bookmarks {
            list: Listed::new("Bookmarks", "Search your bookmarks", &ends, act(|p| p.fill())),
            marks: here.both().map(|(_, tab)| tab.profile.marks()),
            here: here.clone(),
        }
    });
    if let Some(marks) = &page.marks {
        marks.watchers.add(clone!(#[weak] page, #[upgrade_or] false, move |_| {
            later(clone!(#[weak] page, move || page.fill()));
            true
        }));
    }
    Page::new(&here, page.clone(), &page.list.scroller, &page.list.scroller, &page.list.find)
}

impl Bookmarks {
    fn fill(self: &Rc<Self>) {
        if self.list.scroller.is_mapped() {
            self.list.refill(|| self.list_all());
        }
    }

    fn list_all(self: &Rc<Self>) {
        let Some(marks) = &self.marks else { return };
        let kept = marks.all.borrow();
        let looking = !self.list.text().is_empty();
        let mut groups = vec![(None, "Not in a folder".to_string(), kept.tree.as_slice())];
        groups.extend(kept.folders().into_iter().map(|(f, path)| {
            (Some(f), path.iter().copied().chain([f.title.as_str()]).collect::<Vec<_>>().join(" › "), f.children())
        }));
        let (mut left, mut any) = (LISTED, false);
        for (f, name, nodes) in groups {
            let wanted = |n: &&Node| n.url().is_some_and(|u| self.list.wants(&format!("{} {u}", n.title)));
            let items: Vec<_> = nodes.iter().filter(wanted).collect();
            if items.is_empty() && (looking || f.is_none()) {
                continue;
            }
            any = true;
            let card = self.list.group(&name, None);
            let head = card.prev_sibling().and_downcast::<gtk::Box>();
            let id = f.map(|f| f.id.clone());
            if let (Some(f), Some(head)) = (f, &head) {
                head.append(&self.door("tab-new-symbolic", "Open them all in a group", f, open_folder));
                head.append(&self.edit(f));
                head.append(&self.door("user-trash-symbolic", "Delete this folder", f, delete_folder));
            }
            if let Some(head) = &head {
                self.takes(head, clone!(#[strong] id, move |all, n, _| { all.shift(n, id.as_deref(), None); }));
            }
            for n in items.iter().take(left) {
                card.append(&self.row(n));
            }
            left = left.saturating_sub(items.len());
            if items.is_empty() {
                let what = if f.is_some_and(|f| f.title == HOME) { "Fills the grid under a new tab's field" } else { "" };
                let empty = Line::new("Empty", what).row;
                self.takes(&empty, move |all, n, _| { all.shift(n, id.as_deref(), None); });
                card.append(&empty);
            }
            if left == 0 {
                let rest = plate::label("Search to find the rest", "plate-nothing");
                rest.set_halign(Align::Center);
                self.list.groups.append(&rest);
                break;
            }
        }
        if !any {
            self.list.nothing(if looking { "Nothing matches" } else {
                "Bookmark This Page, in a page's ⋮ menu (Ctrl+Shift+D), keeps it here. A folder named Home fills the new tab's grid."
            });
        }
    }

    fn row(self: &Rc<Self>, n: &Node) -> gtk::Box {
        let (row, url) = (gtk::Box::default(), n.url().unwrap_or(""));
        let title = if n.title.is_empty() { bare(url) } else { &n.title };
        let link = self.here.link(&Line::new(title, bare(url)).address().start(&plate::letter(url, &n.title)), url);
        draggable(&link, &format!("mark:{}", n.id));
        let onto = n.id.clone();
        self.takes(&row, move |all, moved, low| {
            let into = all.parent(&onto).map(|f| f.id.clone());
            let there = all.parent(&onto).map_or(all.tree.as_slice(), |f| f.children());
            let at = there.iter().position(|x| x.id == onto).map_or(there.len(), |i| i + usize::from(low));
            let before = there.get(at).map(|x| x.id.clone());
            if before.as_deref() != Some(moved) {
                all.shift(moved, into.as_deref(), before.as_deref());
            }
        });
        row.append(&link);
        row.append(&self.edit(n));
        let x = self.door("window-close-symbolic", "Delete", n, |w, n| let_go(w, &n.id));
        x.set_margin_end(8);
        row.append(&x);
        row
    }

    fn door(&self, icon: &str, tip: &str, n: &Node, act: fn(&Rc<Window>, &Node)) -> gtk::Button {
        let (here, n) = (self.here.clone(), n.clone());
        plate::door(icon, tip, move || here.with(|w, _| act(w, &n)))
    }

    fn edit(&self, n: &Node) -> gtk::MenuButton {
        let b = gtk::MenuButton::builder().icon_name("document-edit-symbolic").valign(Align::Center).tooltip_text("Edit").build();
        if let Some(inside) = b.first_child() {
            inside.add_css_class("plate-door");
        }
        let pop = gtk::Popover::new();
        b.set_popover(Some(&pop));
        let (here, id) = (self.here.clone(), n.id.clone());
        b.set_create_popup_func(clone!(#[weak] pop, move |_| here.with(|w, _| {
            pop.set_child(Some(&editor(w, &id, None, clone!(#[weak] pop, move || pop.popdown())).0));
        })));
        b
    }

    /// A bookmark is dragged by its row: onto another, to go in front of it or after
    /// it; onto a folder's name, to go in it. act(them, the one let go here, whether on
    /// the lower half).
    fn takes(&self, widget: &impl IsA<gtk::Widget>, act: impl Fn(&mut seek_core::bookmarks::Bookmarks, &str, bool) + 'static) {
        let Some(marks) = self.marks.clone() else { return };
        let act = Rc::new(act);
        dropped_on(widget, "mark:", move |id, low| {
            if marks.all.borrow().by_id(&id).is_some() {
                marks.change(|all| act(all, &id, low));
            }
        });
    }

    fn new_folder(&self) {
        let Some(marks) = &self.marks else { return };
        let home = marks.all.borrow().tree.iter().any(|n| n.is_folder() && n.title == HOME);
        marks.change(|all| all.add(Node::folder(if home { "New Folder" } else { HOME }, vec![]), None));
    }

    fn export(&self) {
        let (Some((w, _)), Some(marks)) = (self.here.both(), &self.marks) else { return };
        let text = marks.all.borrow().to_html(crate::tab::now() as i64);
        let dialog = gtk::FileDialog::builder().title("Export bookmarks").initial_name("bookmarks.html").build();
        dialog.save(Some(&w.win), None::<&gio::Cancellable>, clone!(#[weak] w, move |file| {
            let Ok(file) = file else { return };
            let none = None::<&gio::Cancellable>;
            let name = file.basename().unwrap_or_default();
            match file.replace_contents(text.as_bytes(), None, false, gio::FileCreateFlags::REPLACE_DESTINATION, none) {
                Ok(_) => w.toast(&format!("Saved {}", name.display())),
                Err(e) => w.toast(&format!("Couldn't save it: {}", e.message())),
            }
        }));
    }
}

fn delete_folder(w: &Rc<Window>, f: &Node) {
    fn pages(n: &Node) -> usize {
        n.children().iter().map(|x| if x.is_folder() { pages(x) } else { 1 }).sum()
    }
    let n = pages(f);
    if n == 0 {
        return let_go(w, &f.id);
    }
    let text = format!("The {n} bookmark{} in it go too. This can't be undone.", if n == 1 { "" } else { "s" });
    let (marks, id) = (w.profile.get().marks(), f.id.clone());
    sure(&w.win, &format!("Delete “{}”?", f.title), &text, "Delete", move || drop(marks.change(|all| all.remove(&id))));
}

/// It can be dragged, as `what`.
pub fn draggable(widget: &impl IsA<gtk::Widget>, what: &str) {
    let content = gdk::ContentProvider::for_value(&what.to_value());
    // Before the button takes the press for its own.
    let source = gtk::DragSource::builder().actions(gdk::DragAction::MOVE).content(&content).propagation_phase(gtk::PropagationPhase::Capture).build();
    source.connect_drag_begin(|s, _| s.set_icon(s.widget().map(|w| gtk::WidgetPaintable::new(Some(&w))).as_ref(), 20, 20));
    widget.add_controller(source);
}

/// act(the id, whether on its lower half) for a drag of that kind let go here, once
/// it is over: the rows are made anew.
pub fn dropped_on(widget: &impl IsA<gtk::Widget>, kind: &'static str, act: impl Fn(String, bool) + 'static) {
    let act = Rc::new(act);
    let target = gtk::DropTarget::new(glib::Type::STRING, gdk::DragAction::MOVE);
    target.connect_drop(move |t, value, _, y| {
        let Some(id) = value.get::<String>().ok().and_then(|v| v.strip_prefix(kind).map(String::from)) else { return false };
        let low = t.widget().is_some_and(|w| y > f64::from(w.height()) / 2.0);
        let act = act.clone();
        glib::timeout_add_local_once(crate::column::AFTER_DRAG, move || act(id, low));
        true
    });
    widget.add_controller(target);
}

/// Bookmarks from an HTML file, as every browser exports them. done(what is said).
pub fn choose_file(w: &Rc<Window>, tab: &Rc<Tab>, done: impl FnOnce(&str) + 'static) {
    let (dialog, marks) = (gtk::FileDialog::builder().title("Bookmarks file (HTML)").build(), tab.profile.marks());
    let none = None::<&gio::Cancellable>;
    dialog.open(Some(&w.win), none, clone!(#[weak] w, move |file| {
        let Ok(file) = file else { return };
        let none = None::<&gio::Cancellable>;
        let size = file.query_info("standard::size", gio::FileQueryInfoFlags::NONE, none).map(|i| i.size());
        if size.is_ok_and(|s| s > FILE_MOST) {
            return w.toast("That file is too big to be bookmarks");
        }
        let Ok((data, _)) = file.load_contents(none) else { return w.toast("Seek can't read that file") };
        let (new, had) = marks.change(|all| all.merge(from_html(&String::from_utf8_lossy(&data)), Some("file")));
        let said = if new + had > 0 { plate::came(new, had, "bookmark") } else { "There are no bookmarks in that file".into() };
        w.toast(&said);
        done(&said);
    }));
}
