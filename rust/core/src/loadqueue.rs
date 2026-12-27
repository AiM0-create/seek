//! Keeps a restored window of tabs from loading all at once: the one you are
//! looking at always loads now, the rest take turns. A page that never finishes
//! gives its turn up after LIMIT_S. While there is no room for more nobody's
//! turn comes, but one you go to still loads now.
//!
//! It only says whose turn it is: who asks starts the page, and keeps the time.

use std::collections::HashMap;

pub const LIMIT_S: u64 = 20;
pub const ROOM_S: u64 = 5; // until room is looked for again

/// How many pages load at once: half the processor's cores, 2 to 8.
pub fn turns() -> usize {
    std::thread::available_parallelism().map_or(2, |n| (n.get() / 2).clamp(2, 8))
}

pub struct LoadQueue {
    at: usize,
    turn: u64,
    running: HashMap<u64, u64>, // key -> its turn, new each time
    waiting: Vec<(u64, f64)>,   // key, when it was asked for
}

impl LoadQueue {
    pub fn new(at: usize) -> Self {
        Self { at, turn: 0, running: HashMap::new(), waiting: vec![] }
    }

    /// It waits, the last in line, from `now`.
    pub fn ask(&mut self, key: u64, now: f64) {
        self.waiting.retain(|w| w.0 != key);
        self.waiting.push((key, now));
    }

    /// Somebody is looking at it: it loads now, whoever else does.
    pub fn at_once(&mut self, key: u64) -> u64 {
        self.waiting.retain(|w| w.0 != key);
        self.turn += 1;
        self.running.insert(key, self.turn);
        self.turn
    }

    pub fn is_waiting(&self, key: u64) -> bool {
        self.waiting.iter().any(|w| w.0 == key)
    }

    /// It came, closed or sleeps.
    pub fn done(&mut self, key: u64) {
        self.waiting.retain(|w| w.0 != key);
        self.running.remove(&key);
    }

    /// Its time is over, unless it has had another turn since.
    pub fn over(&mut self, key: u64, turn: u64) -> bool {
        let same = self.running.get(&key) == Some(&turn);
        if same {
            self.done(key);
        }
        same
    }

    pub fn running(&self) -> usize {
        self.running.len()
    }

    /// When each one waiting was asked for, if there is a turn to give.
    pub fn asked(&self) -> Option<Vec<f64>> {
        (!self.waiting.is_empty() && self.running.len() < self.at).then(|| self.waiting.iter().map(|w| w.1).collect())
    }

    /// The turn of the one waiting at `place`: (key, its turn).
    pub fn give(&mut self, place: usize) -> Option<(u64, u64)> {
        let key = self.waiting.get(place)?.0;
        Some((key, self.at_once(key)))
    }
}
