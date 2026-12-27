//! Bookmarks in the window: the card that keeps a page, a folder opened as a
//! group, every tab kept in one, and the bar above the page (off until it is asked
//! for).

use adw::prelude::*;
use gtk::subclass::prelude::ObjectSubclassIsExt;
use gtk::{gdk, glib, glib::clone, pango, Align, Orientation};
use seek_core::address;
use seek_core::bookmarks::Node;
use seek_core::history::bare;
use std::cell::Cell;
use std::rc::{Rc, Weak};

use crate::actions::later;
use crate::engine::letter;
use crate::held::Held;
use crate::menu::Menu;
use crate::plate;
use crate::profile::Marks;
use crate::tab::Tab;
use crate::window::Window;

const WEB: [&str; 3] = ["http://", "https://", "file://"];
const NAME_MOST: i32 = 22; // letters of a name on the bar
const LIST_H: i32 = 420; // a folder's list, before it scrolls
const GAP: i32 = 2;

pub fn is_web(url: &str) -> bool {
    WEB.iter().any(|s| url.starts_with(s))
}

fn name_of(n: &Node) -> String {
    if n.title.is_empty() { bare(n.url().unwrap_or("")).into() } else { n.title.clone() }
}

/// An empty card hanging from something in `parent`, gone when it closes.
pub fn popover(parent: &impl IsA<gtk::Widget>, at: Option<gdk::Rectangle>) -> gtk::Popover {
    let pop = gtk::Popover::builder().has_arrow(false).build();
    pop.set_parent(parent);
    pop.set_pointing_to(at.as_ref());
    pop.connect_closed(|p| later(clone!(#[weak] p, move || p.unparent())));
    pop
}

/// The name, address and folder of a bookmark or a folder. Nothing is changed until
/// Save, which looks the node up again: a sync may have put another in its place.
/// (the form, its first field)
pub fn editor(w: &Rc<Window>, id: &str, start: Option<&gtk::Button>, done: impl Fn() + Clone + 'static) -> (gtk::Box, gtk::Entry) {
    let marks = w.profile.get().marks();
    let all = plate::vbox("plate-edit", 8);
    let (node, places, now) = {
        let kept = marks.all.borrow();
        let mut places = vec![(None, "Not in a folder".to_string())];
        for (f, path) in kept.folders().iter().filter(|(f, _)| f.id != id) {
            places.push((Some(f.id.clone()), path.iter().copied().chain([f.title.as_str()]).collect::<Vec<_>>().join(" › ")));
        }
        (kept.by_id(id).cloned(), places, kept.parent(id).map(|f| f.id.clone()))
    };
    let node = node.unwrap_or_else(|| Node::folder("", vec![]));
    let title = gtk::Entry::builder().text(&node.title).placeholder_text("Name").width_chars(34).build();
    all.append(&title);
    let url = node.url().map(|u| gtk::Entry::builder().text(u).placeholder_text("Address").build());
    if let Some(url) = &url {
        all.append(url);
    }
    let names: Vec<&str> = places.iter().map(|p| p.1.as_str()).chain(["New Folder…"]).collect();
    let folder = gtk::DropDown::from_strings(&names);
    folder.set_selected(places.iter().position(|p| p.0 == now).unwrap_or(0) as u32);
    all.append(&folder);
    let new = gtk::Entry::builder().placeholder_text("The new folder's name").visible(false).build();
    let last = places.len();
    folder.connect_selected_notify(clone!(#[weak] new, move |f| {
        new.set_visible(f.selected() as usize == last);
        if WidgetExt::is_visible(&new) {
            new.grab_focus();
        }
    }));
    all.append(&new);
    let id = id.to_string();
    let save = clone!(#[weak] w, #[weak] title, #[strong] url, #[weak] folder, #[weak] new, move || {
        let mut to = None;
        if let Some(url) = &url {
            to = address::parse(&url.text()).filter(|u| is_web(u));
            if to.is_none() {
                return url.add_css_class("error");
            }
        }
        let (name, fresh, at) = (title.text().trim().to_string(), new.text().trim().to_string(), folder.selected() as usize);
        done();
        if marks.all.borrow().by_id(&id).is_none() {
            return;
        }
        let moved = marks.change(|all| {
            let into = match places.get(at) {
                Some((place, _)) => place.clone().filter(|p| all.by_id(p).is_some()),
                None => Some(all.add(Node::folder(if fresh.is_empty() { "New Folder" } else { &fresh }, vec![]), None)),
            };
            let moved = into == now || all.shift(&id, into.as_deref(), None);
            if to.is_some() {
                all.last = into;
            }
            all.rename(&id, &name, to.as_deref());
            moved
        });
        if !moved {
            w.toast("A folder can't go inside itself");
        }
    });
    for e in [Some(&title), url.as_ref(), Some(&new)].into_iter().flatten() {
        e.connect_activate(clone!(#[strong] save, move |_| save()));
    }
    let foot = gtk::Box::new(Orientation::Horizontal, 8);
    if let Some(start) = start {
        foot.append(start);
    }
    foot.append(&gtk::Box::builder().hexpand(true).build());
    foot.append(&plate::main_pill("Save", save));
    all.append(&foot);
    (all, title)
}

/// Delete it, and offer it back.
pub fn let_go(w: &Rc<Window>, id: &str) {
    let marks = w.profile.get().marks();
    let Some(was) = marks.change(|all| all.remove(id)) else { return };
    let said = if was.node.is_folder() { "Folder removed" } else { "Bookmark removed" };
    let was = Cell::new(Some(was));
    let undo = move || if let Some(was) = was.take() { drop(marks.change(|all| all.put_back(was))) };
    w.toast_with(said, vec![("Undo", Box::new(undo))]);
}

/// What a folder holds, as a group of tabs. The first one is opened, the others wait
/// asleep until they are looked at.
pub fn open_folder(w: &Rc<Window>, f: &Node) {
    let items: Vec<_> = f.children().iter().filter_map(|n| Some((n.url()?.to_string(), n.title.clone()))).collect();
    if items.is_empty() {
        w.toast("There are no bookmarks in that folder");
    } else {
        w.open_group(&f.title, &items);
    }
}

impl Window {
    /// Keep the page, at once, and show the card that says where. Again on a page that
    /// is kept: its card. With the card there, it goes.
    pub fn bookmark(self: &Rc<Self>, tab: Option<&Rc<Tab>>) {
        let Some(tab) = tab.cloned().or_else(|| self.page_tab()).filter(|t| is_web(&t.url.get())) else { return };
        self.site_card.close();
        if let Some(card) = self.extras.mark_card.take() {
            return card.popdown();
        }
        plate::load_css();
        let (marks, url, title) = (self.profile.get().marks(), tab.url.get(), tab.title.get());
        let known = marks.all.borrow().find(&url).map(|n| n.id.clone());
        let fresh = known.is_none();
        let id = known.unwrap_or_else(|| marks.change(|all| {
            let into = all.last.clone();
            all.add(Node::page(if title.is_empty() { bare(&url) } else { &title }, &url), into.as_deref())
        }));
        if !self.win.is_mapped() {
            return;
        }
        let (pop, w) = (self.hang(&tab), self);
        let remove = plate::pill("Remove", clone!(#[weak] pop, #[weak] w, #[strong] id, move || {
            pop.popdown();
            let_go(&w, &id);
        }));
        let (form, first) = editor(self, &id, Some(&remove), clone!(#[weak] pop, move || pop.popdown()));
        form.prepend(&plate::label(if fresh { "Bookmarked" } else { "In your bookmarks" }, "plate-title"));
        let page = plate::vbox("plate", 0);
        page.append(&form);
        pop.set_child(Some(&page));
        pop.connect_closed(clone!(#[weak] w, move |_| w.extras.mark_card.set(None)));
        self.extras.mark_card.set(Some(pop.clone()));
        pop.popup();
        first.grab_focus();
    }

    /// An empty card hanging from where `tab` is: the bar's site button, or its row.
    pub fn hang(&self, tab: &Rc<Tab>) -> gtk::Popover {
        let button: gtk::Widget = self.bar.site.clone().upcast();
        let anchor = Some(button).filter(|b| b.is_mapped() && self.is_front(tab)).or_else(|| self.column.anchor_for(tab));
        let (rect, side) = self.site_card.place(self, anchor.as_ref().map(|a| (a, self.side_of(a))));
        let pop = popover(&self.root, Some(rect));
        pop.set_position(side);
        pop
    }

    /// Every tab of the row, in a new folder.
    pub fn bookmark_all(self: &Rc<Self>) {
        let tabs: Vec<_> = self.tabs.get().into_iter().filter(|t| is_web(&t.url.get())).collect();
        if tabs.is_empty() {
            return self.toast("There are no pages to bookmark");
        }
        let text = format!("{} page{}, in a new folder", tabs.len(), if tabs.len() == 1 { "" } else { "s" });
        let named = glib::DateTime::now_local().and_then(|t| t.format("Tabs, %-e %B")).unwrap_or("Tabs".into());
        let name = gtk::Entry::builder().text(named).build();
        let w = self;
        plate::form(&self.win, "Bookmark All Tabs", &text, &name, "Save", Some(&name), clone!(#[weak] w, move |name| {
            let page = |t: &Rc<Tab>| Node::page(&t.shown_title(), &t.url.get());
            let folder = Node::folder(if name.is_empty() { "Tabs" } else { &name }, tabs.iter().map(page).collect());
            w.profile.get().marks().change(|all| all.add(folder, None));
            w.toast("Bookmarked");
        }));
    }
}

glib::wrapper! {
    /// The bar's buttons in a line: as many as fit, then a » with the rest.
    pub struct MarksLine(ObjectSubclass<imp::MarksLine>) @extends gtk::Widget, @implements gtk::Accessible, gtk::Buildable, gtk::ConstraintTarget;
}

impl MarksLine {
    fn new(more: &gtk::MenuButton) -> Self {
        let line: Self = glib::Object::new();
        line.set_hexpand(true);
        more.set_parent(&line);
        line.imp().more.set(Some(more.clone()));
        line
    }

    fn fill(&self, buttons: Vec<gtk::Widget>) {
        let own = self.imp();
        own.items.take().iter().for_each(|b| b.unparent());
        for b in &buttons {
            b.insert_before(self, own.more.get().as_ref());
        }
        own.items.set(buttons);
        self.queue_resize();
    }

    /// How many of them fit.
    fn fit(&self) -> usize {
        self.imp().fit.get()
    }
}

mod imp {
    use super::GAP;
    use crate::held::Held;
    use gtk::{glib, graphene, gsk, prelude::*, subclass::prelude::*, Orientation};
    use std::cell::Cell;

    #[derive(Default)]
    pub struct MarksLine {
        pub more: Held<Option<gtk::MenuButton>>,
        pub items: Held<Vec<gtk::Widget>>,
        pub fit: Cell<usize>,
    }

    #[glib::object_subclass]
    impl ObjectSubclass for MarksLine {
        const NAME: &'static str = "SeekMarksLine";
        type Type = super::MarksLine;
        type ParentType = gtk::Widget;
    }

    impl ObjectImpl for MarksLine {
        fn dispose(&self) {
            while let Some(child) = self.obj().first_child() {
                child.unparent();
            }
        }
    }

    impl WidgetImpl for MarksLine {
        fn request_mode(&self) -> gtk::SizeRequestMode {
            gtk::SizeRequestMode::ConstantSize
        }

        fn measure(&self, orientation: Orientation, _for_size: i32) -> (i32, i32, i32, i32) {
            if orientation == Orientation::Horizontal {
                return (0, 0, -1, -1);
            }
            let tall = |w: &gtk::Widget| w.measure(orientation, -1).1;
            let more = self.more.get().map(|m| tall(m.upcast_ref())).unwrap_or(0);
            let tall = self.items.get().iter().map(tall).max().unwrap_or(0).max(more);
            (tall, tall, -1, -1)
        }

        fn size_allocate(&self, width: i32, height: i32, _baseline: i32) {
            let wide = |w: &gtk::Widget| w.measure(Orientation::Horizontal, -1).1;
            let put = |w: &gtk::Widget, x: i32, wide: i32| {
                w.allocate(wide, height, -1, Some(gsk::Transform::new().translate(&graphene::Point::new(x as f32, 0.0))));
            };
            let (items, Some(more)) = (self.items.get(), self.more.get()) else { return };
            let wides: Vec<_> = items.iter().map(wide).collect();
            let end = wide(more.upcast_ref());
            let mut fit = items.len();
            if wides.iter().sum::<i32>() + GAP * items.len() as i32 > width {
                let mut x = 0;
                fit = wides.iter().take_while(|w| {
                    x += **w + GAP;
                    x + end <= width
                }).count();
            }
            self.fit.set(fit);
            let mut x = 0;
            for (i, b) in items.iter().enumerate() {
                b.set_child_visible(i < fit);
                if i < fit {
                    put(b, x, wides[i]);
                    x += wides[i] + GAP;
                }
            }
            more.set_child_visible(fit < items.len());
            if fit < items.len() {
                put(more.upcast_ref(), x, end);
            }
        }
    }
}

/// The bookmarks at the top level, above the page.
pub struct MarksBar {
    pub root: gtk::Box,
    line: MarksLine,
    window: Weak<Window>,
    marks: Held<Option<Rc<Marks>>>,
}

impl MarksBar {
    pub fn new(w: &Rc<Window>) -> Rc<Self> {
        let more = gtk::MenuButton::builder().child(&gtk::Image::from_icon_name("pan-end-symbolic")).tooltip_text("More bookmarks").build();
        let line = MarksLine::new(&more);
        let root = gtk::Box::builder().css_classes(["marks-bar"]).build();
        root.append(&line);
        let bar = Rc::new(Self { root, line, window: Rc::downgrade(w), marks: Held::default() });
        let rest = clone!(#[weak] bar, #[upgrade_or_default] move || {
            let marks = bar.marks.get();
            marks.map(|m| m.all.borrow().tree.iter().skip(bar.line.fit()).cloned().collect()).unwrap_or_default()
        });
        bar.list_in(&more, None, rest);
        bar
    }

    /// Show these bookmarks, and each change of them; None: let go.
    pub fn follow(self: &Rc<Self>, marks: Option<Rc<Marks>>) {
        let same = |a: &Option<Rc<Marks>>, b: &Option<Rc<Marks>>| match (a, b) {
            (Some(a), Some(b)) => Rc::ptr_eq(a, b),
            (None, None) => true,
            _ => false,
        };
        if same(&marks, &self.marks.get()) {
            return;
        }
        self.marks.set(marks.clone());
        let Some(marks) = marks else { return self.line.fill(vec![]) };
        let (bar, these) = (Rc::downgrade(self), Rc::downgrade(&marks));
        marks.watchers.add(move |_| {
            let there = bar.upgrade().filter(|b| b.marks.get().is_some_and(|m| std::ptr::eq(Rc::as_ptr(&m), these.as_ptr())));
            if let Some(bar) = &there {
                let bar = bar.clone();
                later(move || bar.fill()); // what was pressed may be one of them
            }
            there.is_some()
        });
        self.fill();
    }

    fn fill(self: &Rc<Self>) {
        let tree = self.marks.get().map(|m| m.all.borrow().tree.clone()).unwrap_or_default();
        let mut buttons: Vec<gtk::Widget> = tree.iter().map(|n| self.button(n)).collect();
        if buttons.is_empty() {
            let hint = gtk::Label::builder().label("Ctrl+Shift+D keeps the page you're on here").css_classes(["marks-hint"]).build();
            buttons.push(hint.upcast());
        }
        self.line.fill(buttons);
    }

    fn button(self: &Rc<Self>, n: &Node) -> gtk::Widget {
        let face = gtk::Box::new(Orientation::Horizontal, 6);
        let icon = gtk::Box::builder().valign(Align::Center).build();
        face.append(&icon);
        face.append(&gtk::Label::builder().label(name_of(n)).max_width_chars(NAME_MOST).ellipsize(pango::EllipsizeMode::End).build());
        let b: gtk::Widget = match n.url() {
            None => {
                icon.append(&folder_icon());
                let b = gtk::MenuButton::builder().child(&face).build();
                let node = n.clone();
                self.list_in(&b, Some(n.clone()), move || node.children().to_vec());
                b.upcast()
            }
            Some(url) => {
                self.icon(&icon, n);
                let b = gtk::Button::builder().child(&face).tooltip_text(bare(url)).build();
                b.connect_clicked(clone!(#[strong(rename_to = w)] self.window, #[to_owned] url, move |_| {
                    if let Some(w) = w.upgrade() {
                        w.open_here(&url);
                    }
                }));
                self.aside(&b, url, || {});
                b.upcast()
            }
        };
        let right = gtk::GestureClick::builder().button(3).build();
        let bar = self;
        right.connect_pressed(clone!(#[weak] bar, #[strong(rename_to = node)] n.clone(), move |g, _, _, _| {
            if let Some(b) = g.widget() {
                bar.right(&b, &node);
            }
        }));
        b.add_controller(right);
        b
    }

    /// A middle click opens it behind this page.
    fn aside(&self, b: &impl IsA<gtk::Widget>, url: &str, then: impl Fn() + 'static) {
        let aside = gtk::GestureClick::builder().button(2).build();
        aside.connect_released(clone!(#[strong(rename_to = w)] self.window, #[to_owned] url, move |_, _, _, _| {
            if let Some(w) = w.upgrade() {
                w.open_after(&url, w.active().as_ref(), false);
            }
            then();
        }));
        b.add_controller(aside);
    }

    fn icon(&self, holder: &gtk::Box, n: &Node) {
        if let (Some(w), Some(url)) = (self.window.upgrade(), n.url()) {
            icon(&w, holder, url, &n.title);
        }
    }

    /// A list of `nodes()` under the button, made as it opens.
    fn list_in(self: &Rc<Self>, b: &gtk::MenuButton, whole: Option<Node>, nodes: impl Fn() -> Vec<Node> + 'static) {
        let pop = gtk::Popover::builder().has_arrow(false).build();
        b.set_popover(Some(&pop));
        let bar = self;
        b.set_create_popup_func(clone!(#[weak] bar, #[weak] pop, move |_| bar.list(&pop, &nodes(), whole.as_ref())));
    }

    fn list(self: &Rc<Self>, pop: &gtk::Popover, nodes: &[Node], whole: Option<&Node>) {
        let all = plate::vbox("menu-box", 1);
        nodes.iter().for_each(|n| self.line_of(pop, &all, n, 0));
        if let Some(whole) = whole {
            if !nodes.is_empty() {
                all.append(&gtk::Separator::new(Orientation::Horizontal));
            }
            let label = gtk::Label::builder().label("Open All in a Group").xalign(0.0).build();
            let b = gtk::Button::builder().child(&label).css_classes(["flat", "menu-item"]).build();
            b.set_sensitive(nodes.iter().any(|n| !n.is_folder()));
            b.connect_clicked(clone!(#[weak] pop, #[strong(rename_to = w)] self.window, #[strong(rename_to = whole)] whole.clone(), move |_| {
                pop.popdown();
                if let Some(w) = w.upgrade() {
                    open_folder(&w, &whole);
                }
            }));
            all.append(&b);
        }
        let scroll = gtk::ScrolledWindow::builder().propagate_natural_height(true).propagate_natural_width(true).max_content_height(LIST_H);
        pop.set_child(Some(&scroll.hscrollbar_policy(gtk::PolicyType::Never).child(&all).build()));
    }

    fn line_of(&self, pop: &gtk::Popover, all: &gtk::Box, n: &Node, deep: i32) {
        let row = gtk::Box::builder().spacing(8).margin_start(16 * deep).build();
        let icon = gtk::Box::builder().valign(Align::Center).build();
        row.append(&icon);
        row.append(&gtk::Label::builder().label(name_of(n)).xalign(0.0).max_width_chars(44).ellipsize(pango::EllipsizeMode::End).build());
        let Some(url) = n.url() else {
            icon.append(&folder_icon());
            row.add_css_class("marks-folder");
            all.append(&row);
            return n.children().iter().for_each(|x| self.line_of(pop, all, x, deep + 1));
        };
        self.icon(&icon, n);
        let b = gtk::Button::builder().child(&row).css_classes(["flat", "menu-item"]).build();
        b.connect_clicked(clone!(#[weak] pop, #[strong(rename_to = w)] self.window, #[to_owned] url, move |_| {
            pop.popdown();
            if let Some(w) = w.upgrade() {
                w.open_here(&url);
            }
        }));
        self.aside(&b, url, clone!(#[weak] pop, move || pop.popdown()));
        all.append(&b);
    }

    fn right(self: &Rc<Self>, button: &gtk::Widget, n: &Node) {
        let Some(w) = self.window.upgrade() else { return };
        let (menu, bar, id) = (Menu::new(), self, n.id.clone());
        let item = |label: &str, key: &str, act: fn(&Rc<Window>, &Node)| {
            menu.item(label, key, clone!(#[weak] w, #[strong(rename_to = n)] n.clone(), move || act(&w, &n)));
        };
        if n.is_folder() {
            item("Open All in a Group", "", open_folder);
        } else {
            item("Open in New Tab", "", |w, n| drop(w.open_after(n.url().unwrap_or(""), w.active().as_ref(), true)));
        }
        menu.item("Edit…", "", clone!(#[weak] bar, move || bar.edit(&id)));
        if n.children().is_empty() {
            item("Delete", "", |w, n| let_go(w, &n.id));
        }
        menu.line();
        item("All Bookmarks", "Ctrl+Shift+O", |w, _| w.open_page("bookmarks"));
        item("Hide This Bar", "Ctrl+Shift+B", |w, _| w.app.set("bookmarks_bar", false.into()));
        menu.popover.set_parent(&self.root);
        let at = button.compute_bounds(&self.root).map_or((0, 1), |b| (b.x() as i32, b.width() as i32));
        menu.popover.set_pointing_to(Some(&gdk::Rectangle::new(at.0, 0, at.1, self.root.height())));
        menu.popover.connect_closed(|p| later(clone!(#[weak] p, move || p.unparent())));
        menu.popover.popup();
    }

    fn edit(&self, id: &str) {
        let Some(w) = self.window.upgrade() else { return };
        plate::load_css();
        let pop = popover(&self.root, None);
        let page = plate::vbox("plate", 0);
        page.append(&editor(&w, id, None, clone!(#[weak] pop, move || pop.popdown())).0);
        pop.set_child(Some(&page));
        pop.popup();
    }
}

fn folder_icon() -> gtk::Image {
    gtk::Image::builder().icon_name("folder-symbolic").pixel_size(14).build()
}

/// The site's icon; its letter while that isn't known.
pub fn icon(w: &Rc<Window>, holder: &gtk::Box, url: &str, title: &str) {
    let text = letter(url, title).unwrap_or("·".into());
    let first = gtk::Label::builder().label(text).css_classes(["letter"]).width_request(16).height_request(16).build();
    holder.append(&first);
    w.profile.get().favicon(url, clone!(#[weak] holder, #[weak] first, move |picture| if first.parent().is_some() {
        holder.remove(&first);
        holder.append(&gtk::Image::builder().paintable(&picture).pixel_size(16).build());
    }));
}
