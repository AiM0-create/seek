use std::rc::Rc;
use crate::{app::App, window::Window};
#[derive(Default)]
pub struct Dusk;
impl Dusk {
    pub fn refresh(&self, _app: &Rc<App>) {}
    pub fn heard(&self, _app: &Rc<App>, _said: &serde_json::Value) {}
    pub fn forget(&self) {}
}
impl Window { pub fn toggle_dusk(&self, _tab: Option<&Rc<crate::tab::Tab>>) {} }
