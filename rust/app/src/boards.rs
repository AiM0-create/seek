//! The boards, kept as they change.

use std::cell::RefCell;
use std::path::PathBuf;
use std::rc::{Rc, Weak};

use seek_core::boards::{Boards, Item};

use crate::app::App;
use crate::watchers::Watchers;

pub struct Shelf {
    app: Weak<App>,
    path: PathBuf,
    pub all: RefCell<Boards>,
    pub watchers: Watchers,
}

impl Shelf {
    pub fn new(app: &Rc<App>) -> Rc<Self> {
        let path = app.folders.data.join("boards.json");
        let stored = app.store.borrow().read(&path);
        let all = RefCell::new(Boards::new(stored.as_ref(), &app.folders.data.join("boards")));
        Rc::new(Self { app: Rc::downgrade(app), path, all, watchers: Watchers::default() })
    }

    /// `act` on them, then keep them and show them again wherever they are.
    pub fn change<R>(&self, act: impl FnOnce(&mut Boards) -> R) -> R {
        let said = act(&mut self.all.borrow_mut());
        if let Some(app) = self.app.upgrade() {
            let record = seek_core::boards::record(&self.all.borrow().list);
            app.store.borrow_mut().write(&self.path, record, true);
        }
        self.watchers.tell("boards");
        said
    }

    pub fn item(&self, id: &str) -> Option<Item> {
        self.all.borrow().find(id).map(|f| f.1.clone())
    }

    pub fn folder(&self) -> PathBuf {
        self.all.borrow().folder.clone()
    }

    /// Put on that board: (its id, whether it is new there).
    pub fn put(&self, board: &str, item: Item) -> Option<(String, bool)> {
        let count = |all: &Boards| all.get(board).map_or(0, |b| b.items.len());
        let was = count(&self.all.borrow());
        let id = self.change(|all| all.add(board, item))?;
        let new = count(&self.all.borrow()) > was;
        Some((id, new))
    }
}
