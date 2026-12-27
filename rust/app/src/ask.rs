//! The one question dialog: something to agree to, and a way to leave it.

use adw::prelude::*;
use gtk::gio;
use std::rc::Rc;

use crate::tab::Tab;

/// `answered(Some(true))` for `yes`, `Some(false)` for `no`, None when it was put
/// away unanswered. Always exactly once. Return means `no`.
pub fn ask(
    parent: &impl IsA<gtk::Widget>, title: &str, text: Option<&str>, no: &str, yes: &str, danger: bool, answered: impl FnOnce(Option<bool>) + 'static,
) -> adw::AlertDialog {
    let d = adw::AlertDialog::new(Some(title), text);
    d.add_responses(&[("no", no), ("yes", yes)]);
    d.set_default_response(Some("no"));
    d.set_close_response("dismiss");
    if danger {
        d.set_response_appearance("yes", adw::ResponseAppearance::Destructive);
    }
    d.clone().choose(Some(parent), None::<&gio::Cancellable>, move |said| {
        answered(match said.as_str() {
            "yes" => Some(true),
            "no" => Some(false),
            _ => None,
        })
    });
    d
}

/// Before something that can't be undone.
pub fn sure(parent: &impl IsA<gtk::Widget>, title: &str, text: &str, action: &str, act: impl FnOnce() + 'static) {
    ask(parent, title, Some(text), "Cancel", action, true, move |yes| if yes == Some(true) { act() });
}

/// Asked for the page in `tab`: the question goes with that page.
pub fn ask_in(
    tab: &Rc<Tab>, title: &str, text: Option<&str>, no: &str, yes: &str, danger: bool, answered: impl FnOnce(Option<bool>) + 'static,
) -> Option<adw::AlertDialog> {
    let Some(w) = tab.window() else {
        answered(None);
        return None;
    };
    let number = tab.dialogs.get().iter().map(|d| d.0 + 1).max().unwrap_or(0);
    let asker = Rc::downgrade(tab);
    let d = ask(&w.win, title, text, no, yes, danger, move |said| {
        if let Some(tab) = asker.upgrade() {
            tab.dialogs.update(|all| all.retain(|d| d.0 != number));
        }
        answered(said);
    });
    tab.dialogs.update(|all| all.push((number, d.clone())));
    Some(d)
}
