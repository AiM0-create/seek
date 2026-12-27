//! seek://downloads: what is on its way, and what came.

use adw::prelude::*;
use gtk::{gdk, gio, glib, glib::clone};
use seek_core::{downloads::State, history::bare};
use std::cell::RefCell;
use std::rc::Rc;

use crate::downloads::{launch, Item};
use crate::pages::{Here, Page};
use crate::plate::{self, Line, Listed};
use crate::timer::Timer;

struct Downloads {
    here: Here,
    list: Listed,
    clear: gtk::Button,
    rows: RefCell<Vec<(Rc<Item>, Line, Option<gtk::ProgressBar>)>>,
    shown: RefCell<Option<Vec<(*const Item, State)>>>,
    timer: Timer,
}

pub fn make(here: Here) -> Page {
    let page = Rc::new_cyclic(|page: &std::rc::Weak<Downloads>| {
        let act = |act: fn(&Here)| {
            let here = here.clone();
            move || act(&here)
        };
        let clear = plate::pill("Clear List", act(|here| here.with(|w, _| w.app.forget_downloads())));
        let folders = plate::pill("Folders…", act(|here| here.with(|w, _| crate::folders_card::manage(w))));
        let open = plate::pill("Open Folder", act(|here| here.with(|w, _| {
            let folder = gio::File::for_path(w.app.downloads_folder());
            gtk::FileLauncher::new(Some(&folder)).launch(Some(&w.win), None::<&gio::Cancellable>, |_| {});
        })));
        let fill = clone!(#[strong] page, move || if let Some(page) = page.upgrade() { page.fill() });
        let list = Listed::new("Downloads", "Search your downloads", &[clear.clone().upcast(), folders.upcast(), open.upcast()], fill);
        Downloads { here: here.clone(), list, clear, rows: RefCell::default(), shown: RefCell::default(), timer: Timer::default() }
    });
    if let Some(app) = here.app() {
        let page = Rc::downgrade(&page);
        app.downloads.watchers.add(move |_| page.upgrade().map(|p| p.fill()).is_some());
    }
    page.list.scroller.connect_unmap(clone!(#[weak] page, move |_| page.timer.stop()));
    Page::new(&here, page.clone(), &page.list.scroller, &page.list.scroller, &page.list.find)
}

impl Downloads {
    fn fill(self: &Rc<Self>) {
        let Some(app) = self.here.app().filter(|_| self.list.scroller.is_mapped()) else { return };
        let wanted = |i: &Rc<Item>| !i.private && self.list.wants(&format!("{} {}", i.is.borrow().name, i.is.borrow().url));
        let items: Vec<_> = app.downloads.items.get().into_iter().filter(wanted).collect();
        let shown = Some(items.iter().map(|i| (Rc::as_ptr(i), i.state())).collect::<Vec<_>>());
        if *self.shown.borrow() != shown {
            self.shown.replace(shown);
            self.build(&items);
        }
        self.tick();
    }

    /// While something is on its way, how far it is.
    fn tick(self: &Rc<Self>) {
        for (item, line, bar) in self.rows.borrow().iter() {
            let host = bare(&item.is.borrow().url).split('/').next().unwrap_or("").to_string();
            let from = if item.state() == State::Underway { String::new() } else { format!(" · {host}") };
            line.detail.set_label(&format!("{}{from}", item.status()));
            line.detail.set_visible(true);
            match (bar, item.fraction()) {
                (Some(bar), Some(done)) => bar.set_fraction(done),
                (Some(bar), None) => bar.pulse(),
                _ => {}
            }
        }
        if self.rows.borrow().iter().any(|r| r.0.state() == State::Underway) {
            self.timer.start(500, clone!(#[weak(rename_to = page)] self, move || page.tick()));
        }
    }

    fn build(self: &Rc<Self>, items: &[Rc<Item>]) {
        plate::empty(&self.list.groups);
        self.rows.borrow_mut().clear();
        let (now, before): (Vec<_>, Vec<_>) = items.iter().partition(|i| i.state() == State::Underway);
        self.clear.set_sensitive(!before.is_empty());
        if items.is_empty() {
            self.list.nothing(if self.list.text().is_empty() { "Files you download are listed here" } else { "Nothing matches" });
        }
        for (name, some) in [("Current downloads", now), ("Completed", before)] {
            if !some.is_empty() {
                let card = self.list.group(name, None);
                some.into_iter().for_each(|item| card.append(&self.row(item)));
            }
        }
    }

    fn row(self: &Rc<Self>, item: &Rc<Item>) -> gtk::Box {
        let act = |act: fn(&Here, &Rc<Item>)| {
            let (here, item) = (self.here.clone(), item.clone());
            move || act(&here, &item)
        };
        let name = item.is.borrow().name.clone();
        let icon = gio::content_type_get_icon(&gio::content_type_guess(Some(&*name), None::<&[u8]>).0);
        let picture = gtk::Image::builder().gicon(&icon).pixel_size(28).build();
        let mut line = Line::new(&name, &item.status()).start(&picture);
        let mut bar = None;
        if item.state() == State::Underway {
            line = line.end(&plate::pill("Stop", act(|_, i| i.stop())));
            let new = gtk::ProgressBar::builder().margin_top(5).build();
            line.words.append(&new);
            bar = Some(new);
        } else {
            line = if item.is_there() {
                let drag = gtk::DragSource::builder().actions(gdk::DragAction::COPY).build();
                let files = gdk::FileList::from_array(&[gio::File::for_path(&item.is.borrow().path)]);
                drag.set_content(Some(&gdk::ContentProvider::for_value(&files.to_value())));
                line.row.add_controller(drag);
                line.end(&plate::pill("Open", act(|here, i| here.with(|w, _| launch(w, i, false)))))
                    .end(&plate::door("folder-symbolic", "Show in its folder", act(|here, i| here.with(|w, _| launch(w, i, true)))))
            } else {
                let text = if item.state() == State::Done { "Download Again" } else { "Retry" };
                line.end(&plate::pill(text, act(|here, i| again(here, i, false))))
            };
            line = line.end(&plate::door("window-close-symbolic", "Remove from this list", act(|here, i| again(here, i, true))));
        }
        self.rows.borrow_mut().push((item.clone(), line.clone(), bar));
        line.row
    }
}

/// The row goes, so not while its button is still at it.
fn again(here: &Here, item: &Rc<Item>, forget: bool) {
    let (here, item) = (here.clone(), item.clone());
    glib::idle_add_local_once(move || {
        if let Some(app) = here.app() {
            if forget { app.forget_download(&item) } else { app.download_again(&item) }
        }
    });
}
