//! A named run of tabs in the column, under a heading that folds; of pins, a
//! folder. It is kept by its tabs: with the last of them it's gone.

use seek_core::{groups, storage::fresh_id};
use serde_json::{json, Value};
use std::cell::Cell;
use std::rc::Rc;

use crate::held::Held;

pub struct Group {
    pub id: String,
    pub name: Held<String>,
    pub colour: Cell<i64>,
    pub pinned: bool,
    pub collapsed: Cell<bool>,
}

impl Group {
    pub fn new(name: &str, colour: i64, pinned: bool) -> Rc<Self> {
        let name = name.chars().take(groups::MOST).collect();
        Rc::new(Self { id: fresh_id(), name: Held::new(name), colour: Cell::new(colour), pinned, collapsed: Cell::new(false) })
    }

    /// From groups::parse.
    pub fn from(g: &Value) -> Rc<Self> {
        Rc::new(Self {
            id: g["id"].as_str().unwrap_or("").into(),
            name: Held::new(g["name"].as_str().unwrap_or("Group").into()),
            colour: Cell::new(g["colour"].as_i64().unwrap_or(0)),
            pinned: g["pinned"] == json!(true),
            collapsed: Cell::new(g["collapsed"] == json!(true)),
        })
    }

    pub fn word(&self) -> &'static str {
        if self.pinned { "Folder" } else { "Group" }
    }

    pub fn record(&self) -> Value {
        json!({"id": self.id, "name": self.name.get(), "colour": self.colour.get(), "pinned": self.pinned, "collapsed": self.collapsed.get()})
    }
}
