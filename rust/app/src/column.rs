//! The tab column: window buttons, pins, the tabs, and the site at its foot; or
//! the same in a strip along the top or the bottom.
//!
//! Laid out like Search's sidebar. One highlight glides between rows; rows make
//! room on the same spring; a row gives a little under a press. What changes the
//! browser (closing, pinning, moving tabs) is the window's to do.

use adw::prelude::*;
use gtk::{gdk, gio, glib, glib::clone, pango, Align, Orientation};
use seek_core::groups::{self, Line};
use seek_core::history::bare;
use seek_core::names::display;
use seek_core::spaces::Space;
use std::cell::{Cell, RefCell};
use std::rc::{Rc, Weak};
use std::time::Duration;

use crate::actions::later;
use crate::engine::{self, host_of};
use crate::group::Group;
use crate::held::Held;
use crate::motion::{self, Moving, ScaleBin};
use crate::pages;
use crate::slots::{Sheet, Slot, GAP, ROW, TAB_MIN};
use crate::tab::Tab;
use crate::timer::Timer;
use crate::window::Window;

const PITCH: i32 = ROW + GAP;
const TOP: i32 = 6; // above the first row
const INSET: i32 = 10; // rows and highlight, from the column's sides
const PIN: i32 = 30; // a pinned tab's square
const PIN_W: i32 = 44; // its width in the column, at the least
const MIN_W: i32 = 176;
const SLIM_W: i32 = 52; // as icons only
const MAX_W: i32 = 440;
const GRIP: i32 = 6; // the width handle
const TAB_W: i32 = 200; // a tab's place in a strip, with room
const CROWDED: i32 = 120; // below this the tabs behind have no close button
const HEAD_W: i32 = 150; // a group's heading in a strip, at most
const NEW_W: i32 = 34; // the strip's new-tab button
const SWIPE: f64 = 50.0; // sideways, brings the next space
const SWIPE_SLACK: f64 = 8.0; // before a gesture is taken for one or the other
const SLIDE: f64 = 0.35; // how much of the column's width a space's row comes from
const REST_MS: u64 = 1000; // on a tab, before it says what it holds
/// For GTK to be done with a drag.
pub const AFTER_DRAG: Duration = Duration::from_millis(60);

/// One row: a tab's, or a group's heading.
struct Face {
    line: Line,
    slot: Slot,
    bin: ScaleBin,
    row: gtk::Box,
    icon: gtk::Box,
    title: gtk::Label,
    sound: gtk::Button,
    close: gtk::Button,
    count: gtk::Label,
}

/// What plays out of sight, as its row shows it.
type Playing = Vec<(u64, bool, String, Option<gdk::Texture>)>;

#[derive(Clone, Copy, PartialEq)]
enum Swipe {
    Unknown,
    Sideways,
    Not,
    Done,
}

pub struct Column {
    pub root: gtk::Box,
    window: Held<Weak<Window>>,
    pub side: Held<String>,
    pub across: Cell<bool>,
    /// Icons only, under each other.
    pub slim: Cell<bool>,
    narrowing: Moving,
    /// The address bar is there too.
    pub bar_says: Cell<bool>,
    pub width: Cell<i32>,
    /// A tab's place in a strip: narrower as there are more.
    pitch: Cell<i32>,
    body: gtk::Box,
    rule: gtk::DrawingArea,
    top: gtk::Box,
    buttons: gtk::Box,
    pub controls: gtk::WindowControls,
    pub controls_end: Cell<bool>,
    between: gtk::Box,
    /// Back, forward and reload, while there is no address bar.
    steps: Held<Option<gtk::Box>>,
    fold: gtk::Button,
    pins: gtk::FlowBox,
    squares: Held<Vec<(u64, gtk::Button, gtk::Box)>>,
    sheet: Sheet,
    scroller: gtk::ScrolledWindow,
    track: gtk::Box,
    highlight: gtk::Box,
    glide: Moving,
    fade: Moving,
    /// Where the highlight is or is going.
    going: Cell<Option<i32>>,
    /// Where to scroll once there is room for it.
    pending: Cell<Option<i32>>,
    rows: gtk::Box,
    faces: RefCell<Vec<Rc<Face>>>,
    new_slot: Slot,
    new_label: gtk::Label,
    rest: gtk::WindowHandle,
    players: gtk::Box,
    playing: Held<Playing>,
    dots: gtk::Box,
    spaces: Held<Vec<Space>>,
    space: Held<String>,
    swiped: Cell<Option<(f64, f64, Swipe)>>,
    /// What the page offers, from the address bar.
    acts: gtk::Box,
    foot: gtk::Box,
    pub site: gtk::Button,
    lock: gtk::Image,
    host: gtk::Label,
    spacer: gtk::Box,
    pub menu: gtk::MenuButton,
    grip: gtk::Box,
    tabs: Held<Vec<Rc<Tab>>>,
    active: Cell<Option<u64>>,
    /// What the menu that is open is for.
    menu_on: Held<Option<Line>>,
    /// The tab being dragged from here.
    pub dragging: Cell<Option<u64>>,
    /// The tab the pointer is on, and what it is told after a while there.
    rested: Cell<Option<u64>>,
    resting: Timer,
    layout: Cell<Option<glib::SignalHandlerId>>,
}

fn down(css: &str) -> gtk::Box {
    let all = gtk::Box::new(Orientation::Vertical, 0);
    if !css.is_empty() {
        all.add_css_class(css);
    }
    all
}

fn dress(widget: &impl IsA<gtk::Widget>, class: &str, on: bool) {
    if on { widget.add_css_class(class) } else { widget.remove_css_class(class) }
}

/// In place of the ones that are there.
fn refill(all: &impl IsA<gtk::Widget>, remove: impl Fn(&gtk::Widget)) {
    while let Some(child) = all.first_child() {
        remove(&child);
    }
}

fn image(icon: &str, size: i32) -> gtk::Image {
    gtk::Image::builder().icon_name(icon).pixel_size(size).build()
}

/// A tab's icon: its own page's, its site's, a letter or a globe.
pub fn fill_icon(holder: &gtk::Box, tab: &Tab, pin: bool) {
    refill(holder, |c| holder.remove(c));
    let url = tab.url.get();
    let icon: gtk::Widget = if let Some(name) = pages::icon_of(&url) {
        let own = image(name, 16);
        own.add_css_class("own-page");
        own.upcast()
    } else if let Some(picture) = tab.favicon.get() {
        gtk::Image::builder().paintable(&picture).pixel_size(16).build().upcast()
    } else if let Some(letter) = engine::letter(&url, &tab.title.get()) {
        let label = gtk::Label::builder().label(letter).css_classes([if pin { "pin-letter" } else { "letter" }]).build();
        if !pin {
            label.set_size_request(16, 16);
        }
        label.upcast()
    } else {
        let globe = image("network-workgroup-symbolic", 16);
        globe.add_css_class(if pin { "pin-globe" } else { "letter-globe" });
        globe.upcast()
    };
    holder.append(&icon);
}

/// The longest run of lines both have, as places in each.
fn common(a: &[Line], b: &[Line]) -> Vec<(usize, usize)> {
    let mut long = vec![vec![0u16; b.len() + 1]; a.len() + 1];
    for i in (0..a.len()).rev() {
        for j in (0..b.len()).rev() {
            long[i][j] = if a[i] == b[j] { long[i + 1][j + 1] + 1 } else { long[i + 1][j].max(long[i][j + 1]) };
        }
    }
    let (mut i, mut j, mut out) = (0, 0, vec![]);
    while i < a.len() && j < b.len() {
        if a[i] == b[j] {
            out.push((i, j));
            (i, j) = (i + 1, j + 1);
        } else if long[i + 1][j] >= long[i][j + 1] {
            i += 1;
        } else {
            j += 1;
        }
    }
    out
}

impl Column {
    pub fn new(width: i32, side: &str) -> Rc<Self> {
        let root = down("column");
        root.set_hexpand(false);
        let over = gtk::Overlay::builder().vexpand(true).build();
        root.append(&over);
        let body = down("");
        over.set_child(Some(&body));
        // Says how long a strip is, as it's laid out: the tabs share that.
        let rule = gtk::DrawingArea::builder().can_target(false).visible(false).build();
        over.add_overlay(&rule);

        // Window buttons and pins; the empty area drags the window.
        let top = down("column-top");
        let buttons = gtk::Box::default();
        let controls = gtk::WindowControls::builder().side(gtk::PackType::Start).valign(Align::Center).build();
        let fold = gtk::Button::builder().valign(Align::Center).css_classes(["fold"]).build();
        let between = gtk::Box::builder().hexpand(true).build();
        buttons.append(&controls);
        buttons.append(&between);
        buttons.append(&fold);
        top.append(&buttons);
        let pins = gtk::FlowBox::builder().selection_mode(gtk::SelectionMode::None).homogeneous(true).column_spacing(6).row_spacing(6);
        let pins = pins.min_children_per_line(1).halign(Align::Start).visible(false).css_classes(["pins"]).build();
        top.append(&pins);
        body.append(&gtk::WindowHandle::builder().child(&top).build());

        // Rows over a track that carries the highlight.
        let highlight = gtk::Box::builder().css_classes(["highlight"]).opacity(0.0).build();
        let track = gtk::Box::builder().orientation(Orientation::Vertical).can_target(false).build();
        track.append(&highlight);
        let rows = down("rows");
        let lists = gtk::Overlay::builder().child(&track).build();
        lists.add_overlay(&rows);
        lists.set_measure_overlay(&rows, true);
        let scroller = gtk::ScrolledWindow::builder().child(&lists).build();
        let sheet = Sheet::new(&scroller);
        sheet.set_vexpand(true);
        body.append(&sheet);
        let new_row = gtk::Box::builder().spacing(8).css_classes(["tab-row", "new-tab"]).height_request(ROW).build();
        let plus = image("list-add-symbolic", 12);
        plus.set_size_request(16, 16);
        let new_label = gtk::Label::builder().label("New tab").xalign(0.0).hexpand(true).build();
        new_row.append(&plus);
        new_row.append(&new_label);
        let new_bin = ScaleBin::new(&new_row);
        let new_slot = Slot::new(Some(new_bin.upcast_ref()), PITCH, false);
        rows.append(&new_slot);
        // In a strip, what is left beside the tabs: it moves the window.
        let rest = gtk::WindowHandle::builder().hexpand(true).visible(false).child(&gtk::Box::default()).width_request(24).build();
        body.append(&rest);

        let players = down("players");
        players.set_visible(false);
        body.append(&players);
        let dots = gtk::Box::builder().spacing(2).visible(false).valign(Align::Center).css_classes(["spaces"]).build();
        body.append(&dots);

        let acts = gtk::Box::default();
        body.append(&acts);

        // The site, then the menu.
        let foot = gtk::Box::builder().spacing(2).css_classes(["column-foot"]).build();
        let lock = image("channel-secure-symbolic", 12);
        // The end of a host says whose it is.
        let host = gtk::Label::builder().xalign(0.0).ellipsize(pango::EllipsizeMode::Start).css_classes(["host"]).build();
        let line = gtk::Box::builder().spacing(6).build();
        line.append(&lock);
        line.append(&host);
        let site = gtk::Button::builder().child(&line).hexpand(true).visible(false).css_classes(["flat", "site"]).build();
        let spacer = gtk::Box::builder().hexpand(true).build();
        let menu = gtk::MenuButton::builder().icon_name("open-menu-symbolic").tooltip_text("Seek").css_classes(["flat"]).build();
        foot.append(&site);
        foot.append(&spacer);
        foot.append(&menu);
        body.append(&foot);

        let grip = gtk::Box::builder().css_classes(["grip"]).width_request(GRIP).build();
        grip.set_cursor(gdk::Cursor::from_name("col-resize", None).as_ref());
        over.add_overlay(&grip);

        let column = Rc::new(Self {
            root,
            window: Held::default(),
            side: Held::default(),
            across: Cell::new(false),
            slim: Cell::new(false),
            narrowing: Moving::default(),
            bar_says: Cell::new(false),
            width: Cell::new(width.clamp(MIN_W, MAX_W)),
            pitch: Cell::new(TAB_W),
            body,
            rule,
            top,
            buttons,
            controls,
            controls_end: Cell::new(false),
            between,
            steps: Held::default(),
            fold,
            pins,
            squares: Held::default(),
            sheet,
            scroller,
            track,
            highlight,
            glide: Moving::default(),
            fade: Moving::default(),
            going: Cell::new(None),
            pending: Cell::new(None),
            rows,
            faces: RefCell::default(),
            new_slot,
            new_label,
            rest,
            players,
            playing: Held::default(),
            dots,
            spaces: Held::default(),
            space: Held::default(),
            swiped: Cell::new(None),
            acts,
            foot,
            site,
            lock,
            host,
            spacer,
            menu,
            grip,
            tabs: Held::default(),
            active: Cell::new(None),
            menu_on: Held::default(),
            dragging: Cell::new(None),
            rested: Cell::new(None),
            resting: Timer::default(),
            layout: Cell::new(None),
        });
        column.listen(&new_bin);
        column.set_side(side);
        column
    }

    pub fn belongs_to(&self, window: &Rc<Window>) {
        self.window.set(Rc::downgrade(window));
    }

    fn with(&self, act: impl FnOnce(&Rc<Window>)) {
        if let Some(w) = self.window.get().upgrade() {
            act(&w);
        }
    }

    /// `act` with the window and the tab of this id, if it's here still.
    fn on_tab(&self, id: u64, act: impl FnOnce(&Rc<Window>, &Rc<Tab>)) {
        if let Some(tab) = self.tab(id) {
            self.with(|w| act(w, &tab));
        }
    }

    fn tab(&self, id: u64) -> Option<Rc<Tab>> {
        self.tabs.get().into_iter().find(|t| t.id == id)
    }

    fn group(&self, id: &str) -> Option<Rc<Group>> {
        self.tabs.get().iter().filter_map(|t| t.group.get()).find(|g| g.id == id)
    }

    fn listen(self: &Rc<Self>, new_bin: &ScaleBin) {
        let column = self;
        self.fold.connect_clicked(clone!(#[weak] column, move |_| column.with(|w| w.fold(!w.folded.get()))));
        self.rule.connect_resize(clone!(#[weak] column, move |_, _, _| later(move || column.fit())));
        self.root.connect_map(clone!(#[weak] column, move |_| {
            // The system's button layout is followed only while shown: a handler left
            // on it would outlive the window.
            if let Some(system) = gtk::Settings::default() {
                let told = system.connect_gtk_decoration_layout_notify(clone!(#[weak] column, move |_| column.layout_controls()));
                if let Some(old) = column.layout.replace(Some(told)) {
                    system.disconnect(old);
                }
            }
            column.layout_controls();
        }));
        self.root.connect_unmap(clone!(#[weak] column, move |_| {
            if let (Some(system), Some(told)) = (gtk::Settings::default(), column.layout.take()) {
                system.disconnect(told);
            }
        }));

        // The last row: a new tab, or the place after the last.
        self.press(new_bin, |column| column.with(|w| w.field.open(crate::field::Mode::New)));
        new_bin.add_controller(self.drop_target(None));
        for at in [self.scroller.vadjustment(), self.scroller.hadjustment()] {
            at.connect_changed(clone!(#[weak] column, move |at| {
                let Some(y) = column.pending.get().filter(|_| at.page_size() > 0.0) else { return };
                let here = *at == column.along();
                if here && f64::from(y + column.step()) <= at.upper() + 1.0 {
                    column.pending.set(None);
                    // The viewport is being laid out and would ignore a new value.
                    later(move || column.scroll_to(y));
                }
            }));
        }
        let turn = gtk::EventControllerScroll::new(gtk::EventControllerScrollFlags::VERTICAL);
        turn.connect_scroll(clone!(#[weak] column, #[upgrade_or] glib::Propagation::Proceed, move |_, _, dy| {
            if !column.across.get() {
                return glib::Propagation::Proceed;
            }
            let at = column.scroller.hadjustment();
            at.set_value(at.value() + dy * f64::from(column.pitch.get()) / 2.0);
            glib::Propagation::Stop
        }));
        self.sheet.add_controller(turn);

        let wheel = gtk::EventControllerScroll::new(gtk::EventControllerScrollFlags::VERTICAL | gtk::EventControllerScrollFlags::DISCRETE);
        wheel.connect_scroll(clone!(#[weak] column, #[upgrade_or] glib::Propagation::Proceed, move |_, _, dy| {
            column.with(|w| {
                let w = w.clone();
                later(move || { w.step_space(if dy > 0.0 { 1 } else { -1 }); });
            });
            glib::Propagation::Stop
        }));
        self.dots.add_controller(wheel);
        // Two fingers sideways over the tabs, before the list scrolls.
        let swipe = gtk::EventControllerScroll::new(gtk::EventControllerScrollFlags::BOTH_AXES);
        swipe.set_propagation_phase(gtk::PropagationPhase::Capture);
        swipe.connect_scroll_begin(clone!(#[weak] column, move |_| column.swiped.set(Some((0.0, 0.0, Swipe::Unknown)))));
        swipe.connect_scroll(clone!(#[weak] column, #[upgrade_or] glib::Propagation::Proceed, move |c, dx, dy| {
            if c.unit() == gdk::ScrollUnit::Surface && column.swipe(dx, dy) { glib::Propagation::Stop } else { glib::Propagation::Proceed }
        }));
        swipe.connect_scroll_end(clone!(#[weak] column, move |_| if column.swiped.take().is_some_and(|s| s.2 == Swipe::Sideways) {
            column.sheet.slide_back(None);
        }));
        self.root.add_controller(swipe);

        let drag = gtk::GestureDrag::new();
        let from = Rc::new(Cell::new(None));
        drag.connect_drag_begin(clone!(#[weak] column, #[strong] from, move |_, x, _| from.set(Some((column.width.get(), column.grip_x(x))))));
        drag.connect_drag_update(clone!(#[weak] column, #[strong] from, move |g, dx, _| {
            if let (Some((width, start)), Some((x, _))) = (from.get(), g.start_point()) {
                let by = (column.grip_x(x + dx) - start) as i32;
                column.set_width(width + if column.side.get() == "right" { -by } else { by });
            }
        }));
        drag.connect_drag_end(clone!(#[weak] column, move |_, _, _| {
            from.set(None);
            column.with(|w| w.app.set("sidebar_width", column.width.get().into()));
        }));
        self.grip.add_controller(drag);

        let act = gio::SimpleAction::new("act", Some(glib::VariantTy::STRING));
        act.connect_activate(clone!(#[weak] column, move |_, said| {
            let Some(action) = said.and_then(|s| s.get::<String>()) else { return };
            let on = column.menu_on.get();
            // The menu hangs from a row that may go.
            later(move || match on {
                Some(Line::Heading(id)) => if let Some(g) = column.group(&id) { column.with(|w| w.group_action(&g, &action)) },
                Some(Line::Tab(id)) => column.on_tab(id, |w, tab| w.tab_action(tab, &action)),
                None => {}
            });
        }));
        let actions = gio::SimpleActionGroup::new();
        actions.add_action(&act);
        self.root.insert_action_group("column", Some(&actions));
    }

    // -- side and width ------------------------------------------------------------------

    pub fn set_side(self: &Rc<Self>, side: &str) {
        let sides = ["left", "right", "top", "bottom"];
        let side = if sides.contains(&side) { side } else { "left" };
        self.side.set(side.into());
        sides.iter().for_each(|s| dress(&self.root, s, *s == side));
        self.turn(matches!(side, "top" | "bottom"));
        self.grip.set_halign(if side == "right" { Align::Start } else { Align::End });
        self.show_folded(false);
        self.layout_controls();
    }

    /// The tabs under each other, or side by side in a strip.
    fn turn(self: &Rc<Self>, across: bool) {
        self.set_slim(false, false);
        self.across.set(across);
        let way = if across { Orientation::Horizontal } else { Orientation::Vertical };
        for all in [&self.body, &self.top, &self.track, &self.rows, &self.players] {
            all.set_orientation(way);
        }
        dress(&self.root, "strip", across);
        self.grip.set_visible(!across);
        self.rule.set_visible(across);
        self.rest.set_visible(across);
        self.between.set_visible(!across);
        // Not what their insides ask for.
        self.sheet.set_hexpand(!across);
        self.foot.set_hexpand(!across);
        self.root.set_vexpand(!across);
        let middle = if across { Align::Center } else { Align::Fill };
        self.foot.set_valign(middle);
        self.pins.set_valign(middle);
        // A long name takes the room there is; it never asks for more.
        self.host.set_max_width_chars(if across { 20 } else { 1 });
        self.host.set_hexpand(!across);
        use gtk::PolicyType as P;
        if across { self.scroller.set_policy(P::External, P::Never) } else { self.scroller.set_policy(P::Never, P::Automatic) }
        self.scroller.set_propagate_natural_width(across);
        self.glide.stop();
        let (valign, halign) = if across { (Align::Center, Align::Start) } else { (Align::Start, Align::Fill) };
        let (top, inset) = if across { (0, 0) } else { (TOP, INSET) };
        for all in [&self.highlight, &self.rows] {
            all.set_valign(valign);
            all.set_halign(halign);
            all.set_margin_top(top);
            all.set_margin_start(inset);
            all.set_margin_end(inset);
        }
        self.rows.set_margin_bottom(if across { 0 } else { 8 });
        self.highlight.set_size_request(if across { self.pitch.get() - GAP } else { -1 }, ROW);
        self.going.set(None);
        self.new_slot.turn(if across { NEW_W } else { PITCH }, across);
        self.new_label.set_visible(!across);
        self.set_width(self.width.get());
        let playing: Vec<_> = self.playing.take().iter().filter_map(|p| self.tab(p.0)).collect();
        self.set_players(&playing);
        self.faces.take().iter().for_each(|f| self.rows.remove(&f.slot));
        let active = self.active.get().and_then(|id| self.tab(id));
        self.set_tabs(self.tabs.get(), active.as_ref(), false);
    }

    /// Down to its icons, or with its titles again.
    pub fn set_slim(self: &Rc<Self>, on: bool, glide: bool) {
        let on = on && !self.across.get();
        if self.slim.get() == on {
            return;
        }
        let from = self.wide();
        self.slim.set(on);
        let way = if on { Orientation::Vertical } else { Orientation::Horizontal };
        dress(&self.root, "slim", on);
        for all in [&self.buttons, &self.foot, &self.dots] {
            all.set_orientation(way);
        }
        let here = |s: &&gtk::Box| s.parent().as_ref() == Some(self.buttons.upcast_ref());
        self.steps.get().iter().filter(here).for_each(|s| s.set_orientation(way));
        if let Some(line) = self.controls.layout_manager().and_downcast::<gtk::BoxLayout>() {
            line.set_orientation(way);
        }
        self.between.set_visible(!on && !self.across.get());
        self.controls.set_halign(if on { Align::Center } else { Align::Fill });
        self.fold.set_halign(if on { Align::Center } else { Align::Fill });
        self.grip.set_visible(!on && !self.across.get());
        self.new_label.set_visible(!on && !self.across.get());
        self.host.set_visible(!on);
        self.acts.set_halign(if on { Align::Center } else { Align::Fill });
        if let Some(line) = self.host.parent() {
            line.set_halign(if on { Align::Center } else { Align::Fill });
        }
        self.spacer.set_visible(!on && !self.site.is_visible());
        self.faces.borrow().iter().for_each(|f| self.trim(f));
        self.players.set_visible(!on && !self.playing.get().is_empty());
        self.set_width(self.width.get());
        self.layout_controls();
        self.place(self.active.get(), false, None);
        self.narrowing.stop();
        if glide {
            let root = &self.root;
            root.set_width_request(from);
            let step = clone!(#[weak] root, move |v: f64| root.set_width_request(v.round() as i32));
            self.narrowing.go_clamped(&self.root, from.into(), self.wide().into(), motion::OUT, step);
        }
    }

    /// What a row has no room for as an icon. Its tooltip says it.
    fn trim(&self, f: &Face) {
        let slim = self.slim.get();
        f.title.set_visible(!slim);
        f.count.set_visible(!slim && matches!(f.line, Line::Heading(_)));
        f.icon.set_halign(if slim { Align::Center } else { Align::Fill });
        f.icon.set_hexpand(slim);
        if slim {
            f.close.set_visible(false);
            f.sound.set_visible(false);
        }
    }

    /// How far it reaches in from its edge.
    pub fn extent(&self) -> i32 {
        if self.across.get() {
            self.root.measure(Orientation::Vertical, -1).1
        } else {
            self.wide().max(self.root.measure(Orientation::Horizontal, -1).0)
        }
    }

    fn wide(&self) -> i32 {
        if self.slim.get() { SLIM_W } else { self.width.get() }
    }

    pub fn show_folded(&self, folded: bool) {
        let right = if self.side.get() == "right" { "-right" } else { "" };
        self.fold.set_icon_name(&format!("sidebar-show{right}-symbolic"));
        let what = if self.across.get() { "the tabs" } else { "the tab column" };
        self.fold.set_tooltip_text(Some(&format!("{} {what} (Ctrl+S)", if folded { "Show" } else { "Collapse" })));
    }

    /// The window's own buttons, on the column's outer corner; in a strip, at the end
    /// where the desktop has them. At the bottom they are in the row above the page.
    fn layout_controls(&self) {
        let layout = gtk::Settings::default().and_then(|s| s.gtk_decoration_layout()).unwrap_or_else(|| ":close".into());
        let (first, last) = layout.split_once(':').unwrap_or((&layout, ""));
        let has = |part: &str, b: &str| part.split(',').any(|x| x == b);
        let across = self.across.get();
        let end = self.side.get() == "right" || across && !has(first, "close");
        let order = if end { ["minimize", "maximize", "close"] } else { ["close", "minimize", "maximize"] };
        let order = order.into_iter().filter(|b| has(first, b) || has(last, b)).collect::<Vec<_>>().join(",");
        self.controls.set_side(if end { gtk::PackType::End } else { gtk::PackType::Start });
        self.controls.set_decoration_layout(Some(&if end { format!(":{order}") } else { format!("{order}:") }));
        self.controls_end.set(end);
        if self.side.get() == "bottom" {
            return;
        }
        let home = if across && end { &self.body } else { &self.buttons };
        if self.controls.parent().as_ref() != Some(home.upcast_ref()) {
            if let Some(old) = self.controls.parent().and_downcast::<gtk::Box>() {
                old.remove(&self.controls);
            }
            home.append(&self.controls);
        }
        if home == &self.buttons {
            let steps = self.steps.get();
            let mut order: Vec<&gtk::Widget> = vec![self.controls.upcast_ref(), self.between.upcast_ref(), self.fold.upcast_ref()];
            if let Some(s) = steps.as_ref().filter(|s| s.parent().as_ref() == Some(self.buttons.upcast_ref())) {
                order.insert(2, s.upcast_ref());
            }
            let last = |w: &gtk::Widget| if self.buttons.last_child().as_ref() != Some(w) { w.insert_before(&self.buttons, None::<&gtk::Widget>) };
            if end { order.into_iter().rev().for_each(last) } else { order.into_iter().for_each(last) }
        }
    }

    /// What the address bar has for the page, while it is hidden.
    pub fn take_from(&self, bar: &crate::bar::Bar) {
        let steps = &bar.steps;
        if steps.parent().as_ref() != Some(self.buttons.upcast_ref()) {
            [steps.upcast_ref::<gtk::Widget>(), bar.acts.upcast_ref(), bar.more.upcast_ref()].into_iter().for_each(crate::bar::leave);
            steps.set_orientation(if self.slim.get() { Orientation::Vertical } else { Orientation::Horizontal });
            self.buttons.append(steps);
            self.steps.set(Some(steps.clone()));
            self.acts.append(&bar.acts);
            self.foot.insert_child_after(&bar.more, Some(&self.spacer));
        }
        self.layout_controls();
    }

    pub fn set_width(&self, width: i32) {
        self.width.set(width.clamp(MIN_W, MAX_W));
        self.root.set_width_request(if self.across.get() { -1 } else { self.wide() });
        self.line_pins();
    }

    /// A FlowBox asks for room for a full line; that line is kept inside the column.
    /// A strip has them all in one.
    fn line_pins(&self) {
        let all = self.squares.get().len().max(1) as i32;
        let room = ((self.wide() - 2 * INSET + 6) / (PIN_W + 6)).max(1);
        // Few of them share the line; more go on below.
        let n = if self.across.get() { all } else { room.min(all) } as u32;
        let wide = !self.across.get() && !self.slim.get();
        self.pins.set_halign(if wide { Align::Fill } else if self.slim.get() { Align::Center } else { Align::Start });
        let min = if self.across.get() || wide { n } else { 1 };
        // The least may never be above the most.
        self.pins.set_min_children_per_line(1);
        self.pins.set_max_children_per_line(n);
        self.pins.set_min_children_per_line(min);
    }

    fn grip_x(&self, x: f64) -> f64 {
        let root = self.grip.root().and_then(|r| self.grip.compute_point(&r, &gtk::graphene::Point::new(x as f32, 0.0)));
        root.map_or(x, |p| p.x().into())
    }

    // -- in a strip ----------------------------------------------------------------------------

    /// The place a row has in the list, along it.
    fn room(&self, line: &Line, bin: Option<&ScaleBin>) -> i32 {
        match line {
            _ if !self.across.get() => PITCH,
            Line::Heading(_) => bin.map_or(HEAD_W, |b| (b.measure(Orientation::Horizontal, -1).1 + GAP).min(HEAD_W)),
            Line::Tab(_) => self.pitch.get(),
        }
    }

    fn step(&self) -> i32 {
        if self.across.get() { self.pitch.get() } else { PITCH }
    }

    fn along(&self) -> gtk::Adjustment {
        if self.across.get() { self.scroller.hadjustment() } else { self.scroller.vadjustment() }
    }

    #[cfg(feature = "drive")]
    pub fn pitch(&self) -> i32 {
        self.pitch.get()
    }

    /// Share the strip among the tabs, now that it's this long.
    fn fit(&self) {
        let long = self.rule.width();
        if !self.across.get() || long <= 0 {
            return;
        }
        let faces = self.faces.borrow().clone();
        let heads: Vec<_> = faces.iter().filter(|f| matches!(f.line, Line::Heading(_))).collect();
        let mut used = NEW_W + heads.iter().map(|f| self.room(&f.line, Some(&f.bin))).sum::<i32>();
        let mut child = self.body.first_child();
        while let Some(part) = child {
            if part != *self.sheet.upcast_ref::<gtk::Widget>() && part.is_visible() {
                used += part.measure(Orientation::Horizontal, -1).1;
            }
            child = part.next_sibling();
        }
        let tabs = (faces.len() - heads.len()) as i32;
        let pitch = if tabs > 0 { ((long - used) / tabs).clamp(TAB_MIN, TAB_W) } else { TAB_W };
        if self.pitch.replace(pitch) != pitch {
            self.highlight.set_size_request(pitch - GAP, ROW);
        }
        for f in &faces {
            let room = self.room(&f.line, Some(&f.bin));
            if f.slot.full() != room {
                f.slot.set_full(room);
            }
        }
        if self.row_of(self.active.get()).is_some() {
            self.place(self.active.get(), false, None);
        }
    }

    // -- the site at the foot -------------------------------------------------------------------

    pub fn set_site(&self, tab: Option<&Rc<Tab>>) {
        let url = tab.filter(|t| !t.failed.get()).map(|t| t.url.get()).unwrap_or_default();
        let show = |on: bool| {
            self.site.set_visible(on);
            self.spacer.set_visible(!on && !self.slim.get());
        };
        if url.starts_with("file://") {
            // Your own file: its name, and no lock (there's no connection).
            let path = glib::filename_from_uri(&url).ok().and_then(|(p, _)| p.file_name().map(|n| n.to_string_lossy().into_owned()));
            let name = path.unwrap_or_else(|| bare(&url).into());
            self.host.set_label(&name);
            self.lock.set_icon_name(Some("x-office-document-symbolic"));
            self.lock.remove_css_class("safe");
            self.lock.remove_css_class("unsafe");
            self.site.set_tooltip_text(Some(&format!("{name} — your own file · Site Information (Ctrl+I)")));
            return show(true);
        }
        let host = host_of(&url);
        // A strip's room is the tabs': the address bar has the site and its card.
        if host.is_empty() || !url.starts_with("http") || self.across.get() && self.bar_says.get() {
            return show(false);
        }
        let (host, safe) = (display(&host), tab.is_some_and(|t| t.safe()));
        self.host.set_label(&host);
        show_lock(&self.lock, safe);
        let how = if safe { "secure connection" } else { "not secure" };
        self.site.set_tooltip_text(Some(&format!("{host} — {how} · Site Information (Ctrl+I)")));
        show(true);
    }

    /// What the site card hangs from for `tab`: its row or its pin.
    pub fn anchor_for(&self, tab: &Rc<Tab>) -> Option<gtk::Widget> {
        let pin = self.squares.get().into_iter().find(|s| s.0 == tab.id).map(|s| s.1.upcast());
        pin.or_else(|| self.face(&Line::Tab(tab.id)).map(|f| f.bin.clone().upcast()))
    }

    // -- tabs ------------------------------------------------------------------------------------

    fn face(&self, line: &Line) -> Option<Rc<Face>> {
        self.faces.borrow().iter().find(|f| f.line == *line).cloned()
    }

    fn row_of(&self, id: Option<u64>) -> Option<usize> {
        self.faces.borrow().iter().position(|f| id.is_some_and(|id| f.line == Line::Tab(id)))
    }

    fn lines(&self, active: Option<u64>) -> Vec<Line> {
        let folded = |id: &str| self.group(id).is_some_and(|g| g.collapsed.get());
        groups::lines(&crate::rows::seats(&self.tabs.get()), active, folded)
    }

    /// Show `tabs` in this order. Without `animate` the highlight is put in place at
    /// once; with it, the rows that come and go make or give up room.
    pub fn set_tabs(self: &Rc<Self>, tabs: Vec<Rc<Tab>>, active: Option<&Rc<Tab>>, animate: bool) {
        let was = self.row_of(self.active.get()).is_some();
        let pinned: Vec<_> = tabs.iter().filter(|t| t.pinned.get() && t.group.get().is_none()).cloned().collect();
        self.tabs.set(tabs);
        let active = active.map(|t| t.id);
        self.set_pins(&pinned);
        self.reflow(self.lines(active), animate && !motion::reduced());
        let faces = self.faces.borrow().clone();
        for f in &faces {
            let tab = if let Line::Tab(id) = f.line { self.tab(id) } else { None };
            let pair = tab.as_ref().and_then(|t| t.pair.get()).map(|p| p.tabs());
            let at = pair.and_then(|p| p.iter().position(|t| f.line == Line::Tab(t.id)));
            dress(&f.slot, "split-first", at == Some(0));
            dress(&f.slot, "split-second", at == Some(1));
            if let Some(tab) = tab {
                let group = tab.group.get();
                dress(&f.row, "in-group", group.is_some());
                (0..groups::COLOURS).for_each(|i| dress(&f.row, &format!("colour-{i}"), group.as_ref().is_some_and(|g| g.colour.get() == i)));
            }
            self.show(f);
        }
        self.place(active, animate, Some(was));
        self.fit();
    }

    /// The rows for these lines. The ones there already stay.
    fn reflow(self: &Rc<Self>, shown: Vec<Line>, animate: bool) {
        let mut old = self.faces.take();
        let was: Vec<_> = old.iter().map(|f| f.line.clone()).collect();
        let (mut order, mut new) = (vec![], vec![]);
        let (mut i, mut j) = (0, 0);
        let across = self.across.get();
        let same = common(&was, &shown);
        for (a, b) in same.into_iter().chain([(was.len(), shown.len())]) {
            for line in &was[i..a] {
                let slot = if shown.contains(line) {
                    if !animate {
                        continue;
                    }
                    // The place a moved row leaves behind.
                    let slot = Slot::new(None, self.room(line, None), across);
                    self.rows.append(&slot);
                    slot
                } else {
                    match old.iter().find(|f| f.line == *line) {
                        Some(face) => face.slot.clone(),
                        None => continue,
                    }
                };
                slot.set_can_target(false);
                let rows = &self.rows;
                if animate {
                    slot.glide(0.0, motion::GLIDE, clone!(#[weak] rows, move |slot| if slot.parent().as_ref() == Some(rows.upcast_ref()) { rows.remove(slot) }));
                    order.push(slot);
                } else {
                    slot.stop();
                    rows.remove(&slot);
                }
            }
            for line in &shown[j..b] {
                let face = match old.iter().position(|f| f.line == *line) {
                    Some(at) => old.remove(at),
                    None => self.make(line.clone()),
                };
                if animate {
                    face.slot.from_nothing();
                    face.slot.glide(face.slot.full().into(), motion::GLIDE, |_| {});
                }
                order.push(face.slot.clone());
                new.push(face);
            }
            if b < shown.len() {
                let at = old.iter().position(|f| f.line == shown[b]);
                if let Some(face) = at.map(|at| old.remove(at)) {
                    order.push(face.slot.clone());
                    new.push(face);
                }
            }
            (i, j) = ((a + 1).min(was.len()), (b + 1).min(shown.len()));
        }
        let mut last: Option<Slot> = None;
        for slot in order {
            if slot.parent().is_none() {
                self.rows.append(&slot);
            }
            self.rows.reorder_child_after(&slot, last.as_ref());
            last = Some(slot);
        }
        self.rows.reorder_child_after(&self.new_slot, last.as_ref());
        self.faces.replace(new);
    }

    /// Scroll the tab's row into view, and glide the highlight to it.
    pub fn select(self: &Rc<Self>, tab: Option<&Rc<Tab>>) {
        let (id, now) = (tab.map(|t| t.id), self.faces.borrow().iter().map(|f| f.line.clone()).collect::<Vec<_>>());
        if self.lines(id) != now {
            self.set_tabs(self.tabs.get(), tab, true); // a folded group shows the tab in front
        } else {
            self.place(id, true, None);
        }
    }

    /// `was`: whether the highlight was on a row before, when the rows have changed.
    fn place(&self, active: Option<u64>, glide: bool, was: Option<bool>) {
        let was = was.unwrap_or_else(|| self.row_of(self.active.get()).is_some());
        self.active.set(active);
        self.squares.get().iter().for_each(|(id, b, _)| dress(b, "active", Some(*id) == active));
        let (across, faces) = (self.across.get(), self.faces.borrow().clone());
        for f in &faces {
            let on = active.is_some_and(|id| f.line == Line::Tab(id));
            dress(&f.row, "selected", on);
            // In a crowded strip the title has the room; a middle click closes too.
            f.close.set_visible(matches!(f.line, Line::Tab(_)) && !self.slim.get() && (on || !across || self.pitch.get() >= CROWDED));
        }
        let light = &self.highlight;
        let fade = |to: f64| {
            if glide && !motion::reduced() {
                self.fade.go(light, light.opacity(), to, motion::QUICK, clone!(#[weak] light, move |v| light.set_opacity(v)), || {});
            } else {
                self.fade.stop();
                light.set_opacity(to);
            }
        };
        let Some(row) = self.row_of(active) else { return fade(0.0) };
        let y = if across { 0 } else { TOP } + faces[..row].iter().map(|f| f.slot.full()).sum::<i32>();
        self.scroll_to(y);
        let put = clone!(#[weak] light, move |v: f64| {
            let v = v.round().max(0.0) as i32;
            if across { light.set_margin_start(v) } else { light.set_margin_top(v) }
        });
        let to = self.going.replace(Some(y));
        if glide && was && light.opacity() > 0.01 {
            fade(1.0);
            if to != Some(y) {
                let from = if across { light.margin_start() } else { light.margin_top() };
                let go = if y < 2 * ROW { Moving::go_clamped } else { |m: &Moving, w: &gtk::Box, a, b, k, s| m.go(w, a, b, k, s, || {}) };
                go(&self.glide, light, from.into(), y.into(), motion::GLIDE, put);
            }
        } else {
            self.glide.stop();
            put(y.into());
            fade(1.0);
        }
    }

    fn scroll_to(&self, y: i32) {
        let (at, top, room) = (self.along(), if self.across.get() { 0 } else { TOP }, self.step());
        let (y, page) = (f64::from(y), at.page_size());
        if page <= 0.0 || y + f64::from(room) > at.upper() + 1.0 {
            self.pending.set(Some(y as i32)); // not laid out yet, or its place is still growing
            return;
        }
        let was = at.value();
        at.clamp_page((y - f64::from(top)).max(0.0), y + f64::from(room));
        if at.value() != was {
            // Set while the viewport is being laid out, it is kept but not shown.
            let scroller = &self.scroller;
            later(clone!(#[weak] scroller, move || if let Some(view) = scroller.child() { view.queue_allocate() }));
        }
    }

    pub fn update(&self, tab: &Rc<Tab>) {
        if let Some((_, b, icon)) = self.squares.get().iter().find(|s| s.0 == tab.id) {
            fill_icon(icon, tab, true);
            b.set_tooltip_text(Some(&tab.shown_title()));
            dress(b, "asleep", tab.asleep());
        } else if let Some(face) = self.face(&Line::Tab(tab.id)) {
            self.show(&face);
        }
    }

    /// The row, as things are.
    fn show(&self, f: &Face) {
        match &f.line {
            Line::Heading(id) => {
                let Some(g) = self.group(id) else { return };
                let inside = self.tabs.get().iter().filter(|t| t.group.get().is_some_and(|x| x.id == *id)).count();
                let folded = g.collapsed.get();
                refill(&f.icon, |c| f.icon.remove(c));
                let mark = image(match (g.pinned, folded) {
                    (true, true) => "folder-symbolic",
                    (true, false) => "folder-open-symbolic",
                    (false, true) => "pan-end-symbolic",
                    (false, false) => "pan-down-symbolic",
                }, 12);
                mark.set_size_request(16, 16);
                f.icon.append(&mark);
                let name = g.name.get();
                f.title.set_label(&name);
                f.count.set_label(&if folded { inside.to_string() } else { String::new() });
                f.row.set_tooltip_text(Some(&format!("{name} · {inside} tab{}", if inside == 1 { "" } else { "s" })));
                (0..groups::COLOURS).for_each(|i| dress(&f.row, &format!("colour-{i}"), i == g.colour.get()));
            }
            Line::Tab(id) => {
                let Some(tab) = self.tab(*id) else { return };
                let (title, url) = (tab.shown_title(), tab.url.get());
                f.title.set_label(&title);
                let marks = if !self.slim.get() { "" } else if tab.muted() { "\nMuted" } else if tab.audible() { "\nPlaying sound" } else { "" };
                f.row.set_tooltip_text(Some(&if url.is_empty() { title } else { format!("{title}\n{}{marks}", bare(&url)) }));
                dress(&f.row, "loud", tab.audible() && !tab.muted());
                fill_icon(&f.icon, &tab, false);
                dress(&f.row, "asleep", tab.asleep());
                let muted = tab.muted();
                f.sound.set_visible(!self.slim.get() && (muted || tab.audible()));
                f.sound.set_icon_name(if muted { "audio-volume-muted-symbolic" } else { "audio-volume-high-symbolic" });
                f.sound.set_tooltip_text(Some(if muted { "Unmute" } else { "Mute" }));
            }
        }
    }

    // -- building ----------------------------------------------------------------------------------

    fn set_pins(self: &Rc<Self>, pinned: &[Rc<Tab>]) {
        let same = {
            let now = self.squares.get();
            now.len() == pinned.len() && now.iter().zip(pinned).all(|(s, t)| s.0 == t.id)
        };
        if !same {
            refill(&self.pins, |c| self.pins.remove(c));
            let square = |tab: &Rc<Tab>| {
                let icon = gtk::Box::builder().halign(Align::Center).valign(Align::Center).build();
                let b = gtk::Button::builder().child(&icon).css_classes(["pin"]).width_request(PIN).height_request(PIN).build();
                let (column, id) = (self, tab.id);
                b.connect_clicked(clone!(#[weak] column, move |_| column.on_tab(id, |w, tab| w.show_tab(tab))));
                self.clicks(&b, Line::Tab(id), None);
                let over = gtk::EventControllerMotion::new();
                over.connect_enter(clone!(#[weak] column, move |_, _, _| column.on_tab(id, |w, tab| w.pin_hover(Some(tab)))));
                over.connect_leave(clone!(#[weak] column, move |_| column.with(|w| w.pin_hover(None))));
                b.add_controller(over);
                self.pins.append(&b);
                if let Some(holder) = b.parent() {
                    holder.set_focusable(false);
                }
                (id, b, icon)
            };
            self.squares.set(pinned.iter().map(square).collect());
        }
        pinned.iter().for_each(|t| self.update(t));
        self.line_pins();
        self.pins.set_visible(!pinned.is_empty());
    }

    fn make(self: &Rc<Self>, line: Line) -> Rc<Face> {
        let heading = matches!(line, Line::Heading(_));
        let row = gtk::Box::builder().spacing(8).css_classes(["tab-row"]).height_request(ROW).build();
        let icon = gtk::Box::builder().valign(Align::Center).width_request(16).height_request(16).build();
        let title = gtk::Label::builder().xalign(0.0).hexpand(true).ellipsize(pango::EllipsizeMode::End).css_classes(["title"]).build();
        let sound = gtk::Button::builder().valign(Align::Center).visible(false).css_classes(["tab-close", "audio"]).build();
        let close = gtk::Button::builder().icon_name("window-close-symbolic").valign(Align::Center).tooltip_text("Close Tab").visible(!heading);
        let close = close.css_classes(["tab-close"]).build();
        let count = gtk::Label::builder().css_classes(["count"]).visible(heading).build();
        row.append(&icon);
        row.append(&title);
        if heading {
            row.add_css_class("group-row");
            row.append(&count);
        } else {
            row.append(&sound);
            row.append(&close);
        }
        let bin = ScaleBin::new(&row);
        let column = self;
        let press: Rc<dyn Fn(&Rc<Self>)> = match line.clone() {
            Line::Heading(id) => Rc::new(move |column| if let Some(g) = column.group(&id) { column.with(|w| w.group_action(&g, "fold")) }),
            // The tab you're on: a click shows its site card.
            Line::Tab(id) => Rc::new(move |column| column.on_tab(id, |w, tab| {
                if column.active.get() == Some(id) { w.open_site_card(tab, column.anchor_for(tab)) } else { w.show_tab(tab) }
            })),
        };
        self.clicks(&bin, line.clone(), Some(press));
        if let Line::Tab(id) = line {
            close.connect_clicked(clone!(#[weak] column, move |_| later(move || column.on_tab(id, |w, tab| w.close_tab(tab)))));
            sound.connect_clicked(clone!(#[weak] column, move |_| column.on_tab(id, |w, tab| w.mute(tab))));
            let over = gtk::EventControllerMotion::new();
            over.connect_enter(clone!(#[weak] column, move |_, _, _| column.over(Some(id))));
            over.connect_leave(clone!(#[weak] column, move |_| column.over(None)));
            bin.add_controller(over);
        }
        let what = match &line {
            Line::Heading(id) => format!("group:{id}"),
            Line::Tab(id) => id.to_string(),
        };
        let source = gtk::DragSource::builder().actions(gdk::DragAction::MOVE).content(&gdk::ContentProvider::for_value(&what.to_value())).build();
        source.connect_drag_begin(clone!(#[weak] column, #[weak] row, #[strong] line, move |s, _| {
            s.set_icon(Some(&gtk::WidgetPaintable::new(Some(&row))), 20, 14);
            if let Line::Tab(id) = line {
                column.dragging.set(Some(id));
            }
        }));
        source.connect_drag_cancel(clone!(#[weak] column, #[upgrade_or] false, move |_, _, why| {
            // Wayland calls every drag that ended without a drop an error, Escape too:
            // it was let go outside if it had left the window before.
            let tab = column.dragging.take();
            let mut left = false;
            column.with(|w| left = w.left_with_tab());
            let outside = why == gdk::DragCancelReason::NoTarget || why == gdk::DragCancelReason::Error && left;
            if let Some(id) = tab.filter(|_| outside) {
                glib::timeout_add_local_once(AFTER_DRAG, move || column.on_tab(id, |w, tab| w.tear_off(tab)));
            }
            false
        }));
        source.connect_drag_end(clone!(#[weak] column, move |_, _, _| column.dragging.set(None)));
        bin.add_controller(source);
        bin.add_controller(self.drop_target(Some(line.clone())));
        let slot = Slot::new(Some(bin.upcast_ref()), self.room(&line, Some(&bin)), self.across.get());
        let face = Rc::new(Face { line, slot, bin, row, icon, title, sound, close, count });
        self.trim(&face);
        face
    }

    /// It gives under a press, and `act` when that is over.
    fn press(self: &Rc<Self>, bin: &ScaleBin, act: impl Fn(&Rc<Self>) + 'static) {
        let (column, click) = (self, gtk::GestureClick::new());
        click.connect_pressed(clone!(#[weak] bin, move |_, _, _, _| bin.press(true)));
        click.connect_stopped(clone!(#[weak] bin, move |_| bin.press(false)));
        click.connect_released(clone!(#[weak] column, #[weak] bin, move |_, _, _, _| {
            bin.press(false);
            act(&column);
        }));
        bin.add_controller(click);
    }

    /// The other buttons, and the first one with `press`.
    fn clicks(self: &Rc<Self>, widget: &impl IsA<gtk::Widget>, line: Line, press: Option<Rc<dyn Fn(&Rc<Self>)>>) {
        if let (Some(press), Some(bin)) = (press, widget.dynamic_cast_ref::<ScaleBin>()) {
            self.press(bin, move |column| press(column));
        }
        let (column, widget) = (self, widget.upcast_ref::<gtk::Widget>());
        let menu = gtk::GestureClick::builder().button(3).build();
        menu.connect_pressed(clone!(#[weak] column, #[weak] widget, #[strong] line, move |g, _, x, y| {
            g.set_state(gtk::EventSequenceState::Claimed);
            let model = match &line {
                Line::Heading(id) => column.group(id).map(|g| group_menu(&g)),
                Line::Tab(id) => column.tab(*id).map(|t| column.tab_menu(&t)),
            };
            column.menu_on.set(Some(line.clone()));
            if let Some(model) = model {
                show_menu(&widget, &model, x, y);
            }
        }));
        widget.add_controller(menu);
        if let Line::Tab(id) = line {
            let middle = gtk::GestureClick::builder().button(2).build();
            middle.connect_released(clone!(#[weak] column, move |_, _, _, _| later(move || column.on_tab(id, |w, tab| w.close_tab(tab)))));
            widget.add_controller(middle);
        }
    }

    /// The pointer came to this tab's row (None: it left).
    fn over(self: &Rc<Self>, tab: Option<u64>) {
        self.resting.stop();
        // Its title again, and nothing else: GTK is still using what was under the
        // pointer, and crashes if that is taken out here.
        let was = self.rested.replace(tab).and_then(|id| self.tab(id));
        if let Some((tab, face)) = was.and_then(|t| Some((t.clone(), self.face(&Line::Tab(t.id))?))) {
            face.title.set_label(&tab.shown_title());
        }
        if let Some(id) = tab {
            let column = self;
            self.resting.start(REST_MS, clone!(#[weak] column, move || column.on_tab(id, |w, tab| w.weigh(tab))));
        }
    }

    /// In place of its title, for as long as the pointer stays.
    pub fn say(&self, tab: &Rc<Tab>, text: &str) {
        if let Some(face) = self.face(&Line::Tab(tab.id)).filter(|_| self.rested.get() == Some(tab.id)) {
            face.title.set_label(text);
        }
    }

    fn drop_target(self: &Rc<Self>, onto: Option<Line>) -> gtk::DropTarget {
        let (column, target) = (self, gtk::DropTarget::new(glib::Type::STRING, gdk::DragAction::MOVE));
        target.connect_drop(clone!(#[weak] column, #[upgrade_or] false, move |_, said, _, _| {
            said.get::<String>().is_ok_and(|what| column.dropped(&what, onto.clone()))
        }));
        target
    }

    /// Something from the column let go on a tab, a group's heading, or (None) the
    /// last row. The row it began in stays until the drag is over.
    fn dropped(self: &Rc<Self>, what: &str, onto: Option<Line>) -> bool {
        let Some(w) = self.window.get().upgrade() else { return false };
        let tabs = self.tabs.get();
        let on_group = |id: &str| self.group(id);
        let soon = |act: Box<dyn FnOnce()>| {
            glib::timeout_add_local_once(AFTER_DRAG, act);
            true
        };
        if let Some(group) = what.strip_prefix("group:").and_then(on_group) {
            let before = match &onto {
                Some(Line::Heading(id)) => tabs.iter().find(|t| t.group.get().is_some_and(|g| g.id == *id)).cloned(),
                Some(Line::Tab(id)) => self.tab(*id),
                None => None,
            };
            return soon(Box::new(move || w.move_group(&group, before.as_ref())));
        }
        let Some(moving) = what.parse().ok().and_then(|id| self.tab(id)) else {
            return w.tab_in(what, onto);
        };
        match onto {
            Some(Line::Tab(id)) if id == moving.id => false,
            Some(Line::Heading(id)) => {
                let Some(group) = on_group(&id).filter(|g| g.pinned || !moving.pinned.get()) else { return false };
                soon(Box::new(move || w.put_in(&moving, &group)))
            }
            onto => {
                let on = if let Some(Line::Tab(id)) = onto { self.tab(id) } else { None };
                let into = on.as_ref().and_then(|t| t.group.get());
                if moving.pinned.get() && !into.as_ref().is_some_and(|g| g.pinned) {
                    return false;
                }
                let rest: Vec<_> = tabs.iter().filter(|t| t.id != moving.id).collect();
                let index = on.and_then(|on| rest.iter().position(|t| t.id == on.id)).unwrap_or(rest.len());
                soon(Box::new(move || w.move_tab(&moving, index, into)))
            }
        }
    }

    // -- what plays out of sight ---------------------------------------------------------------------

    /// A row for each of these, with play and pause.
    pub fn set_players(self: &Rc<Self>, tabs: &[Rc<Tab>]) {
        let now: Playing = tabs.iter().map(|t| (t.id, t.halted.get(), t.shown_title(), t.favicon.get())).collect();
        if now == self.playing.get() {
            return;
        }
        self.playing.set(now);
        refill(&self.players, |c| self.players.remove(c));
        for tab in tabs {
            let line = gtk::Box::builder().spacing(8).build();
            let icon = gtk::Box::builder().valign(Align::Center).width_request(16).height_request(16).build();
            fill_icon(&icon, tab, false);
            line.append(&icon);
            let title = gtk::Label::builder().label(tab.shown_title()).xalign(0.0).hexpand(true).ellipsize(pango::EllipsizeMode::End);
            line.append(&title.max_width_chars(if self.across.get() { 14 } else { 1 }).build());
            let go = gtk::Button::builder().child(&line).hexpand(true).tooltip_text("Go to the tab").build();
            go.connect_clicked(clone!(#[weak] tab, move |_| later(move || if let Some(w) = tab.window() { w.show_tab(&tab) })));
            let halted = tab.halted.get();
            let icon = if halted { "media-playback-start-symbolic" } else { "media-playback-pause-symbolic" };
            let stop = gtk::Button::builder().icon_name(icon).tooltip_text(if halted { "Play" } else { "Pause" }).css_classes(["play-pause"]).build();
            stop.connect_clicked(clone!(#[weak] tab, move |_| later(move || if let Some(w) = tab.window() { w.play_pause(&tab) })));
            let row = gtk::Box::default();
            row.append(&go);
            row.append(&stop);
            self.players.append(&row);
        }
        self.players.set_visible(!tabs.is_empty() && !self.slim.get());
    }

    // -- the spaces ------------------------------------------------------------------------------------

    pub fn set_spaces(self: &Rc<Self>, spaces: Vec<Space>, current: &str) {
        self.space.set(current.into());
        refill(&self.dots, |c| self.dots.remove(c));
        let column = self;
        let alone = spaces.len() < 2;
        for (i, s) in spaces.iter().enumerate() {
            let key = if i < 9 { format!(" (Ctrl+Alt+{})", i + 1) } else { String::new() };
            let b = gtk::Button::builder().icon_name(format!("{}-symbolic", s.icon)).tooltip_text(format!("{}{key}", s.name)).build();
            b.add_css_class("flat");
            b.add_css_class(&format!("colour-{}", s.colour));
            dress(&b, "current", s.id == current);
            let id = s.id.clone();
            b.connect_clicked(clone!(#[weak] column, #[strong] id, move |b| column.with(|w| {
                if alone { // nowhere to go: what can be done with it
                    return w.space_menu(&id, b.upcast_ref());
                }
                let (w, id) = (w.clone(), id.clone());
                later(move || w.go_space(&id, None));
            })));
            let menu = gtk::GestureClick::builder().button(3).build();
            menu.connect_pressed(clone!(#[weak] column, #[weak] b, #[strong] id, move |_, _, _, _| column.with(|w| w.space_menu(&id, b.upcast_ref()))));
            b.add_controller(menu);
            let drop = gtk::DropTarget::new(glib::Type::STRING, gdk::DragAction::MOVE);
            drop.connect_drop(clone!(#[weak] column, #[upgrade_or] false, move |_, _, _, _| {
                let Some(tab) = column.dragging.get().filter(|_| id != column.space.get()) else { return false };
                let id = id.clone();
                glib::timeout_add_local_once(AFTER_DRAG, move || column.on_tab(tab, |w, tab| w.move_to_space(tab, &id)));
                true
            }));
            b.add_controller(drop);
            self.dots.append(&b);
        }
        let add = gtk::Button::builder().icon_name("list-add-symbolic").tooltip_text("New Space…").css_classes(["flat", "add"]).build();
        add.connect_clicked(clone!(#[weak] column, move |_| column.with(|w| w.new_space())));
        self.dots.append(&add);
        self.dots.set_visible(!spaces.is_empty());
        self.spaces.set(spaces);
    }

    /// The row that has just been put in comes from this side: 1 is the right.
    pub fn slide_in(&self, side: i32) {
        self.sheet.slide_back(Some(f64::from(side * self.width.get()) * SLIDE));
    }

    /// A gesture that sets off up or down is the list's own; one that has brought a
    /// space brings no other. Whether it was taken.
    pub fn swipe(&self, dx: f64, dy: f64) -> bool {
        let spaces = self.spaces.get();
        let Some((mut x, mut y, mut how)) = self.swiped.get().filter(|_| !self.across.get() && spaces.len() > 1) else { return false };
        match how {
            Swipe::Unknown => {
                (x, y) = (x + dx, y + dy);
                if x.abs().max(y.abs()) >= SWIPE_SLACK {
                    how = if x.abs() > 1.5 * y.abs() { Swipe::Sideways } else { Swipe::Not };
                }
            }
            Swipe::Sideways => x += dx,
            _ => return how == Swipe::Done,
        }
        self.swiped.set(Some((x, y, how)));
        if how != Swipe::Sideways {
            return false;
        }
        if x.abs() >= SWIPE {
            let on = x > 0.0;
            let at = spaces.iter().position(|s| s.id == self.space.get()).unwrap_or(0);
            if if on { at + 1 < spaces.len() } else { at > 0 } {
                self.swiped.set(Some((x, y, Swipe::Done)));
                self.with(|w| {
                    let w = w.clone();
                    later(move || { w.step_space(if on { 1 } else { -1 }); });
                });
                return true;
            }
            x = SWIPE.copysign(x); // past the last: the row gives a little, and goes back
            self.swiped.set(Some((x, y, how)));
        }
        if !motion::reduced() {
            self.sheet.shift(-x * 0.6);
        }
        true
    }

    // -- the context menus ---------------------------------------------------------------------------------

    /// The right-click menu for `tab`.
    pub fn tab_menu(&self, tab: &Rc<Tab>) -> gio::Menu {
        let act = |menu: &gio::Menu, label: &str, action: &str| menu.append(Some(label), Some(&format!("column.act::{action}")));
        let (menu, first, last) = (gio::Menu::new(), gio::Menu::new(), gio::Menu::new());
        let pinned = tab.pinned.get();
        if !tab.url.get().is_empty() {
            let info = gio::Menu::new();
            act(&info, "Site Information…", "site-info");
            menu.append_section(None, &info);
        }
        act(&first, if pinned { "Unpin" } else { "Pin" }, "pin");
        let front = self.active.get().and_then(|id| self.tab(id));
        if tab.pair.get().is_some() {
            act(&first, "Separate", "separate");
        } else if front.is_some_and(|f| f.id != tab.id && !pinned && !f.pinned.get()) {
            act(&first, "Show Beside This Page", "beside");
        }
        let tabs = self.tabs.get();
        if !pinned && tabs.len() > 1 {
            act(&first, "Move to a New Window", "window");
        }
        act(&first, "Duplicate", "duplicate");
        act(&first, if tab.muted() { "Unmute" } else { "Mute" }, "mute");
        if !tab.asleep() {
            act(&first, "Put to Sleep", "sleep");
        }
        menu.append_section(None, &first);
        let (into, word, own) = (gio::Menu::new(), if pinned { "Folder" } else { "Group" }, tab.group.get());
        for g in crate::rows::groups_of(&tabs).iter().filter(|g| g.pinned == pinned && own.as_ref().is_none_or(|o| !Rc::ptr_eq(o, g))) {
            act(&into, &g.name.get(), &format!("group:{}", g.id));
        }
        act(&into, &format!("New {word}…"), "group-new");
        first.append_submenu(Some(&format!("Move to {word}")), &into);
        if own.is_some() {
            act(&first, &format!("Take Out of {word}"), "group-out");
        }
        let (to, here) = (gio::Menu::new(), self.space.get());
        self.spaces.get().iter().filter(|s| s.id != here).for_each(|s| act(&to, &s.name, &format!("space:{}", s.id)));
        if to.n_items() > 0 {
            first.append_submenu(Some("Move to Space"), &to);
        }
        if !pinned {
            act(&last, if self.across.get() { "Close Tabs After" } else { "Close Tabs Below" }, "close-below");
        }
        act(&last, "Close", "close");
        menu.append_section(None, &last);
        menu
    }
}

fn group_menu(group: &Group) -> gio::Menu {
    let (menu, first, last) = (gio::Menu::new(), gio::Menu::new(), gio::Menu::new());
    first.append(Some(if group.collapsed.get() { "Unfold" } else { "Fold" }), Some("column.act::fold"));
    first.append(Some("Edit…"), Some("column.act::edit"));
    last.append(Some(if group.pinned { "Delete Folder, Keep Its Pins" } else { "Ungroup" }), Some("column.act::ungroup"));
    last.append(Some(if group.pinned { "Delete Folder and Its Pins" } else { "Close Group" }), Some("column.act::close"));
    menu.append_section(None, &first);
    menu.append_section(None, &last);
    menu
}

fn show_menu(widget: &gtk::Widget, menu: &gio::Menu, x: f64, y: f64) {
    let pop = gtk::PopoverMenu::from_model(Some(menu));
    pop.set_has_arrow(false);
    pop.set_parent(widget);
    pop.set_pointing_to(Some(&gdk::Rectangle::new(x as i32, y as i32, 1, 1)));
    pop.connect_closed(|p| later(clone!(#[weak] p, move || p.unparent())));
    // GTK puts the lines between its parts in when idle: opened before that, the
    // menu is too short by them and hides its last item.
    later(clone!(#[weak] pop, move || if pop.parent().is_some() { pop.popup() }));
}

pub fn show_lock(lock: &gtk::Image, safe: bool) {
    lock.set_icon_name(Some(if safe { "channel-secure-symbolic" } else { "channel-insecure-symbolic" }));
    dress(lock, "safe", safe);
    dress(lock, "unsafe", !safe);
}
