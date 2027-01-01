//! What the keys do in a window. The list people see is in shortcuts.rs.

use adw::prelude::*;
use gtk::gdk::{Key as K, ModifierType as M};
use std::rc::Rc;
use webkit::prelude::WebViewExt;

use crate::field::Mode;
use crate::tab::Tab;
use crate::window::Window;

/// The page in front: the Peek's while one is open.
fn page(w: &Rc<Window>, act: impl FnOnce(&Rc<Tab>)) {
    if let Some(tab) = w.page_tab() {
        act(&tab);
    }
}

fn view(w: &Rc<Window>, act: impl FnOnce(webkit::WebView)) {
    page(w, |t| if let Some(v) = t.view() { act(v) });
}

/// A key in the window. True: it was for Seek, not the page.
pub fn pressed(w: &Rc<Window>, key: K, state: M) -> bool {
    if w.win.visible_dialog().is_some() {
        return false; // the dialog has the keys; nothing acts behind it
    }
    let held = state & gtk::accelerator_get_default_mod_mask();
    if w.extras.switcher.key(key, held) {
        return true;
    }
    w.extras.preview.hide();
    let low = key.to_lower();
    let escape = key == K::Escape && held.is_empty();
    if escape && w.site_card.is_open() {
        w.site_card.close(); // first, wherever the caret is
        return true;
    }
    if w.signin_key(key, held) {
        return true;
    }
    let peek = &w.extras.peek;
    if peek.tab().is_some() {
        if escape {
            // The field and the find bar stack above a Peek: Escape is theirs first.
            let in_find = gtk::prelude::GtkWindowExt::focus(&w.win).is_some_and(|f| f.is_ancestor(&w.find.root));
            if w.field.root.is_visible() || in_find {
                return false;
            }
            peek.close(true);
            return true;
        }
        if low == K::w && held == M::CONTROL_MASK {
            peek.close(true); // the Peek goes, not the tab under it
            return true;
        }
    }
    if let Some(n) = low.to_unicode().and_then(|c| c.to_digit(10)).filter(|n| *n > 0) {
        if number(w, held, n as usize) {
            return true;
        }
    }
    if escape {
        page(w, |t| w.stop(t));
    }
    let (ctrl, shift) = (M::CONTROL_MASK, M::CONTROL_MASK | M::SHIFT_MASK);
    if w.little && held == ctrl && matches!(key, K::Return | K::KP_Enter) && !w.field.root.is_visible() {
        w.keep();
        true
    } else if held.is_empty() {
        plain(w, key)
    } else if held == ctrl {
        with_ctrl(w, low)
    } else if held == shift {
        with_shift(w, low)
    } else if held == ctrl | M::ALT_MASK {
        with_alt_too(w, low)
    } else if held == M::ALT_MASK && matches!(key, K::Left | K::Right) {
        page(w, |t| w.step(t, key == K::Left));
        true
    } else {
        false
    }
}

/// Ctrl or Alt with 1 to 9: that tab, 9 the last. With both: that space.
fn number(w: &Rc<Window>, held: M, n: usize) -> bool {
    let tabs = w.tabs.get();
    if (held == M::CONTROL_MASK || held == M::ALT_MASK) && !tabs.is_empty() {
        w.select(&tabs[if n == 9 { tabs.len() } else { n.min(tabs.len()) } - 1]);
        return true;
    }
    if held == M::CONTROL_MASK | M::ALT_MASK && !w.space.get().is_empty() {
        let space = w.app.spaces.borrow().list.get(n - 1).map(|s| s.id.clone());
        if let Some(space) = space {
            w.go_space(&space, None);
        }
        return true;
    }
    false
}

fn plain(w: &Rc<Window>, key: K) -> bool {
    match key {
        K::F5 => view(w, |v| v.reload()),
        K::F6 => w.field.open(Mode::Here),
        K::F11 => w.toggle_fullscreen(),
        K::F12 => w.inspect(),
        _ => return false,
    }
    true
}

fn with_ctrl(w: &Rc<Window>, key: K) -> bool {
    match key {
        K::t => w.field.open(Mode::New),
        K::l => w.field.open(Mode::Here),
        K::k => w.field.open(Mode::Tabs),
        K::w => if let Some(tab) = w.active() { w.close_tab(&tab) },
        K::n => drop(w.app.new_window(false)),
        K::r => view(w, |v| v.reload()),
        K::f => w.open_find(),
        K::i => page(w, |t| w.open_site_card(t, None)),
        K::h => w.open_page("history"),
        K::j => w.open_page("downloads"),
        K::comma => w.open_page("settings"),
        K::p => page(w, |t| w.print_page(t)),
        K::g => w.find.step(1),
        K::d => if let Some(tab) = w.active() { w.toggle_pin(&tab) },
        K::s => w.fold(!w.folded.get()),
        K::q => w.app.quit(),
        K::Tab => w.extras.switcher.step(1),
        K::Page_Down => w.cycle(1),
        K::Page_Up => w.cycle(-1),
        K::plus | K::equal | K::KP_Add => page(w, |t| w.zoom(0.1, t)),
        K::minus | K::KP_Subtract => page(w, |t| w.zoom(-0.1, t)),
        K::_0 => page(w, |t| w.zoom(0.0, t)),
        K::bracketleft => page(w, |t| w.step(t, true)),
        K::bracketright => page(w, |t| w.step(t, false)),
        K::question | K::slash => crate::shortcuts::show(&w.win),
        _ => return false,
    }
    true
}

fn with_shift(w: &Rc<Window>, key: K) -> bool {
    match key {
        K::t => w.reopen(),
        K::n => drop(w.app.new_window(true)),
        K::r => page(w, |t| w.toggle_reader(t)),
        K::h => page(w, |t| w.start_hiding(t)),
        K::l => w.toggle_dusk(None),
        K::p => w.app.toggle_float(None),
        K::y => page(w, |t| w.app.toggle_translation(t)),
        K::a => w.show_aside(None),
        K::x => w.show_collect(None),
        K::s => w.save_to_board(None, "", ""),
        K::e => w.open_page("boards"),
        K::c => page(w, |t| w.copy_url(t)),
        K::d => w.bookmark(None),
        K::o => w.open_page("bookmarks"),
        K::b => w.app.set("bookmarks_bar", (!w.app.is_on("bookmarks_bar")).into()),
        K::g => w.find.step(-1),
        K::i => w.inspect(),
        K::ISO_Left_Tab | K::Tab => w.extras.switcher.step(-1),
        K::Page_Down => w.move_active(true),
        K::Page_Up => w.move_active(false),
        K::question | K::slash => crate::shortcuts::show(&w.win),
        _ => return false,
    }
    true
}

fn with_alt_too(w: &Rc<Window>, key: K) -> bool {
    match key {
        K::n => w.field.open(if w.active().is_some() { Mode::Beside } else { Mode::New }),
        K::c => w.copy_clean(None),
        K::k => drop(w.step_space(1)),
        K::j => drop(w.step_space(-1)),
        K::g => if let Some(tab) = w.active() { w.new_group(&tab) },
        K::s => w.group_by_site(),
        _ => return false,
    }
    true
}
