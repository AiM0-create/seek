//! What a right click on a page offers, besides what WebKit has.

use gtk::{gio, glib, glib::clone};
use seek_core::address::clean;
use std::rc::Rc;
use webkit::prelude::*;
use webkit::ContextMenuAction as A;

use crate::engine::WORLD;
use crate::tab::Tab;
use crate::window::Window;

fn item(name: &str, label: &str, act: impl Fn() + 'static) -> webkit::ContextMenuItem {
    let action = gio::SimpleAction::new(name, None);
    action.connect_activate(move |_, _| act());
    webkit::ContextMenuItem::from_gaction(&action, label, None)
}

fn is_web(uri: &str) -> bool {
    let uri = uri.to_lowercase();
    uri.starts_with("http://") || uri.starts_with("https://")
}

pub fn fill(w: &Rc<Window>, tab: &Rc<Tab>, menu: &webkit::ContextMenu, hit: &webkit::HitTestResult) {
    let link = hit.link_uri().filter(|_| hit.context_is_link()).map(String::from).unwrap_or_default();
    let picture = hit.image_uri().filter(|_| hit.context_is_image()).map(String::from).unwrap_or_default();
    // The window and the tab as they are when something is chosen.
    let with = |act: fn(&Rc<Window>, &Rc<Tab>, &str), what: &str| {
        let what = what.to_string();
        clone!(#[weak] tab, move || if let Some(w) = tab.window() { act(&w, &tab, &what) })
    };
    for old in menu.items() {
        let place = menu.items().iter().position(|i| *i == old).unwrap_or(0) as i32;
        let instead = |new: &webkit::ContextMenuItem| {
            menu.remove(&old);
            menu.insert(new, place);
        };
        match old.stock_action() {
            A::OpenLinkInNewWindow if !link.is_empty() => {
                if !is_web(&link) {
                    menu.remove(&old); // Seek's own pages and your files aren't a site's to open
                    continue;
                }
                instead(&item("open-in-tab", "Open Link in New Tab", with(|w, t, l| drop(w.open_from(l, t, false)), &link)));
                menu.insert(&item("open-beside", "Open Link Beside This Page", with(|w, t, l| w.open_beside(l, t), &link)), place + 1);
            }
            A::CopyLinkToClipboard if !link.is_empty() && clean(&link) != link => {
                menu.insert(&item("copy-clean", "Copy Clean Link", with(|w, _, l| w.copy_clean(Some(l)), &link)), place + 1);
            }
            A::OpenImageInNewWindow if is_web(&picture) => {
                instead(&item("open-picture", "Open Image in New Tab", with(|w, t, l| drop(w.open_from(l, t, false)), &picture)));
            }
            A::OpenImageInNewWindow | A::OpenVideoInNewWindow | A::OpenAudioInNewWindow | A::OpenFrameInNewWindow => menu.remove(&old),
            _ => {}
        }
    }
    if hit.context_is_media() && w.has(tab) {
        menu.prepend(&webkit::ContextMenuItem::new_separator());
        let label = if tab.floating.get() { "Bring the Video Back" } else { "Float the Video" };
        menu.prepend(&item("float", label, with(|w, t, _| w.app.toggle_float(Some(t)), "")));
    }
    if !(hit.context_is_link() || hit.context_is_image() || hit.context_is_media() || hit.context_is_editable() || w.little) {
        page_items(tab, menu, hit.context_is_selection());
    }
    // Only what is the web's: not a file of yours a page points at.
    let picture = if is_web(&picture) || picture.starts_with("data:image/") { picture } else { String::new() };
    let link = if is_web(&link) { link } else { String::new() };
    if !picture.is_empty() || !link.is_empty() {
        menu.append(&webkit::ContextMenuItem::new_separator());
    }
    if !picture.is_empty() {
        menu.append(&item("board-picture", "Save Picture to a Board…", with(|w, t, p| w.save_to_board(Some(t), p, ""), &picture)));
    }
    if !link.is_empty() {
        menu.append(&item("board-link", "Save Link to a Board…", with(|w, t, l| w.save_to_board(Some(t), "", l), &link)));
    }
}

/// For the page itself, or the words chosen in it, what a browser's menu is opened
/// for.
fn page_items(tab: &Rc<Tab>, menu: &webkit::ContextMenu, chosen: bool) {
    let items = menu.items();
    let mut at = items.iter().position(|i| i.stock_action() == A::InspectElement).unwrap_or(items.len());
    if at > 0 && items[at - 1].is_separator() {
        at -= 1;
    }
    let with = |act: fn(&Rc<Window>, &Rc<Tab>)| clone!(#[weak] tab, move || if let Some(w) = tab.window() { act(&w, &tab) });
    let all = if chosen {
        vec![item("search-chosen", "Search the Web for This", with(search))]
    } else {
        vec![
            item("page-bookmark", "Bookmark This Page", with(|w, t| w.bookmark(Some(t)))),
            item("page-board", "Save to a Board…", with(|w, t| w.save_to_board(Some(t), "", ""))),
            item("page-find", "Find on the Page", with(|w, _| w.open_find())),
            item("page-reader", "Reading Mode", with(|w, t| w.toggle_reader(t))),
            item("page-translate", if tab.turned.get().is_some() { "Show Original" } else { "Translate Page" }, with(|w, t| w.app.toggle_translation(t))),
            item("page-collect", "Collect Data…", with(|w, _| w.show_collect(Some(true)))),
            item("page-save", "Save Page…", with(|w, t| w.save_page(t))),
            item("page-print", "Print…", with(|w, t| w.print_page(t))),
        ]
    };
    menu.insert(&webkit::ContextMenuItem::new_separator(), at as i32);
    for (i, one) in all.iter().enumerate() {
        menu.insert(one, (at + 1 + i) as i32);
    }
}

fn search(w: &Rc<Window>, tab: &Rc<Tab>) {
    let Some(view) = tab.view() else { return };
    let none = None::<&gio::Cancellable>;
    view.evaluate_javascript("String(getSelection())", Some(WORLD), None, none, clone!(#[weak] w, #[weak] tab, move |said| {
        let said = said.map(|s| s.to_str().to_string()).unwrap_or_default();
        let words: String = said.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(300).collect();
        if !words.is_empty() {
            let url = w.app.settings.borrow().search_url(&words);
            w.open_from(&url, &tab, true);
        }
    }));
}
