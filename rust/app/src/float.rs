//! The floating video. GTK 4 has no keep-above: the page gets a small plain window
//! of its own (GNOME's Always on Top keeps it over everything else). No title bar:
//! the video is the window, dragged by any part of it, and its buttons come with the
//! pointer. Laid out after 21st.dev's Video Player (mohammadshehadeh).

use adw::prelude::*;
use webkit::prelude::WebViewExt;
use gtk::{gdk, glib, glib::clone};
use std::rc::{Rc, Weak};
use std::time::Duration;

use crate::actions::later;
use crate::app::App;
use crate::engine::WORLD;
use crate::page::{ask_page, run};
use crate::tab::Tab;

const SIZE: (i32, i32) = (480, 270);
const NOTE: &str = "Playing in a floating window · <a href=\"back\">Bring It Back</a>";
const KEEP: Duration = Duration::from_secs(4); // the buttons stay this long by themselves
const TICK: Duration = Duration::from_millis(500);
const STEP: f64 = 10.0;
const DRAG: f64 = 6.0; // pixels; less is a click
const FIT: Duration = Duration::from_millis(300);

#[derive(Clone)]
pub struct Floating {
    pub tab: Rc<Tab>,
    pub win: gtk::Window,
    over: gtk::Overlay,
}

impl App {
    /// The video of this tab, or of the one in front, in a window of its own; back
    /// when one is.
    pub fn toggle_float(self: &Rc<Self>, tab: Option<&Rc<Tab>>) {
        if self.floating.get().is_some() {
            return self.unfloat(true);
        }
        let Some(tab) = tab.cloned().or_else(|| self.front()?.active()) else { return };
        let Some(view) = tab.view() else { return };
        ask_page(&view, "__seek.float(true)", clone!(#[weak(rename_to = app)] self, #[weak] tab, move |found| {
            let Some(w) = tab.window() else { return };
            if !found {
                return w.toast("No video on this page");
            }
            if tab.view().is_some() && app.floating.get().is_none() && app.find(tab.id).is_some() {
                app.float(&tab);
            }
        }));
    }

    fn float(self: &Rc<Self>, tab: &Rc<Tab>) {
        let Some(view) = tab.view() else { return };
        tab.floating.set(true);
        tab.page.remove(&view);
        tab.say(Some(NOTE));
        let (over, app) = (gtk::Overlay::builder().child(&view).build(), self);
        let win = gtk::Window::builder().title(tab.shown_title()).default_width(SIZE.0).default_height(SIZE.1);
        let win = win.css_classes(["float"]).child(&over).build();
        // An empty bar of its own: no title bar, but the edges still resize it.
        win.set_titlebar(Some(&gtk::Box::builder().visible(false).build()));
        win.set_size_request(240, 135);
        self.floating.set(Some(Floating { tab: tab.clone(), win: win.clone(), over: over.clone() }));
        let board = Board::new(self, &win, &over, tab);
        win.connect_close_request(clone!(#[weak] app, #[upgrade_or] glib::Propagation::Proceed, move |_| {
            app.unfloat(true);
            glib::Propagation::Stop
        }));
        let keys = gtk::EventControllerKey::builder().propagation_phase(gtk::PropagationPhase::Capture).build();
        keys.connect_key_pressed(clone!(#[weak] app, #[upgrade_or] glib::Propagation::Proceed, move |_, key, _, state| {
            let held = state & gtk::accelerator_get_default_mod_mask();
            let shift = gdk::ModifierType::CONTROL_MASK | gdk::ModifierType::SHIFT_MASK;
            if key == gdk::Key::Escape && held.is_empty() || key.to_lower() == gdk::Key::p && held == shift {
                app.unfloat(true);
                return glib::Propagation::Stop;
            }
            if held.is_empty() {
                match key {
                    gdk::Key::space | gdk::Key::k => board.tell("{toggle: 1}"),
                    gdk::Key::Left => board.tell(&format!("{{by: -{STEP}}}")),
                    gdk::Key::Right => board.tell(&format!("{{by: {STEP}}}")),
                    gdk::Key::m => board.mute(),
                    _ => return glib::Propagation::Proceed,
                }
                return glib::Propagation::Stop;
            }
            glib::Propagation::Proceed
        }));
        win.add_controller(keys);
        win.present();
        if let Some(w) = tab.window() {
            w.changed(tab);
        }
        // The window in the video's own shape.
        glib::timeout_add_local_once(FIT, clone!(#[weak] win, #[weak] view, move || {
            let none = None::<&gtk::gio::Cancellable>;
            view.clone().evaluate_javascript("__seek.shape()", Some(WORLD), None, none, clone!(#[weak] view, move |said| {
                let ratio = said.map_or(0.0, |s| s.to_double());
                if ratio > 0.0 && view.height() > 0 {
                    // A tall one no taller than a square one.
                    let wide = SIZE.0.min((f64::from(SIZE.0) * 0.75 / ratio) as i32);
                    win.set_default_size(wide, (f64::from(wide) * ratio) as i32);
                }
            }));
        }));
    }

    /// Back into its tab; `show`: with that tab in front.
    pub fn unfloat(self: &Rc<Self>, show: bool) {
        let Some(Floating { tab, win, over }) = self.floating.take() else { return };
        over.set_child(None::<&gtk::Widget>);
        win.set_child(None::<&gtk::Widget>);
        win.destroy();
        tab.floating.set(false);
        if let Some(view) = tab.view() {
            tab.say(None);
            tab.page.append(&view);
            run(&view, "__seek.float(false)");
        }
        let Some(w) = tab.window().filter(|w| !w.closing.get()) else { return };
        w.changed(&tab);
        if show && self.find(tab.id).is_some() {
            w.show_tab(&tab);
            w.win.present();
        }
    }

    /// Its video goes back into it first, without bringing it to the front.
    pub fn unfloat_if(self: &Rc<Self>, tab: &Rc<Tab>) {
        if self.floating.get().is_some_and(|f| Rc::ptr_eq(&f.tab, tab)) {
            self.unfloat(false);
        }
    }
}

/// What lies over the video: it takes the clicks, and holds the buttons.
struct Board {
    tab: Weak<Tab>,
    all: gtk::Box,
    play: gtk::Button,
    sound: gtk::Button,
    line: gtk::Scale,
    time: gtk::Label,
}

fn clock(s: f64) -> String {
    let s = s.max(0.0) as i64;
    if s >= 3600 { format!("{}:{:02}:{:02}", s / 3600, s / 60 % 60, s % 60) } else { format!("{}:{:02}", s / 60, s % 60) }
}

impl Board {
    fn new(app: &Rc<App>, win: &gtk::Window, over: &gtk::Overlay, tab: &Rc<Tab>) -> Rc<Self> {
        let button = |icon: &str, tip: &str| gtk::Button::builder().icon_name(icon).tooltip_text(tip).build();
        let back = button("go-previous-symbolic", "Bring It Back to Its Tab (Esc)");
        let close = button("window-close-symbolic", "Pause and Close");
        let (less, more) = (button("media-seek-backward-symbolic", "Back 10 Seconds (←)"), button("media-seek-forward-symbolic", "On 10 Seconds (→)"));
        let space = || gtk::Box::builder().hexpand(true).build();
        let top = gtk::Box::builder().spacing(4).css_classes(["float-top"]).build();
        top.append(&back);
        top.append(&space());
        top.append(&keep_on_top(win));
        top.append(&close);
        let line = gtk::Scale::with_range(gtk::Orientation::Horizontal, 0.0, 1.0, 1.0);
        line.set_hexpand(true);
        let time = gtk::Label::builder().css_classes(["float-time"]).build();
        let low = gtk::Box::builder().spacing(4).css_classes(["float-low"]).build();
        let (play, sound) = (button("media-playback-pause-symbolic", "Pause (Space)"), button("audio-volume-high-symbolic", "Mute (M)"));
        for w in [play.upcast_ref::<gtk::Widget>(), less.upcast_ref(), more.upcast_ref(), line.upcast_ref(), time.upcast_ref(), sound.upcast_ref()] {
            low.append(w);
        }
        let middle = gtk::Box::builder().vexpand(true).build();
        let all = gtk::Box::builder().orientation(gtk::Orientation::Vertical).css_classes(["float-board"]).build();
        all.append(&top);
        all.append(&middle);
        all.append(&low);
        over.add_overlay(&all);
        let board = Rc::new(Board { tab: Rc::downgrade(tab), all, play, sound, line, time });

        back.connect_clicked(clone!(#[weak] app, move |_| later(move || app.unfloat(true))));
        close.connect_clicked(clone!(#[weak] app, #[weak] board, move |_| {
            board.tell("{pause: 1}");
            later(move || app.unfloat(false));
        }));
        less.connect_clicked(clone!(#[weak] board, move |_| board.tell(&format!("{{by: -{STEP}}}"))));
        more.connect_clicked(clone!(#[weak] board, move |_| board.tell(&format!("{{by: {STEP}}}"))));
        board.play.connect_clicked(clone!(#[weak] board, move |_| board.tell("{toggle: 1}")));
        board.sound.connect_clicked(clone!(#[weak] board, move |_| board.mute()));
        board.line.connect_change_value(clone!(#[weak] board, #[upgrade_or] glib::Propagation::Proceed, move |_, _, to| {
            board.tell(&format!("{{to: {}}}", to.max(0.0)));
            glib::Propagation::Proceed
        }));

        // Dragged, the window moves; clicked, the video stops or goes on.
        let drag = gtk::GestureDrag::new();
        drag.connect_drag_update(clone!(#[weak] win, move |g, x, y| {
            let (Some((sx, sy)), Some(device)) = (g.start_point(), g.device()) else { return };
            if x.hypot(y) < DRAG {
                return;
            }
            let at = g.widget().and_then(|w| w.compute_point(&win, &gtk::graphene::Point::new(sx as f32, sy as f32)));
            if let (Some(at), Some(top)) = (at, win.surface().and_downcast::<gdk::Toplevel>()) {
                let (dx, dy) = win.surface_transform();
                g.set_state(gtk::EventSequenceState::Claimed);
                top.begin_move(&device, 1, f64::from(at.x()) + dx, f64::from(at.y()) + dy, g.current_event_time());
                g.reset();
            }
        }));
        let click = gtk::GestureClick::new();
        click.connect_released(clone!(#[weak] board, move |_, _, _, _| board.tell("{toggle: 1}")));
        middle.add_controller(click.clone());
        middle.add_controller(drag.clone());
        click.group_with(&drag);

        let near = gtk::EventControllerMotion::new();
        near.connect_enter(clone!(#[weak] board, move |_, _, _| board.show(true)));
        near.connect_leave(clone!(#[weak] board, move |_| board.show(false)));
        over.add_controller(near.clone());
        glib::timeout_add_local_once(KEEP, clone!(#[weak] board, #[weak] near, move || if !near.contains_pointer() { board.show(false) }));
        board.show(true);
        // It goes with the window: the timer is what holds it.
        glib::timeout_add_local(TICK, clone!(#[strong] board, #[weak] win, #[upgrade_or] glib::ControlFlow::Break, move || {
            if board.all.root().is_none() || !win.is_visible() {
                return glib::ControlFlow::Break;
            }
            if board.all.has_css_class("on") {
                board.tell("{}");
            }
            glib::ControlFlow::Continue
        }));
        board
    }

    fn show(self: &Rc<Self>, on: bool) {
        if on {
            self.all.add_css_class("on");
            self.tell("{}");
        } else {
            self.all.remove_css_class("on");
        }
    }

    fn mute(self: &Rc<Self>) {
        if let Some((w, tab)) = self.tab.upgrade().and_then(|t| Some((t.window()?, t))) {
            w.mute(&tab);
            self.tell("{}");
        }
    }

    /// Tells the video what to do, and shows how it then stands.
    fn tell(self: &Rc<Self>, does: &str) {
        let Some(view) = self.tab.upgrade().and_then(|t| t.view()) else { return };
        let (board, none) = (self, None::<&gtk::gio::Cancellable>);
        view.evaluate_javascript(&format!("__seek.floated({does})"), Some(WORLD), None, none, clone!(#[weak] board, move |said| {
            let now: serde_json::Value = said.ok().and_then(|s| serde_json::from_str(&s.to_str()).ok()).unwrap_or_default();
            let (Some(at), Some(long), Some(paused)) = (now["at"].as_f64(), now["long"].as_f64(), now["paused"].as_bool()) else { return };
            board.play.set_icon_name(if paused { "media-playback-start-symbolic" } else { "media-playback-pause-symbolic" });
            board.play.set_tooltip_text(Some(if paused { "Play (Space)" } else { "Pause (Space)" }));
            let muted = board.tab.upgrade().is_some_and(|t| t.muted());
            board.sound.set_icon_name(if muted { "audio-volume-muted-symbolic" } else { "audio-volume-high-symbolic" });
            board.sound.set_tooltip_text(Some(if muted { "Unmute (M)" } else { "Mute (M)" }));
            board.line.set_opacity(if long > 0.0 { 1.0 } else { 0.0 });
            board.line.set_sensitive(long > 0.0);
            board.line.set_range(0.0, long.max(1.0));
            board.line.set_value(at);
            board.time.set_label(&if long > 0.0 { format!("{} / {}", clock(at), clock(long)) } else { "Live".into() });
        }));
    }
}

/// Opens the desktop's own menu for the window, where Always on Top is: no app may
/// choose that for itself.
fn keep_on_top(win: &gtk::Window) -> gtk::Label {
    let b = gtk::Label::builder().label("Keep on Top…").tooltip_text("Choose Always on Top in the menu that opens").css_classes(["float-keep"]).build();
    let press = gtk::GestureClick::new();
    press.connect_pressed(clone!(#[weak] win, move |g, _, _, _| {
        g.set_state(gtk::EventSequenceState::Claimed);
        if let (Some(event), Some(top)) = (g.current_event(), win.surface().and_downcast::<gdk::Toplevel>()) {
            top.show_window_menu(event);
        }
    }));
    b.add_controller(press);
    b
}
