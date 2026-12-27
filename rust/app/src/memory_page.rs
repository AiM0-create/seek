//! seek://memory: what each tab holds, the heaviest first. A bar of shares over a
//! list with a figure at each row's end, after 21st.dev's Dashboard (storage).

use adw::prelude::*;
use webkit::prelude::WebViewExt;
use gtk::{glib, glib::clone};
use seek_core::history::bare;
use seek_core::memory::pss_mb;
use std::cell::{Cell, RefCell};
use std::collections::BTreeMap;
use std::rc::{Rc, Weak};

use crate::pages::{Here, Page};
use crate::plate::{self, Line, Listed};
use crate::tab::Tab;
use crate::timer::Timer;
use crate::weigh;

const AGAIN_MS: u64 = 3000;
const SHADES: [f32; 5] = [1.0, 0.72, 0.5, 0.34, 0.22]; // of the ink, the heaviest darkest; the rest like the last

/// What is on show: (tab, address, title, whether somebody looks at it).
type Shown = (String, Vec<(u64, String, String, bool)>);

struct Memory {
    here: Here,
    list: Listed,
    bar: gtk::DrawingArea,
    parts: Rc<RefCell<Vec<f64>>>,
    sums: gtk::Label,
    pointer: gtk::EventControllerMotion,
    rows: RefCell<Vec<(u64, gtk::Label)>>,
    shown: RefCell<Shown>,
    asking: Cell<bool>,
    timer: Timer,
}

/// A bar in parts.
fn shares(parts: &Rc<RefCell<Vec<f64>>>) -> gtk::DrawingArea {
    let bar = gtk::DrawingArea::builder().height_request(8).css_classes(["memory-shares"]).build();
    let parts = parts.clone();
    bar.set_draw_func(move |bar, cr, w, h| {
        let parts = parts.borrow();
        let (w, h, all, ink) = (f64::from(w), f64::from(h), parts.iter().sum::<f64>(), bar.color());
        if all <= 0.0 {
            return;
        }
        let (half, pi) = (h / 2.0, std::f64::consts::PI);
        cr.arc(half, half, half, pi / 2.0, pi * 1.5);
        cr.arc(w - half, half, half, pi * 1.5, pi / 2.0);
        cr.close_path();
        cr.clip();
        let mut x = 0.0;
        for (i, part) in parts.iter().enumerate() {
            let wide = part / all * w;
            let shade = SHADES[i.min(SHADES.len() - 1)];
            cr.set_source_rgba(ink.red().into(), ink.green().into(), ink.blue().into(), (ink.alpha() * shade).into());
            cr.rectangle(x, 0.0, (wide - 1.5).max(0.5), h);
            let _ = cr.fill();
            x += wide;
        }
    });
    bar
}

pub fn make(here: Here) -> Page {
    let page = Rc::new_cyclic(|page: &Weak<Memory>| {
        let fill = clone!(#[strong] page, move || if let Some(page) = page.upgrade() { page.fill() });
        let list = Listed::new("Tab Memory", "Find a tab", &[], fill);
        let (parts, sums) = (Rc::default(), plate::words("", "plate-detail"));
        let bar = shares(&parts);
        let top = plate::vbox("", 8);
        top.append(&bar);
        top.append(&sums);
        list.body.insert_child_after(&top, list.body.first_child().as_ref());
        let pointer = gtk::EventControllerMotion::new();
        list.groups.add_controller(pointer.clone());
        Memory {
            here: here.clone(),
            list,
            bar,
            parts,
            sums,
            pointer,
            rows: RefCell::default(),
            shown: RefCell::default(),
            asking: Cell::new(false),
            timer: Timer::default(),
        }
    });
    page.list.scroller.connect_unmap(clone!(#[weak] page, move |_| page.timer.stop()));
    Page::new(&here, page.clone(), &page.list.scroller, &page.list.scroller, &page.list.find)
}

impl Memory {
    fn fill(self: &Rc<Self>) {
        let Some(app) = self.here.app().filter(|_| !self.asking.replace(true)) else { return };
        self.timer.stop();
        glib::spawn_future_local(clone!(#[weak(rename_to = page)] self, async move {
            let got = weigh::ask(app.all_tabs().into_iter().map(|b| b.1).collect()).await;
            page.asking.set(false);
            if page.list.scroller.is_mapped() {
                page.weighed(got);
            }
        }));
    }

    fn weighed(self: &Rc<Self>, got: Vec<(Rc<Tab>, u64, f64)>) {
        let Some(app) = self.here.app() else { return };
        let mut each: BTreeMap<u64, (f64, Vec<Rc<Tab>>)> = BTreeMap::new(); // a process, and the tabs in it
        for (tab, process, mb) in got {
            if app.find(tab.id).is_some() && tab.view().is_some() {
                each.entry(process).or_insert((mb, vec![])).1.push(tab);
            }
        }
        let mut found: Vec<_> = each.into_values().collect();
        found.sort_by(|a, b| b.0.total_cmp(&a.0));
        found.iter_mut().for_each(|f| f.1.sort_by_key(|t| t.id));
        self.parts.replace(found.iter().map(|f| f.0).collect());
        self.bar.queue_draw();
        let asleep = app.all_tabs().iter().filter(|(_, t)| t.asleep()).count();
        let asleep = if asleep > 0 { format!(" · {asleep} tab{} asleep, using none", if asleep == 1 { "" } else { "s" }) } else { String::new() };
        let sum = weigh::text(found.iter().map(|f| f.0).sum());
        self.sums.set_label(&format!("Pages {sum} · Seek itself {}{asleep}", weigh::text(pss_mb())));
        let tabs: Vec<_> = found.iter().flat_map(|f| f.1.iter()).collect();
        let on_screen = |t: &Rc<Tab>| app.find(t.id).is_some_and(|(w, t)| w.on_screen(&t));
        let mut now: Vec<_> = tabs.iter().map(|t| (t.id, t.url.get(), t.shown_title(), on_screen(t))).collect();
        now.sort();
        let now = (self.list.text(), now);
        let order: Vec<_> = tabs.iter().map(|t| t.id).filter(|id| self.rows.borrow().iter().any(|r| r.0 == *id)).collect();
        let moved = order != self.rows.borrow().iter().map(|r| r.0).collect::<Vec<_>>();
        // Rows don't move under the pointer: with it there, only the figures change.
        if *self.shown.borrow() != now || moved && !self.pointer.contains_pointer() {
            self.shown.replace(now);
            self.list.refill(|| self.fill_list(&found));
        }
        for (mb, inside) in &found {
            for (i, tab) in inside.iter().enumerate() {
                if let Some((_, figure)) = self.rows.borrow().iter().find(|r| r.0 == tab.id) {
                    figure.set_label(&if i == 0 { weigh::text(*mb) } else { "shared".into() });
                }
            }
        }
        self.soon(AGAIN_MS);
    }

    fn soon(self: &Rc<Self>, ms: u64) {
        self.timer.start(ms, clone!(#[weak(rename_to = page)] self, move || if page.list.scroller.is_mapped() { page.fill() }));
    }

    fn fill_list(self: &Rc<Self>, found: &[(f64, Vec<Rc<Tab>>)]) {
        self.rows.borrow_mut().clear();
        let mut card = None;
        let mut here = false;
        self.here.with(|_, tab| here = tab.profile.private);
        for tab in found.iter().flat_map(|f| f.1.iter()) {
            // A private window's isn't named in one that isn't.
            let hidden = tab.profile.private && !here;
            let (title, url) = if hidden { ("A private tab".into(), String::new()) } else { (tab.shown_title(), tab.url.get()) };
            if self.list.wants(&format!("{title} {url}")) {
                card.get_or_insert_with(|| self.list.group("Heaviest first", None)).append(&self.row(tab, title, url));
            }
        }
        if card.is_none() {
            self.list.nothing(match (self.list.text().is_empty(), weigh::there()) {
                (false, _) => "Nothing matches",
                (_, true) => "No page is open",
                _ => "The part that weighs pages isn't built. Run install.sh again, then restart Seek.",
            });
        }
    }

    fn row(self: &Rc<Self>, tab: &Rc<Tab>, title: String, url: String) -> gtk::Box {
        let id = tab.id;
        let figure = plate::label("", "memory-figure");
        self.rows.borrow_mut().push((id, figure.clone()));
        let icon: gtk::Widget = match tab.view().filter(|_| !url.is_empty()).and_then(|v| v.favicon()) {
            Some(picture) => gtk::Image::builder().paintable(&picture).pixel_size(18).build().upcast(),
            None => plate::letter(&url, &title).upcast(),
        };
        let line = Line::new(&title, bare(&url)).address().start(&icon).end(&figure);
        let row = gtk::Box::default();
        let app = self.here.app();
        let find = move || app.as_ref().and_then(|a| a.find(id));
        let go = plate::pressed(&line, clone!(#[strong] find, move || if let Some((w, tab)) = find() {
            w.win.present();
            glib::idle_add_local_once(move || w.select(&tab));
        }));
        go.set_tooltip_text(Some("Go to this tab"));
        row.append(&go);
        let sleep = clone!(#[weak(rename_to = page)] self, #[strong] find, move || if let Some((w, tab)) = find().filter(|(w, t)| !w.on_screen(t)) {
            glib::spawn_future_local(clone!(#[weak] page, async move {
                w.put_to_sleep(tab).await;
                page.soon(200);
            }));
        });
        let moon = plate::door("weather-clear-night-symbolic", "Put to sleep: it gives its memory back, and opens where you left it", sleep);
        if find().is_some_and(|(w, t)| w.on_screen(&t)) {
            moon.set_opacity(0.0); // one being looked at can't; its room stays, so the figures line up
            moon.set_sensitive(false);
        }
        row.append(&moon);
        let close = clone!(#[weak(rename_to = page)] self, move || if let Some((w, tab)) = find() {
            glib::idle_add_local_once(move || w.close_tab(&tab));
            page.soon(200);
        });
        let x = plate::door("window-close-symbolic", "Close this tab", close);
        x.set_margin_end(8);
        row.append(&x);
        row
    }
}
