//! Those to be told of a change, for as long as they are there: each says
//! whether it still is.

use std::cell::RefCell;
use std::rc::Rc;

type Told = Rc<dyn Fn(&str) -> bool>;

#[derive(Default)]
pub struct Watchers(RefCell<Vec<Told>>);

impl Watchers {
    pub fn add(&self, told: impl Fn(&str) -> bool + 'static) {
        self.0.borrow_mut().push(Rc::new(told));
    }

    pub fn tell(&self, what: &str) {
        let all = self.0.borrow().clone();
        let gone: Vec<_> = all.into_iter().filter(|told| !told(what)).collect();
        self.0.borrow_mut().retain(|told| !gone.iter().any(|g| Rc::ptr_eq(g, told)));
    }
}
