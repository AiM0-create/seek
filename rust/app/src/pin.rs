//! Saving to a board from a page: the page itself, or a picture or link of it. The
//! card is after 21st.dev's Save Button (kokonutui, MIT), in Seek's colours.

use adw::prelude::*;
use gtk::{glib, glib::clone, Orientation};
use seek_core::boards::{kind_of, youtube, Item};
use std::rc::Rc;
use webkit::prelude::WebViewExt;

use crate::actions::Offer;
use crate::board_looks::thumb;
use crate::engine::WORLD;
use crate::held::Held;
use crate::tab::Tab;
use crate::window::Window;
use crate::{grab, marks, plate};

// The picture the page gives for itself, else the largest it shows.
const LOOK: &str = r#"(() => {
  const m = document.querySelector('meta[property="og:image"],meta[name="twitter:image"]');
  let at = m && m.content || "", most = 40000;
  if (!at) for (const i of document.images) {
    const size = i.naturalWidth * i.naturalHeight;
    if (size > most && i.currentSrc.startsWith("http")) { most = size; at = i.currentSrc; }
  }
  return at;
})()"#;

impl Window {
    /// Which board: a card with all of them. The page, or a picture or a link of it.
    pub fn save_to_board(self: &Rc<Self>, tab: Option<&Rc<Tab>>, picture: &str, link: &str) {
        let Some(tab) = tab.cloned().or_else(|| self.page_tab()) else { return };
        let url = if link.is_empty() { tab.url.get() } else { link.to_string() };
        if !marks::is_web(&url) {
            return self.toast("Only pages from the web go on a board");
        }
        plate::load_css();
        let shelf = self.app.boards();
        // What is asked for is this page's, wherever the tab goes meanwhile.
        let title = if link.is_empty() { tab.title.get() } else { String::new() };
        let found = Rc::new(Held::<String>::default());
        if picture.is_empty() && link.is_empty() && youtube(&url).is_none() {
            if let Some(view) = tab.view() {
                view.evaluate_javascript(LOOK, Some(WORLD), None, None::<&gtk::gio::Cancellable>, clone!(#[strong] found, move |said| {
                    if let Ok(said) = said {
                        found.set(said.to_str().into());
                    }
                }));
            }
        }
        let pop = self.hang(&tab);
        let (page, all) = (plate::vbox("plate", 0), plate::vbox("save-to", 2));
        let what = if !picture.is_empty() { "picture" } else if !link.is_empty() { "link" } else { "page" };
        all.append(&plate::label(&format!("Save {what} to"), "plate-detail"));
        let note = gtk::Entry::builder().placeholder_text("Add a note").width_chars(30).css_classes(["save-note"]).build();
        let w = self;
        let (address, src, of_link) = (url.clone(), picture.to_string(), !link.is_empty());
        let save = Rc::new(clone!(#[weak] w, #[weak] pop, #[weak] note, #[strong] shelf, move |board: &str| {
            pop.popdown();
            let words = note.text().trim().to_string();
            let Some(name) = shelf.all.borrow().get(board).map(|b| b.title.clone()) else { return };
            let item = Item { kind: kind_of(&address).into(), url: address.clone(), title: title.clone(), note: words, ..Default::default() };
            if !src.is_empty() {
                w.toast(&format!("Saving to {name}…"));
                return w.keep_picture(board, &name, &src, item);
            }
            let Some((id, new)) = shelf.put(board, item) else { return };
            w.toast_with(&if new { format!("Saved to {name}") } else { format!("It's on {name} already") }, vec![w.see(board)]);
            if !new {
                return;
            }
            let at = grab::picture_at(&found.get(), &address);
            if !at.is_empty() {
                grab::with_picture(&shelf, &id, &at);
            } else if of_link || youtube(&address).is_some() {
                grab::fetch(&shelf, &id);
            }
        }));
        let rows = plate::vbox("", 1);
        let (mut first, boards) = (None, shelf.all.borrow());
        for b in boards.offered() {
            let row = gtk::Box::new(Orientation::Horizontal, 10);
            let pic = b.items.iter().find(|i| !i.pic.is_empty()).and_then(|i| boards.small(i));
            row.append(&thumb(&b.title, pic).0);
            let words = plate::vbox("", 0);
            words.set_hexpand(true);
            words.append(&plate::label(&b.title, "plate-title"));
            let n = b.items.len();
            words.append(&plate::label(&if n > 0 { format!("{n} saved") } else { "Empty".into() }, "plate-detail"));
            row.append(&words);
            if picture.is_empty() && b.items.iter().any(|i| i.url == url && i.kind != "picture") {
                row.append(&gtk::Image::builder().icon_name("object-select-symbolic").tooltip_text("It's on this board").build());
            }
            let button = gtk::Button::builder().child(&row).css_classes(["save-row"]).build();
            button.connect_clicked(clone!(#[strong] save, #[strong(rename_to = id)] b.id, move |_| save(&id)));
            rows.append(&button);
            first.get_or_insert((button, b.id.clone()));
        }
        drop(boards);
        if first.is_some() {
            let scroll = gtk::ScrolledWindow::builder().child(&rows).hscrollbar_policy(gtk::PolicyType::Never);
            all.append(&scroll.propagate_natural_height(true).max_content_height(258).build());
        }
        let last = gtk::Box::builder().spacing(10).css_classes(["save-new"]).build();
        let plus = gtk::Image::builder().icon_name("list-add-symbolic").width_request(32).height_request(32).css_classes(["board-plus"]);
        last.append(&plus.build());
        let hint = if first.is_some() { "New board" } else { "Name your first board" };
        let new = gtk::Entry::builder().placeholder_text(hint).hexpand(true).build();
        last.append(&new);
        let make = clone!(#[weak] new, #[strong] save, move || if !new.text().trim().is_empty() {
            let id = shelf.change(|all| all.add_board(&new.text()));
            save(&id);
        });
        let create = plate::main_pill("Create", make.clone());
        create.set_visible(false);
        new.connect_changed(clone!(#[weak] create, move |e| create.set_visible(!e.text().trim().is_empty())));
        new.connect_activate(clone!(#[strong] make, move |_| make()));
        last.append(&create);
        all.append(&last);
        let used = first.as_ref().map(|f| f.1.clone());
        note.connect_activate(clone!(#[weak] new, move |_| match &used {
            Some(id) => save(id),
            None if new.text().trim().is_empty() => drop(new.grab_focus()),
            None => make(),
        }));
        all.append(&note);
        page.append(&all);
        pop.set_child(Some(&page));
        pop.popup();
        // The board used last is one Enter away; a note is there to be clicked.
        match first {
            Some((button, _)) => button.grab_focus(),
            None => new.grab_focus(),
        };
    }

    fn see(self: &Rc<Self>, board: &str) -> Offer {
        let (w, url) = (self, format!("seek://boards/{board}"));
        ("Open Board", Box::new(clone!(#[weak] w, move || {
            w.open_page(&url);
            if let Some(tab) = w.active().filter(|t| t.url.get() != url) {
                w.visit(&tab, &url); // another board was open there
            }
        })))
    }

    fn keep_picture(self: &Rc<Self>, board: &str, name: &str, src: &str, item: Item) {
        let (w, board, name, src) = (self.clone(), board.to_string(), name.to_string(), src.to_string());
        glib::spawn_future_local(async move {
            let shelf = w.app.boards();
            let data = match src.strip_prefix("data:") {
                Some(inside) => inside.split_once(";base64,").map(|x| glib::base64_decode(x.1)),
                None => grab::get(&src, grab::PICTURE_MOST, Some(&item.url)).await.map(|x| x.0),
            };
            let kept = match data.filter(|d| !d.is_empty()) {
                Some(data) => grab::keep(shelf.folder(), data).await,
                None => None,
            };
            let there = shelf.all.borrow().get(&board).is_some();
            match kept.filter(|_| there) {
                Some((pic, size)) => {
                    shelf.put(&board, Item { kind: "picture".into(), pic, size, ..item });
                    w.toast_with(&format!("Saved to {name}"), vec![w.see(&board)]);
                }
                None => w.toast("The site didn't give Seek that picture"),
            }
        });
    }
}
