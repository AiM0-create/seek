//! What becomes of tabs left alone, and whose turn it is to load. A sleeping tab
//! gives its page's memory back and loads again, where it was, when it's shown.
//!
//! Every half minute: those left past Settings' minutes sleep, and then the
//! longest left sleep for as long as the pages together hold too much. One at a
//! time: together they would ask for the most memory just when there is least.

use adw::prelude::*;
use gtk::{gio, glib, glib::clone};
use seek_core::{loadqueue, memory};
use std::cmp::Ordering;
use std::rc::Rc;
use std::time::Duration;

use crate::app::App;
use crate::tab::{now, Tab};
use crate::window::Window;

const CHECK: Duration = Duration::from_secs(30);
const LOW_MEMORY_WAIT_S: f64 = 5.0 * 60.0; // a tab's wait when memory runs short, or the pages pass their limit
const RECENT_WAIT_S: f64 = 2.0 * 60.0; // and when only the pages not used lately hold more than Settings keeps ready
const HEARD_WAIT_S: f64 = 2.0 * 60.0 * 60.0; // since a page last played: woken, it would start from the beginning
const FEW: usize = 4; // of the pages asked for at about the same time, those that load whatever they hold
const TOGETHER_S: f64 = 60.0; // what counts as the same time
const COMING_MB: f64 = 100.0; // what a page on its way will come to
const GONE: Duration = Duration::from_secs(3); // for a sleeping tab's process to end, before the rest are weighed
const ANSWER: Duration = Duration::from_secs(3); // a page that doesn't answer holds up the next for this long

type Both = (Rc<Window>, Rc<Tab>);

fn earlier(a: &Both, b: &Both) -> Ordering {
    a.1.last_active.get().total_cmp(&b.1.last_active.get())
}

fn seconds() -> f64 {
    glib::monotonic_time() as f64 / 1e6
}

impl App {
    pub fn watch_memory(self: &Rc<Self>) {
        glib::timeout_add_local(CHECK, clone!(#[weak(rename_to = app)] self, #[upgrade_or] glib::ControlFlow::Break, move || {
            app.look_round();
            glib::spawn_future_local(clone!(#[weak] app, async move { app.close_old().await }));
            glib::ControlFlow::Continue
        }));
        let monitor = gio::MemoryMonitor::dup_default();
        monitor.connect_low_memory_warning(clone!(#[weak(rename_to = app)] self, move |_, level| {
            app.short_of_memory(level >= gio::MemoryMonitorWarningLevel::Critical);
        }));
        // It says nothing once let go of.
        std::mem::forget(monitor);
    }

    pub fn look_round(self: &Rc<Self>) {
        self.put_to_sleep(async move |app: Rc<App>| {
            let mut some = app.by_clock().await;
            some |= app.fit_pages().await;
            some |= app.fit_recent().await;
            some
        });
    }

    pub fn short_of_memory(self: &Rc<Self>, critical: bool) {
        let wait = if critical { 0.0 } else { LOW_MEMORY_WAIT_S.min(self.minutes() * 60.0) };
        self.put_to_sleep(async move |app: Rc<App>| app.each(app.idle(wait, 0.0)).await);
    }

    /// Settings' wait; 0 is never, and never means never.
    fn minutes(&self) -> f64 {
        self.number("sleep_after_minutes")
    }

    /// One at a time: what is asked meanwhile is asked again soon enough.
    fn put_to_sleep(self: &Rc<Self>, how: impl AsyncFnOnce(Rc<App>) -> bool + 'static) {
        if self.minutes() > 0.0 && !self.at_it.replace(true) {
            let app = self.clone();
            glib::spawn_future_local(async move {
                let some = how(app.clone()).await;
                app.at_it.set(false);
                if some {
                    memory::trim_if_grown();
                }
            });
        }
    }

    /// The tabs that may sleep, left alone for `wait` seconds, longest first; one
    /// that played something, silent for `heard` too.
    fn idle(&self, wait: f64, heard: f64) -> Vec<Both> {
        let may = |(w, t): &Both| {
            t.view().is_some() && t.last_active.get() <= now() - wait && t.heard.get() <= now() - heard && !w.keeps_awake(t)
        };
        let mut idle: Vec<_> = self.all_tabs().into_iter().filter(may).collect();
        idle.sort_by(earlier);
        idle
    }

    async fn by_clock(&self) -> bool {
        self.each(self.idle(self.minutes() * 60.0, HEARD_WAIT_S)).await
    }

    /// While the open pages hold more than Settings allows, the tab unused longest
    /// sleeps and the rest are weighed again. The clock alone bounds nothing: a
    /// morning of heavy pages adds up.
    async fn fit_pages(&self) -> bool {
        let percent = self.number("pages_memory_percent");
        percent > 0.0 && self.until(memory::allowed_mb(percent), || self.idle(LOW_MEMORY_WAIT_S, 0.0), false).await
    }

    /// The pages in front and the last ones used stay ready; the others, while the
    /// pages hold more than Settings keeps for that, sleep within minutes. Only
    /// pages at rest go this early, and never the last one left: going back and
    /// forth between two waits for neither.
    async fn fit_recent(&self) -> bool {
        let idle = || {
            let behind = self.all_tabs().into_iter().filter(|(w, t)| t.view().is_some() && !w.on_screen(t));
            let last = behind.max_by(earlier).map(|b| b.1.id);
            let mut idle = self.idle(RECENT_WAIT_S, HEARD_WAIT_S);
            idle.retain(|(_, t)| Some(t.id) != last && !t.busy());
            idle
        };
        let limit = self.number("pages_recent_mb");
        limit > 0.0 && self.until(limit, idle, true).await
    }

    /// The tabs left alone for as long as Settings says (off at first) close, and
    /// their addresses are kept. One that's awake is put to sleep first and closes
    /// the next time round: that way whatever keeps a tab awake, such as words
    /// typed in it, also keeps it open.
    pub async fn close_old(self: &Rc<Self>) {
        let wait = self.number("close_after_hours") * 3600.0;
        if wait <= 0.0 {
            return;
        }
        for w in self.windows.get() {
            let mut closed = 0;
            for tab in w.all_tabs() {
                let kept = w.on_screen(&tab) || tab.pinned.get() || self.kept_awake(&tab);
                if kept || tab.last_active.get() > now() - wait {
                    continue;
                }
                if tab.view().is_some() {
                    sleep((w.clone(), tab), false).await;
                    continue;
                }
                let url = tab.url.get();
                if ["http://", "https://", "file://"].iter().any(|s| url.starts_with(s)) {
                    let mut all = self.archive();
                    all.insert(0, (url, tab.title.get(), now()));
                    self.set_archive(all);
                }
                w.close_without_trace(&tab);
                closed += 1;
            }
            if closed > 0 {
                let see = clone!(#[weak] w, move || w.open_page("closed"));
                w.toast_with(&format!("{closed} old tab{} closed", if closed > 1 { "s" } else { "" }), vec![("See Them", Box::new(see))]);
            }
        }
    }

    async fn each(&self, tabs: Vec<Both>) -> bool {
        let some = !tabs.is_empty();
        for both in tabs {
            sleep(both, false).await;
        }
        some
    }

    /// The first of idle() sleeps, again and again, until the pages hold no more
    /// than `limit` MB. Each is asked once: what stays awake may be over by itself.
    async fn until(&self, limit: f64, idle: impl Fn() -> Vec<Both>, early: bool) -> bool {
        let mut tried = vec![];
        while let Some(both) = idle().into_iter().find(|b| !tried.contains(&b.1.id)) {
            if memory::pages_mb() <= limit {
                break;
            }
            tried.push(both.1.id);
            sleep(both, early).await;
            glib::timeout_future(GONE).await;
        }
        !tried.is_empty()
    }

    // -- turns to load --------------------------------------------------------------------

    /// Now if somebody is looking at it, else in its turn.
    pub fn ask_to_load(self: &Rc<Self>, w: &Rc<Window>, tab: &Rc<Tab>) {
        if w.on_screen(tab) {
            let turn = self.queue.borrow_mut().at_once(tab.id);
            self.start(tab.id, turn);
        } else {
            self.queue.borrow_mut().ask(tab.id, seconds());
            self.go_on();
        }
    }

    /// Its page came, closed or sleeps: the next one's turn.
    pub fn release(self: &Rc<Self>, tab: &Tab) {
        self.queue.borrow_mut().done(tab.id);
        // Not from inside what WebKit is saying, nor for a window on its way out.
        glib::idle_add_local_once(clone!(#[weak(rename_to = app)] self, move || app.go_on()));
    }

    fn go_on(self: &Rc<Self>) {
        loop {
            let asked = self.queue.borrow().asked();
            let Some(asked) = asked else { return };
            let Some(place) = self.room(&asked) else {
                if !self.looking.replace(true) {
                    glib::timeout_add_local_once(Duration::from_secs(loadqueue::ROOM_S), clone!(#[weak(rename_to = app)] self, move || {
                        app.looking.set(false);
                        app.go_on();
                    }));
                }
                return;
            };
            let given = self.queue.borrow_mut().give(place);
            let Some((id, turn)) = given else { return };
            self.start(id, turn);
        }
    }

    fn start(self: &Rc<Self>, id: u64, turn: u64) {
        let Some((w, tab)) = self.find(id) else { return self.queue.borrow_mut().done(id) };
        glib::timeout_add_local_once(Duration::from_secs(loadqueue::LIMIT_S), clone!(#[weak(rename_to = app)] self, move || {
            let over = app.queue.borrow_mut().over(id, turn);
            if over {
                app.go_on();
            }
        }));
        w.begin(&tab);
    }

    /// Which of the pages waiting to load out of sight may now, given when each
    /// was asked for. Fifteen links opened at once held 3.2 GB until they slept,
    /// most of them not looked at yet. Past the first few, no more load than would
    /// be let stay (fit_recent): they would load only to be put to sleep. The few
    /// still count once asleep.
    fn room(&self, asked: &[f64]) -> Option<usize> {
        let limit = self.number("pages_recent_mb");
        if limit <= 0.0 || self.minutes() <= 0.0 {
            return Some(0);
        }
        let ago = |t: &Both| t.1.ahead.get().map(|b| seconds() - b.elapsed().as_secs_f64());
        let begun: Vec<f64> = self.all_tabs().iter().filter_map(ago).collect();
        let few = asked.iter().position(|when| begun.iter().filter(|b| **b >= when - TOGETHER_S).count() < FEW);
        few.or_else(|| {
            let coming = COMING_MB * (self.queue.borrow().running() + 1) as f64;
            (memory::pages_mb() + coming <= limit).then_some(0)
        })
    }
}

/// It sleeps, or keeps its page; whoever hangs is waited for only so long.
async fn sleep((w, tab): Both, early: bool) {
    if w.app.find(tab.id).is_some() && !w.keeps_awake(&tab) {
        let asleep = glib::spawn_future_local(w.sleep(tab, early));
        let _ = glib::future_with_timeout(ANSWER, asleep).await;
    }
}
