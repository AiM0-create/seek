//! The tab column: window buttons, pins, the tabs, and the site at its foot.

use adw::prelude::*;
use gtk::{glib, pango, Align, Orientation};
use seek_core::names::display;
use std::rc::Rc;

use crate::{engine, held::Held, tab::Tab};

pub const ROW: i32 = 28; // a tab's row
const GAP: i32 = 2;
const TOP: i32 = 6; // above the first row
const INSET: i32 = 10; // rows and highlight, from the column's sides

pub struct Column {
    pub root: gtk::Box,
    pub fold: gtk::Button,
    pub pins: gtk::FlowBox,
    rows: gtk::Box,
    pub new_tab: gtk::Box,
    highlight: gtk::Box,
    glide: adw::SpringAnimation,
    scroller: gtk::ScrolledWindow,
    pub site: gtk::Button,
    lock: gtk::Image,
    host: gtk::Label,
    space: gtk::Box,
    pub menu: gtk::MenuButton,
    shown: Held<Vec<Rc<Tab>>>,
}

impl Column {
    pub fn new(width: i32) -> Self {
        let width = width.clamp(176, 440);
        let down = |classes: &[&str]| gtk::Box::builder().orientation(Orientation::Vertical).css_classes(classes.to_vec()).build();
        let root = down(&["column"]);
        root.set_hexpand(false);
        root.set_width_request(width);

        // Window buttons and pins; the empty area drags the window.
        let top = down(&["column-top"]);
        let buttons = gtk::Box::default();
        let controls = gtk::WindowControls::builder().side(gtk::PackType::Start).valign(Align::Center).build();
        controls.set_decoration_layout(Some("close,minimize,maximize:"));
        let fold = gtk::Button::builder().icon_name("sidebar-show-symbolic").valign(Align::Center).css_classes(["fold"]);
        let fold = fold.tooltip_text("Collapse the Tabs (Ctrl+S)").build();
        buttons.append(&controls);
        buttons.append(&gtk::Box::builder().hexpand(true).build());
        buttons.append(&fold);
        top.append(&buttons);
        let pins = gtk::FlowBox::builder().selection_mode(gtk::SelectionMode::None).homogeneous(true).column_spacing(6).row_spacing(6);
        let pins = pins.min_children_per_line(1).max_children_per_line(((width - 2 * INSET + 6) / 36).max(1) as u32).halign(Align::Start).visible(false).css_classes(["pins"]).build();
        top.append(&pins);
        root.append(&gtk::WindowHandle::builder().child(&top).build());

        // Rows over a track that carries the highlight.
        let highlight = gtk::Box::builder().css_classes(["highlight"]).height_request(ROW).valign(Align::Start).opacity(0.0);
        let highlight = highlight.margin_start(INSET).margin_end(INSET).margin_top(TOP).build();
        let rows = gtk::Box::builder().orientation(Orientation::Vertical).spacing(GAP).css_classes(["rows"]).valign(Align::Start);
        let rows = rows.margin_top(TOP).margin_bottom(8).margin_start(INSET).margin_end(INSET).build();
        let new_tab = gtk::Box::builder().spacing(8).css_classes(["tab-row", "new-tab"]).height_request(ROW).build();
        let plus = gtk::Image::builder().icon_name("list-add-symbolic").pixel_size(12).width_request(16).height_request(16).build();
        new_tab.append(&plus);
        new_tab.append(&gtk::Label::builder().label("New tab").xalign(0.0).hexpand(true).build());
        rows.append(&new_tab);
        let track = gtk::Box::builder().orientation(Orientation::Vertical).can_target(false).build();
        track.append(&highlight);
        let lists = gtk::Overlay::builder().child(&track).build();
        lists.add_overlay(&rows);
        lists.set_measure_overlay(&rows, true);
        let scroller = gtk::ScrolledWindow::builder().hscrollbar_policy(gtk::PolicyType::Never).vexpand(true).child(&lists).build();
        root.append(&scroller);
        let target = adw::PropertyAnimationTarget::new(&highlight, "margin-top");
        // Search's glide: it answers in 0.34 s, hardly past its end.
        let spring = adw::SpringParams::new(0.82, 1.0, (2.0 * std::f64::consts::PI / 0.34).powi(2));
        let glide = adw::SpringAnimation::new(&highlight, 0.0, 0.0, spring, target);

        // The site, then the menu.
        let foot = gtk::Box::builder().spacing(2).css_classes(["column-foot"]).build();
        let lock = gtk::Image::builder().pixel_size(12).build();
        let host = gtk::Label::builder().xalign(0.0).ellipsize(pango::EllipsizeMode::Start).css_classes(["host"]).build();
        let line = gtk::Box::builder().spacing(6).build();
        line.append(&lock);
        line.append(&host);
        let site = gtk::Button::builder().child(&line).hexpand(true).visible(false).css_classes(["flat", "site"]).build();
        let space = gtk::Box::builder().hexpand(true).build();
        let menu = gtk::MenuButton::builder().icon_name("open-menu-symbolic").tooltip_text("Seek").css_classes(["flat"]).build();
        foot.append(&site);
        foot.append(&space);
        foot.append(&menu);
        root.append(&foot);
        Self { root, fold, pins, rows, new_tab, highlight, glide, scroller, site, lock, host, space, menu, shown: Held::default() }
    }

    /// The rows for these tabs, in their order. The ones there already stay.
    pub fn set_tabs(&self, tabs: &[Rc<Tab>], active: Option<&Rc<Tab>>) {
        let was = self.shown.take();
        self.shown.set(tabs.to_vec());
        for t in was.iter().filter(|t| !tabs.iter().any(|x| Rc::ptr_eq(x, t))) {
            if t.pinned.get() {
                self.pins.remove(&t.row.get());
            } else {
                self.rows.remove(&t.row.get());
            }
        }
        let mut last: Option<gtk::Widget> = None;
        for t in tabs {
            if t.pinned.get() {
                if t.row.get().parent().is_none() {
                    self.pins.append(&t.row.get());
                }
                continue;
            }
            if t.row.get().parent().is_none() {
                self.rows.insert_child_after(&t.row.get(), last.as_ref());
            } else {
                self.rows.reorder_child_after(&t.row.get(), last.as_ref());
            }
            last = Some(t.row.get());
        }
        self.pins.set_visible(tabs.iter().any(|t| t.pinned.get()));
        self.select(active);
    }

    /// The highlight glides to the row of the tab in front.
    pub fn select(&self, active: Option<&Rc<Tab>>) {
        let shown = self.shown.get();
        for t in shown.iter() {
            let on = active.is_some_and(|a| Rc::ptr_eq(a, t));
            let class = if t.pinned.get() { "active" } else { "selected" };
            if on { t.row.get().add_css_class(class) } else { t.row.get().remove_css_class(class) }
        }
        let place = shown.iter().filter(|t| !t.pinned.get()).position(|t| active.is_some_and(|a| Rc::ptr_eq(a, t)));
        let Some(place) = place else { return self.highlight.set_opacity(0.0) };
        let to = TOP + place as i32 * (ROW + GAP);
        let from = f64::from(self.highlight.margin_top());
        if self.highlight.opacity() == 0.0 || !self.highlight.is_mapped() {
            self.glide.reset();
            self.highlight.set_margin_top(to);
            self.highlight.set_opacity(1.0);
        } else if from != f64::from(to) || self.glide.state() == adw::AnimationState::Playing && self.glide.value_to() != from {
            self.glide.set_value_from(from);
            self.glide.set_value_to(to.into());
            self.glide.set_clamp(to < 2 * ROW); // a margin can't be less than nothing
            crate::motion::note(500);
            self.glide.play();
        }
        let at = self.scroller.vadjustment();
        glib::idle_add_local_once(move || at.clamp_page(f64::from(to - TOP), f64::from(to + ROW + GAP)));
    }

    pub fn set_site(&self, tab: Option<&Rc<Tab>>) {
        let url = tab.filter(|t| !t.failed.get()).map(|t| t.url.get()).unwrap_or_default();
        let host = engine::host_of(&url);
        let on = !host.is_empty() && url.starts_with("http");
        self.site.set_visible(on);
        self.space.set_visible(!on);
        if on {
            let safe = tab.is_some_and(|t| t.safe());
            self.host.set_label(&display(&host));
            show_lock(&self.lock, safe);
        }
    }
}

pub fn show_lock(lock: &gtk::Image, safe: bool) {
    lock.set_icon_name(Some(if safe { "channel-secure-symbolic" } else { "channel-insecure-symbolic" }));
    lock.remove_css_class(if safe { "unsafe" } else { "safe" });
    lock.add_css_class(if safe { "safe" } else { "unsafe" });
}
