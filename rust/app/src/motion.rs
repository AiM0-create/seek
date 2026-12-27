//! Work that holds up the main loop (new filter rules handed to WebKit) waits
//! for a moment between Seek's animations instead of dropping their frames.

use std::cell::Cell;
use std::time::{Duration, Instant};

const QUIET: Duration = Duration::from_millis(1500);

thread_local!(static ENDS: Cell<Option<Instant>> = const { Cell::new(None) });

/// An animation starts that lasts so long.
pub fn note(ms: u64) {
    let end = Instant::now() + Duration::from_millis(ms.min(5000));
    ENDS.set(Some(ENDS.get().map_or(end, |last| last.max(end))));
}

/// Whether one runs, or ended less than QUIET ago.
pub fn busy() -> bool {
    ENDS.get().is_some_and(|end| end + QUIET > Instant::now())
}
