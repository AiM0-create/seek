//! The dialog that names a group or a folder, and gives it a colour.

use adw::prelude::*;
use seek_core::groups::MOST;
use std::rc::Rc;

use crate::group::Group;
use crate::plate;
use crate::spaces_page::swatches;

/// `done(name, colour)` once it is agreed to. `group` None: a new one.
pub fn edit(parent: &impl IsA<gtk::Widget>, word: &str, group: Option<&Rc<Group>>, colour: i64, done: impl Fn(String, i64) + 'static) {
    let was = group.map(|g| g.name.get());
    let colour = group.map_or(colour, |g| g.colour.get());
    let all = plate::vbox("space-edit", 14);
    let name = plate::name_entry(was.as_deref().unwrap_or(""), MOST);
    all.append(&name);
    let (flow, chosen) = swatches(colour as usize);
    all.append(&flow);
    let title = format!("{} {word}", if was.is_some() { "Edit" } else { "New" });
    let otherwise = was.clone().unwrap_or_else(|| word.into());
    let yes = if was.is_some() { "Save" } else { "Create" };
    plate::form(parent, &title, "", &all, yes, Some(&name), move |name| {
        done(if name.is_empty() { otherwise.clone() } else { name }, chosen.get() as i64);
    });
}
