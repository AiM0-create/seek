//! One thing to do in a while. Started again, the wait begins anew; it goes
//! with whoever has it.

use gtk::glib;
use std::cell::RefCell;
use std::rc::Rc;
use std::time::Duration;

#[derive(Default)]
pub struct Timer(Rc<RefCell<Option<glib::SourceId>>>);

impl Timer {
    pub fn start(&self, ms: u64, act: impl FnOnce() + 'static) {
        self.stop();
        let own = self.0.clone();
        let source = glib::timeout_add_local_once(Duration::from_millis(ms), move || {
            own.take(); // over: nothing to stop any more
            act();
        });
        self.0.replace(Some(source));
    }

    pub fn is_running(&self) -> bool {
        self.0.borrow().is_some()
    }

    pub fn stop(&self) {
        if let Some(source) = self.0.take() {
            source.remove();
        }
    }
}

impl Drop for Timer {
    fn drop(&mut self) {
        self.stop();
    }
}
