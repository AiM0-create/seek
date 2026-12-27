use gtk::prelude::*;
use std::rc::Rc;
use crate::window::Window;
pub struct Aside { pub root: gtk::Box }
impl Aside {
    pub fn new(_w: &Rc<Window>) -> Rc<Self> { Rc::new(Self { root: gtk::Box::default() }) }
    pub fn focus(&self) { self.root.grab_focus(); }
    pub fn gone(&self) {}
}
