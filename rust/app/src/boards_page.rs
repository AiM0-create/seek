//! seek://boards: every board, and seek://boards/ID: one of them, its links, videos,
//! pictures and notes in columns. Only the pictures in sight are in memory.

use adw::prelude::*;
use gtk::{gdk, gio, glib, glib::clone, graphene, pango, Align, Orientation};
use seek_core::boards::{kind_of, Board, Item};
use seek_core::{address, history::bare};
use std::cell::RefCell;
use std::collections::HashMap;
use std::path::PathBuf;
use std::rc::{Rc, Weak};

use crate::actions::later;
use crate::ask::sure;
use crate::board_looks::{thumb, Folder, Masonry, Shape};
use crate::boards::Shelf;
use crate::bookmarks_page::{draggable, dropped_on};
use crate::marks::is_web;
use crate::menu::Menu;
use crate::pages::{Here, Page};
use crate::timer::Timer;
use crate::window::Window;
use crate::{grab, plate, skins};

const LOOK_MS: u64 = 40; // after scrolling, before the pictures that came in sight are read
const TALL: f64 = 2.2; // a taller picture is cut
const FILE_MOST: i64 = 30 << 20;
const HINT: &str = "Paste a link or write a note above, drop pictures here, or choose Save to a Board in a page's ⋮ menu (Ctrl+Shift+S).";

struct Boards {
    here: Here,
    shelf: Rc<Shelf>,
    open: String, // the board's id, or ""
    root: gtk::Box,
    body: gtk::Box,
    scroller: gtk::ScrolledWindow,
    grid: Masonry,
    none: gtk::Label,
    name: gtk::Label,
    find: gtk::SearchEntry,
    look: Timer,
    shapes: RefCell<Vec<Shape>>,
    /// The pictures on screen go on in the new cards: read again, they'd blink.
    shown: RefCell<HashMap<PathBuf, gdk::Paintable>>,
}

pub fn make(here: Here) -> Page {
    let open = here.url.split_once("://").and_then(|u| u.1.trim_matches('/').split_once('/')).map_or(String::new(), |x| x.1.into());
    let shelf = here.app().expect("a page is in a window").boards();
    let page = Rc::new_cyclic(|page: &Weak<Boards>| {
        let body = plate::vbox("plate-column", 18);
        let scroller = plate::column(&body, 1240);
        let root = plate::vbox("", 0);
        root.append(&scroller);
        let find = plate::hunt("Find on this board", clone!(#[strong] page, move || if let Some(page) = page.upgrade() { page.fill() }));
        let none = plate::words("", "plate-nothing");
        none.set_halign(Align::Center);
        none.set_justify(gtk::Justification::Center);
        let name = plate::label(if open.is_empty() { "Boards" } else { "" }, "plate-heading");
        name.set_hexpand(true);
        Boards {
            here: here.clone(),
            shelf: shelf.clone(),
            open: open.clone(),
            root,
            body,
            scroller,
            grid: Masonry::new(),
            none,
            name,
            find,
            look: Timer::default(),
            shapes: RefCell::default(),
            shown: RefCell::default(),
        }
    });
    page.build();
    shelf.watchers.add(clone!(#[weak] page, #[upgrade_or] false, move |_| {
        later(clone!(#[weak] page, move || page.fill()));
        true
    }));
    let (root, scroller, find) = (page.root.clone(), page.scroller.clone(), page.find.clone());
    let alone = page.open.is_empty(); // nothing to look for among them
    let mut page = Page::new(&here, page, &root, &scroller, &find);
    if alone {
        page.find = None;
    }
    page
}

impl Boards {
    fn board(&self) -> Option<Board> {
        self.shelf.all.borrow().get(&self.open).cloned()
    }

    fn build(self: &Rc<Self>) {
        let page = self;
        let act = |act: fn(&Rc<Boards>)| clone!(#[weak] page, move || act(&page));
        let head = gtk::Box::new(Orientation::Horizontal, 8);
        self.body.append(&head);
        if self.open.is_empty() {
            head.append(&self.name);
            head.append(&plate::main_pill("New Board…", act(|p| p.new_board())));
        } else {
            head.append(&plate::door("go-previous-symbolic", "All boards", act(|p| p.go(""))));
            head.append(&self.name);
            let skin = plate::door("applications-graphics-symbolic", "Folder's colour and pattern", || {});
            skin.connect_clicked(clone!(#[weak] page, move |b| page.dress(&page.open, b, f64::from(b.width()) / 2.0, b.height().into())));
            head.append(&skin);
            head.append(&plate::door("document-edit-symbolic", "Rename", act(|p| p.rename())));
            head.append(&plate::door("user-trash-symbolic", "Delete this board", act(|p| p.delete())));
            let row = gtk::Box::new(Orientation::Horizontal, 8);
            let entry = gtk::Entry::builder().placeholder_text("Paste a link, or write a note").hexpand(true).build();
            entry.connect_activate(clone!(#[weak] page, move |e| if page.put(&e.text()) { e.set_text("") }));
            row.append(&entry);
            row.append(&plate::pill("Add a Picture…", act(|p| p.choose())));
            row.append(&self.find);
            self.body.append(&row);
            let keys = gtk::EventControllerKey::builder().propagation_phase(gtk::PropagationPhase::Capture).build();
            keys.connect_key_pressed(clone!(#[weak] page, #[upgrade_or] glib::Propagation::Proceed, move |_, key, _, held| page.key(key, held)));
            self.root.add_controller(keys);
            self.takes_drops();
        }
        self.body.append(&self.grid);
        self.body.append(&self.none);
        let at = self.scroller.vadjustment();
        at.connect_value_changed(clone!(#[weak] page, move |_| page.look()));
        at.connect_changed(clone!(#[weak] page, move |_| page.look()));
        self.root.connect_map(clone!(#[weak] page, move |_| page.fill()));
        self.root.connect_unmap(clone!(#[weak] page, move |_| page.shapes.borrow().iter().for_each(|s| s.show(false))));
    }

    /// To a board, or to all of them, in this tab.
    fn go(&self, to: &str) {
        let url = format!("seek://boards{}{to}", if to.is_empty() { "" } else { "/" });
        self.here.soon(move |w, tab| w.visit(tab, &url));
    }

    fn toast(&self, text: &str) {
        self.here.with(|w, _| w.toast(text));
    }

    // -- the pictures in sight ---------------------------------------------------------

    fn look(self: &Rc<Self>) {
        if !self.look.is_running() {
            let page = self;
            self.look.start(LOOK_MS, clone!(#[weak] page, move || page.see()));
        }
    }

    fn see(&self) {
        if !self.root.is_mapped() {
            return;
        }
        // From where the scroll is, not where it was last drawn: that can be a frame behind.
        let (tall, top) = (self.scroller.height() as f32, self.scroller.vadjustment().value() as f32);
        for s in self.shapes.borrow().iter().filter(|s| s.height() > 0) {
            let near = s.compute_bounds(&self.body).is_some_and(|r| {
                let y = r.y() - top;
                y < tall * 1.5 && y + r.height() > -tall * 0.5
            });
            s.show(near);
        }
    }

    fn shape(&self, item: &Item, shape: Option<f64>) -> Shape {
        let own = if item.size.0 > 0 && item.size.1 > 0 { item.size.1 as f64 / item.size.0 as f64 } else { 0.75 };
        let s = Shape::new(self.shelf.all.borrow().small(item), shape.unwrap_or(own.min(TALL)), 0);
        s.set_paintable(s.path().and_then(|p| self.shown.borrow().get(&p).cloned()).as_ref());
        self.shapes.borrow_mut().push(s.clone());
        s
    }

    // -- filling -------------------------------------------------------------------------

    fn fill(self: &Rc<Self>) {
        if !self.root.is_mapped() {
            return;
        }
        let shown = self.shapes.take().iter().filter_map(|s| Some((s.path()?, s.paintable()?))).collect();
        self.shown.replace(shown);
        self.grid.clear();
        let said = match self.board() {
            _ if self.open.is_empty() => {
                let all = self.shelf.all.borrow().list.clone();
                all.iter().for_each(|b| self.grid.add(&self.tile(b)));
                if all.is_empty() {
                    "A board keeps links, videos, pictures and notes for a project. Make one here, or choose Save to a Board in a page's ⋮ menu \
                     (Ctrl+Shift+S)."
                } else {
                    ""
                }
            }
            None => "This board isn't here any more.",
            Some(board) => {
                self.name.set_label(&board.title);
                self.here.with(|w, tab| if tab.title.get() != board.title {
                    tab.title.set(board.title.clone());
                    w.changed(tab);
                });
                let words = self.find.text().to_lowercase();
                let wanted = |i: &&Item| {
                    let all = format!("{} {} {}", i.title, i.url, i.note).to_lowercase();
                    words.split_whitespace().all(|w| all.contains(w))
                };
                let items: Vec<_> = board.items.iter().filter(wanted).collect();
                items.iter().for_each(|i| self.grid.add(&self.card(i)));
                if !items.is_empty() { "" } else if words.trim().is_empty() { HINT } else { "Nothing matches" }
            }
        };
        self.none.set_label(said);
        self.none.set_visible(!said.is_empty());
        self.shown.borrow_mut().clear();
        self.look();
    }

    /// A board among the others: a folder its pictures come up from.
    fn tile(self: &Rc<Self>, board: &Board) -> gtk::Button {
        let shapes = board.items.iter().filter(|i| !i.pic.is_empty()).take(2).map(|i| self.shape(i, Some(Folder::PICTURE))).collect();
        let (n, words) = (board.items.len(), plate::vbox("folder-words", 1));
        words.append(&plate::label(&board.title, "plate-title"));
        let count = if n == 0 { "Empty".into() } else { format!("{n} item{}", if n == 1 { "" } else { "s" }) };
        words.append(&plate::label(&count, "plate-detail"));
        let glass = self.here.app().filter(|a| a.is_on("glass")).map_or(0.0, |a| a.number("glass_strength") as f64 / 100.0);
        let folder = Folder::new(shapes, &words, &board.skin, glass);
        let holder = plate::vbox("board-tile", 0);
        holder.append(&folder);
        let b = gtk::Button::builder().child(&holder).css_classes(["board-button"]).build();
        if board.title.chars().count() > 24 {
            b.set_tooltip_text(Some(&board.title));
        }
        let (page, id) = (self, board.id.clone());
        b.connect_clicked(clone!(#[weak] page, #[strong] id, move |_| page.go(&id)));
        let over = gtk::EventControllerMotion::new();
        over.connect_enter(clone!(#[weak] folder, move |_, _, _| folder.fan(true)));
        over.connect_leave(clone!(#[weak] folder, move |_| folder.fan(false)));
        b.add_controller(over);
        dropped_on(&b, "pin:", clone!(#[weak] page, #[strong] id, move |moved, _| page.shelf.change(|all| all.shift(&moved, &id, None))));
        let press = gtk::GestureClick::builder().button(3).build();
        press.connect_pressed(clone!(#[weak] page, #[strong] id, move |g, _, x, y| if let Some(by) = g.widget() { page.dress(&id, &by, x, y) }));
        b.add_controller(press);
        b
    }

    /// The folder's skin, chosen beside it. On the page, not the folder: that is made
    /// anew at each choice.
    fn dress(self: &Rc<Self>, id: &str, by: &impl IsA<gtk::Widget>, x: f64, y: f64) {
        let Some(skin) = self.shelf.all.borrow().get(id).map(|b| b.skin.clone()) else { return };
        let at = by.compute_point(&self.root, &graphene::Point::new(x as f32, y as f32)).map_or((0, 0), |p| (p.x() as i32, p.y() as i32));
        let (shelf, id) = (self.shelf.clone(), id.to_string());
        let child = skins::picker(&skin, move |skin| shelf.change(|all| all.dress(&id, skin)));
        self.pop(gdk::Rectangle::new(at.0, at.1, 1, 1), &child).popup();
    }

    fn pop(&self, at: gdk::Rectangle, child: &impl IsA<gtk::Widget>) -> gtk::Popover {
        let pop = gtk::Popover::builder().pointing_to(&at).child(child).build();
        pop.set_parent(&self.root);
        pop.connect_closed(|p| later(clone!(#[weak] p, move || p.unparent())));
        pop
    }

    /// What a card shows, by what it is.
    fn face(self: &Rc<Self>, item: &Item) -> gtk::Box {
        let linked = item.kind == "link" || item.kind == "video";
        let title = if item.title.is_empty() && linked { bare(&item.url).trim_end_matches('/') } else { &item.title };
        let words = plate::vbox("board-words", 2);
        if !title.is_empty() {
            let t = plate::words(title, "plate-title");
            t.set_lines(3);
            t.set_ellipsize(pango::EllipsizeMode::End);
            words.append(&t);
        }
        if !item.url.is_empty() {
            words.append(&plate::label(bare(&item.url).split('/').next().unwrap_or(""), "plate-detail"));
        }
        let note = (!item.note.is_empty()).then(|| plate::words(&item.note, "board-note"));
        if item.kind == "note" {
            let paper = plate::vbox("board-paper", 10);
            paper.append(&note.unwrap_or_else(|| plate::label("Empty note", "plate-detail")));
            let day = glib::DateTime::from_unix_local(item.when).ok().filter(|_| item.when > 0).and_then(|d| d.format("%-d %B %Y").ok());
            if let Some(day) = day {
                paper.append(&plate::label(&day, "plate-detail"));
            }
            return paper;
        }
        if item.pic.is_empty() {
            let (paper, row) = (plate::vbox("board-paper", 8), gtk::Box::new(Orientation::Horizontal, 11));
            let (small, holder) = thumb(title, None);
            if let Some(holder) = holder {
                self.here.with(|_, tab| tab.profile.favicon(&item.url, clone!(#[weak] holder, move |icon| {
                    holder.set_center_widget(Some(&gtk::Image::builder().paintable(&icon).pixel_size(18).build()));
                })));
            }
            row.append(&small);
            words.remove_css_class("board-words");
            words.set_valign(Align::Center);
            words.set_hexpand(true);
            row.append(&words);
            paper.append(&row);
            if let Some(note) = note {
                paper.append(&note);
            }
            return paper;
        }
        let over = gtk::Overlay::builder().child(&self.shape(item, None)).overflow(gtk::Overflow::Hidden).css_classes(["board-image"]).build();
        let all = plate::vbox("", 0);
        all.append(&over);
        if item.kind == "picture" {
            if words.first_child().is_some() {
                // Over the picture, while the pointer is.
                words.add_css_class("board-caption");
                words.set_valign(Align::End);
                over.add_overlay(&words);
            }
            if let Some(note) = note {
                note.add_css_class("board-words");
                all.append(&note);
            }
            return all;
        }
        let (icon, class, at) = if item.kind == "video" {
            ("media-playback-start-symbolic", "board-play", Align::Center)
        } else {
            ("go-next-symbolic", "board-arrow", Align::End)
        };
        over.add_overlay(&gtk::Image::builder().icon_name(icon).halign(at).valign(at).css_classes([class]).build());
        if let Some(note) = note {
            words.append(&note);
        }
        all.append(&words);
        all
    }

    /// One thing on the board.
    fn card(self: &Rc<Self>, item: &Item) -> gtk::Overlay {
        let b = gtk::Button::builder().child(&self.face(item)).css_classes(["board-button"]).build();
        let page = self;
        b.connect_clicked(clone!(#[weak] page, #[strong] item, move |b| page.using(&item, b)));
        let aside = gtk::GestureClick::builder().button(2).build();
        aside.connect_released(clone!(#[weak] page, #[strong(rename_to = url)] item.url, move |_, _, _, _| page.open_url(&url, false)));
        b.add_controller(aside);
        draggable(&b, &format!("pin:{}", item.id));
        dropped_on(&b, "pin:", clone!(#[weak] page, #[strong(rename_to = onto)] item.id, move |moved, _| {
            page.shelf.change(|all| all.shift(&moved, &page.open, Some(&onto)));
        }));
        let over = gtk::Overlay::builder().child(&b).css_classes(["board-pin"]).build();
        over.add_overlay(&self.more(item, &b));
        over
    }

    fn more(self: &Rc<Self>, item: &Item, card: &gtk::Button) -> gtk::MenuButton {
        let more = gtk::MenuButton::builder().icon_name("view-more-symbolic").halign(Align::End).valign(Align::Start).tooltip_text("More").build();
        more.add_css_class("board-more");
        let menu = Menu::new();
        more.set_popover(Some(&menu.popover));
        let (page, item) = (self, item.clone());
        more.set_create_popup_func(clone!(#[weak] page, #[weak] card, move |_| {
            menu.empty();
            if !item.url.is_empty() {
                menu.item("Open the Page", "", clone!(#[weak] page, #[strong(rename_to = url)] item.url, move || page.open_url(&url, true)));
            }
            if item.kind == "picture" {
                menu.item("Open the Picture", "", clone!(#[weak] page, #[weak] card, #[strong] item, move || page.using(&item, &card)));
            }
            menu.item("Edit…", "", clone!(#[weak] page, #[weak] card, #[strong] item, move || page.edit(&item, &card)));
            let boards = page.shelf.all.borrow();
            let others: Vec<_> = boards.list.iter().filter(|b| b.id != page.open).take(12).collect();
            if !others.is_empty() {
                menu.line();
            }
            for b in others {
                let (id, to) = (item.id.clone(), b.id.clone());
                menu.item(&format!("Move to {}", b.title), "", clone!(#[weak] page, move || {
                    page.shelf.change(|all| all.shift(&id, &to, None));
                }));
            }
            menu.line();
            menu.item("Remove", "", clone!(#[weak] page, #[strong] item, move || page.take_out(&item)));
        }));
        more
    }

    // -- what can be done -------------------------------------------------------------------

    fn new_board(self: &Rc<Self>) {
        let page = self;
        self.here.with(|w, _| ask_name(w, "New Board", "", "Make", clone!(#[weak] page, move |name| {
            let id = page.shelf.change(|all| all.add_board(&name));
            page.go(&id);
        })));
    }

    fn open_url(&self, url: &str, select: bool) {
        if !url.is_empty() {
            let url = url.to_string();
            self.here.soon(move |w, tab| drop(w.open_after(&url, Some(tab), select)));
        }
    }

    fn using(self: &Rc<Self>, item: &Item, by: &gtk::Button) {
        match item.kind.as_str() {
            "note" => self.edit(item, by),
            "video" => self.here.with(|w, tab| w.peek_at(&item.url, tab)), // over the board, which stays where it was
            "picture" => {
                if let Some(path) = self.shelf.all.borrow().whole(item) {
                    self.open_url(&gio::File::for_path(path).uri(), true);
                }
            }
            _ => self.open_url(&item.url, true),
        }
    }

    /// The title and note of an item. Enter in a title keeps it.
    fn edit(self: &Rc<Self>, item: &Item, by: &gtk::Button) {
        let all = plate::vbox("plate-edit", 8);
        let title = (item.kind != "note").then(|| gtk::Entry::builder().text(&item.title).placeholder_text("Title").width_chars(30).build());
        if let Some(title) = &title {
            all.append(title);
        }
        let note = gtk::TextView::builder().wrap_mode(gtk::WrapMode::WordChar).accepts_tab(false).build();
        note.buffer().set_text(&item.note);
        let field = gtk::ScrolledWindow::builder().child(&note).hscrollbar_policy(gtk::PolicyType::Never).propagate_natural_height(true);
        let field = field.min_content_height(90).max_content_height(320).width_request(300).css_classes(["board-note-edit"]);
        all.append(&field.build());
        let at = by.compute_bounds(&self.root).map_or((0, 0, 1), |r| (r.x() as i32, r.y() as i32, r.width() as i32));
        let pop = self.pop(gdk::Rectangle::new(at.0, at.1, at.2, 40), &all);
        let (shelf, id) = (self.shelf.clone(), item.id.clone());
        let save = clone!(#[weak] pop, #[weak] note, #[strong] title, move || {
            let buffer = note.buffer();
            let text = buffer.text(&buffer.start_iter(), &buffer.end_iter(), false).trim().to_string();
            pop.popdown();
            shelf.change(|all| all.edit(&id, |i| {
                i.note = text;
                if let Some(title) = &title {
                    i.title = title.text().trim().into();
                }
            }));
        });
        if let Some(title) = &title {
            title.connect_activate(clone!(#[strong] save, move |_| save()));
        }
        let foot = plate::main_pill("Save", save);
        foot.set_halign(Align::End);
        all.append(&foot);
        pop.popup();
        note.grab_focus();
    }

    fn take_out(&self, item: &Item) {
        let (shelf, id) = (self.shelf.clone(), item.id.clone());
        let go = move || shelf.change(|all| all.take_out(&id));
        if item.kind != "note" && item.kind != "picture" && item.note.is_empty() {
            return go();
        }
        self.here.with(|w, _| sure(&w.win, "Remove it from the board?", "It is kept nowhere else. This can't be undone.", "Remove", go));
    }

    fn rename(&self) {
        let Some(board) = self.board() else { return };
        let shelf = self.shelf.clone();
        self.here.with(|w, _| ask_name(w, "Rename Board", &board.title, "Rename", move |name| { shelf.change(|all| all.rename(&board.id, &name)); }));
    }

    fn delete(self: &Rc<Self>) {
        let Some(board) = self.board() else { return };
        let (page, n) = (self, board.items.len());
        let go = clone!(#[weak] page, move || {
            page.go("");
            page.shelf.change(|all| all.remove(&page.open));
        });
        if n == 0 {
            return go();
        }
        let text = format!("The {n} item{} on it go too, with their pictures. This can't be undone.", if n == 1 { "" } else { "s" });
        self.here.with(|w, _| sure(&w.win, &format!("Delete “{}”?", board.title), &text, "Delete", go));
    }

    // -- putting things on it -------------------------------------------------------------------

    /// A link where `text` is an address, a note where it isn't.
    fn put(&self, text: &str) -> bool {
        let text = text.trim();
        if text.is_empty() || self.board().is_none() {
            return false;
        }
        let url = address::parse(text).map(|u| if u.contains("://") { u } else { format!("https://{u}") }).filter(|u| is_web(u));
        let item = match &url {
            Some(url) => Item { kind: kind_of(url).into(), url: url.clone(), ..Default::default() },
            None => Item { kind: "note".into(), note: text.into(), ..Default::default() },
        };
        match self.shelf.put(&self.open, item) {
            Some((id, true)) if url.is_some() => grab::fetch(&self.shelf, &id),
            Some((_, false)) => self.toast("It's on this board already"),
            _ => {}
        }
        true
    }

    fn put_picture(self: &Rc<Self>, data: Vec<u8>) {
        let page = self.clone();
        glib::spawn_future_local(async move {
            match grab::keep(page.shelf.folder(), data).await {
                Some((pic, size)) => drop(page.shelf.put(&page.open, Item { kind: "picture".into(), pic, size, ..Default::default() })),
                None => page.toast("Seek can't read that picture"),
            }
        });
    }

    /// One dropped or chosen: a picture of yours, or something from a page.
    fn put_file(self: &Rc<Self>, file: &gio::File) {
        let uri = file.uri();
        if is_web(&uri) && !uri.starts_with("file:") {
            self.put(&uri);
            return;
        }
        let what = file.query_info("standard::size,standard::content-type", gio::FileQueryInfoFlags::NONE, None::<&gio::Cancellable>);
        let good = |i: gio::FileInfo| i.size() <= FILE_MOST && i.content_type().is_some_and(|t| t.starts_with("image/"));
        if !what.is_ok_and(good) {
            return self.toast("Only pictures up to 30 MB can go on a board");
        }
        let page = self;
        file.load_contents_async(None::<&gio::Cancellable>, clone!(#[weak] page, move |got| match got {
            Ok((data, _)) => page.put_picture(data.to_vec()),
            Err(_) => page.toast("Seek can't read that file"),
        }));
    }

    fn choose(self: &Rc<Self>) {
        let pictures = gtk::FileFilter::new();
        pictures.set_name(Some("Pictures"));
        pictures.add_mime_type("image/*");
        let (page, dialog) = (self, gtk::FileDialog::builder().title("Add pictures").default_filter(&pictures).build());
        self.here.with(|w, _| dialog.open_multiple(Some(&w.win), None::<&gio::Cancellable>, clone!(#[weak] page, move |files| {
            files.iter().flat_map(|f| f.iter::<gio::File>()).flatten().for_each(|f| page.put_file(&f));
        })));
    }

    /// Ctrl+V: a picture anywhere on the page, words where no field takes them.
    fn key(self: &Rc<Self>, key: gdk::Key, held: gdk::ModifierType) -> glib::Propagation {
        use gdk::ModifierType as M;
        if key.to_lower() != gdk::Key::v || !held.contains(M::CONTROL_MASK) || held.contains(M::SHIFT_MASK) {
            return glib::Propagation::Proceed;
        }
        let (page, none) = (self, None::<&gio::Cancellable>);
        let (board, has) = (self.root.clipboard(), self.root.clipboard().formats());
        if has.contains_type(gdk::Texture::static_type()) && !has.contains_type(glib::Type::STRING) {
            board.read_texture_async(none, clone!(#[weak] page, move |got| match got {
                Ok(Some(picture)) => page.put_picture(picture.save_to_png_bytes().to_vec()),
                _ => page.toast("Seek can't read that picture"),
            }));
            return glib::Propagation::Stop;
        }
        if self.root.root().and_then(|r| gtk::prelude::RootExt::focus(&r)).is_some_and(|f| f.is::<gtk::Editable>()) {
            return glib::Propagation::Proceed;
        }
        board.read_text_async(none, clone!(#[weak] page, move |got| if let Ok(Some(text)) = got { page.put(&text); }));
        glib::Propagation::Stop
    }

    /// Pictures and links from other apps, or from a page beside this one.
    fn takes_drops(self: &Rc<Self>) {
        let target = gtk::DropTarget::new(glib::Type::INVALID, gdk::DragAction::COPY);
        target.set_types(&[gdk::FileList::static_type(), gdk::Texture::static_type(), glib::Type::STRING]);
        let page = self;
        target.connect_drop(clone!(#[weak] page, #[upgrade_or] false, move |_, value, _, _| {
            if page.board().is_none() {
                return false;
            }
            if let Ok(files) = value.get::<gdk::FileList>() {
                files.files().iter().for_each(|f| page.put_file(f));
            } else if let Ok(picture) = value.get::<gdk::Texture>() {
                page.put_picture(picture.save_to_png_bytes().to_vec());
            } else {
                return value.get::<String>().is_ok_and(|text| !text.starts_with("pin:") && page.put(&text));
            }
            true
        }));
        self.scroller.add_controller(target);
    }
}

fn ask_name(w: &Rc<Window>, title: &str, text: &str, yes: &str, done: impl FnOnce(String) + 'static) {
    let name = plate::name_entry(text, 80);
    plate::form(&w.win, title, "", &name, yes, Some(&name), move |name| if !name.is_empty() { done(name) });
}
