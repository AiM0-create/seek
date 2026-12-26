//! A value that GTK's and WebKit's answers may read or change at any moment.
//! Handed out as a copy and never lent: a RefCell lent while calling into them
//! would stop the whole browser when they call back.

use std::cell::RefCell;

#[derive(Default)]
pub struct Held<T>(RefCell<T>);

impl<T: Clone> Held<T> {
    pub fn new(value: T) -> Self {
        Self(RefCell::new(value))
    }

    pub fn get(&self) -> T {
        self.0.borrow().clone()
    }

    pub fn set(&self, value: T) {
        drop(self.0.replace(value)); // let go of the old one once the new one is in
    }

    /// `change` gets a copy, and what it leaves is kept.
    pub fn update<R>(&self, change: impl FnOnce(&mut T) -> R) -> R {
        let mut value = self.get();
        let result = change(&mut value);
        self.set(value);
        result
    }

    pub fn take(&self) -> T
    where
        T: Default,
    {
        self.0.take()
    }
}
