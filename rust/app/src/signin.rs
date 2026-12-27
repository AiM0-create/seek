use gtk::gdk;
use std::rc::Rc;
use crate::{app::App, tab::Tab, window::Window};
pub struct SignIn;
impl SignIn {
    pub fn new() -> Rc<Self> { Rc::new(Self) }
    pub fn belongs_to(&self, _w: &Rc<Window>) {}
    pub fn close(&self) {}
}
impl Window {
    pub fn signin_key(&self, _key: gdk::Key, _held: gdk::ModifierType) -> bool { false }
    pub fn form_sent(&self, _tab: &Rc<Tab>) {}
}
impl App { pub fn forms_heard(&self, _said: &serde_json::Value) {} }
