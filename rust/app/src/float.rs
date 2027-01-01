//! What plays, in a small window of its own: a video to watch, or a player for what is
//! only listened to (a song, a podcast), whose page stays in its tab. GTK 4 has no
//! keep-above (GNOME's Always on Top keeps it over everything else). No title bar: it
//! is dragged by any part of it. Laid out after 21st.dev's Video Player
//! (mohammadshehadeh) and Music Player Card (emiralbayrak038).

use adw::prelude::*;
use gtk::{gdk, glib, glib::clone, pango, Align};
use std::cell::{Cell, RefCell};
use std::rc::{Rc, Weak};
use std::time::Duration;
use webkit::prelude::WebViewExt;

use crate::actions::later;
use crate::app::App;
use crate::engine::WORLD;
use crate::grab;
use crate::page::{ask_page, run};
use crate::tab::Tab;

const SIZE: (i32, i32) = (480, 270);
const SONG: i32 = 340;
const ART: i32 = 64;
const ART_MOST: usize = 4 << 20;
const NOTE: &str = "Playing in a floating window · <a href=\"back\">Bring It Back</a>";
const KEEP: Duration = Duration::from_secs(4); // the buttons stay this long by themselves
const TICK: Duration = Duration::from_millis(500);
const ASK_SONG: u32 = 4; // ticks between two looks at which song it is
const SETTLE_MS: u64 = 450; // for a page back in its tab to lie as it did
const STEP: f64 = 15.0;
const FIT: Duration = Duration::from_millis(300);
const WHAT: &str = include_str!("../../../seek/song.js");

#[derive(Clone)]
pub struct Floating {
    pub tab: Rc<Tab>,
    pub win: gtk::Window,
    /// A player: the page is still in its tab.
    pub song: bool,
    /// It came by itself, as its tab was left.
    pub follows: bool,
    over: gtk::Overlay,
    /// The tab as it was, to show while its page settles again.
    was: Option<gdk::Texture>,
}

/// What plays, as the page tells it.
#[derive(Clone, Default, PartialEq)]
struct Song {
    title: String,
    by: String,
    art: String,
    listen: bool,
}

async fn which(view: &webkit::WebView) -> Song {
    let said = view.evaluate_javascript_future(WHAT, None, None).await.ok().map(|s| s.to_str().to_string());
    let now: serde_json::Value = said.and_then(|s| serde_json::from_str(&s).ok()).unwrap_or_default();
    let text = |k: &str| now[k].as_str().unwrap_or("").to_string();
    Song { title: text("title"), by: text("by"), art: text("art"), listen: now["listen"] == true }
}

impl App {
    /// What plays in this tab, or in the one in front, in a small window; back when it is
    /// in one.
    pub fn toggle_float(self: &Rc<Self>, tab: Option<&Rc<Tab>>) {
        if let Some(f) = self.floating.get() {
            return self.unfloat(!f.song);
        }
        let Some(tab) = tab.cloned().or_else(|| self.front()?.active()) else { return };
        let app = self.clone();
        glib::spawn_future_local(async move {
            let Some(view) = tab.view() else { return };
            let song = which(&view).await;
            if song.listen { app.play_song(&tab, song) } else { app.float_video(&tab, false).await }
        });
    }

    /// Another tab is in front now. What plays goes on in its tab, and the column says so. Only
    /// if asked for in Settings does a video come along in its small window, and go home as
    /// its tab is back.
    pub fn went(self: &Rc<Self>, from: Option<Rc<Tab>>, to: &Rc<Tab>) {
        if self.floating.get().is_some_and(|f| f.follows && Rc::ptr_eq(&f.tab, to)) {
            return self.unfloat(false);
        }
        let Some(tab) = from.filter(|t| !Rc::ptr_eq(t, to) && !t.muted() && self.is_on("float_by_itself") && self.may_float(t)) else { return };
        let Some(view) = tab.view().filter(|v| v.is_playing_audio()) else { return };
        let app = self.clone();
        ask_page(&view.clone(), "__seek.watching()", move |watched| if watched {
            glib::spawn_future_local(async move {
                if !which(&view).await.listen && app.may_float(&tab) {
                    app.float_video(&tab, true).await;
                }
            });
        });
    }

    fn may_float(&self, tab: &Rc<Tab>) -> bool {
        tab.view().is_some() && self.floating.get().is_none() && self.find(tab.id).is_some()
    }

    /// The video, listened to or not.
    async fn float_video(self: &Rc<Self>, tab: &Rc<Tab>, follows: bool) {
        let Some(view) = tab.view() else { return };
        let was = match tab.window().is_some_and(|w| w.on_screen(tab)) {
            true => view.snapshot_future(webkit::SnapshotRegion::Visible, webkit::SnapshotOptions::NONE).await.ok(),
            false => None,
        };
        let (app, tab) = (self, tab.clone());
        ask_page(&view, "__seek.float(true)", clone!(#[weak] app, move |found| {
            let Some(w) = tab.window() else { return };
            if !found {
                return w.toast("Nothing plays on this page");
            }
            if app.may_float(&tab) && !(follows && w.on_screen(&tab)) {
                app.float(&tab, was);
                app.floating.update(|f| if let Some(f) = f { f.follows = follows });
            }
        }));
    }

    fn float(self: &Rc<Self>, tab: &Rc<Tab>, was: Option<gdk::Texture>) {
        let Some(view) = tab.view() else { return };
        tab.page.remove(&view);
        tab.say(Some(NOTE));
        let over = gtk::Overlay::builder().child(&view).build();
        let win = self.small_window(tab, &over, "float", false, was);
        win.set_default_size(SIZE.0, SIZE.1);
        win.set_size_request(240, 135);
        let board = Board::new(self, tab, &win);
        board.over_video(self, &over);
        self.keys(&win, &board);
        win.present();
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

    fn play_song(self: &Rc<Self>, tab: &Rc<Tab>, song: Song) {
        if !self.may_float(tab) {
            return;
        }
        let over = gtk::Overlay::new();
        let win = self.small_window(tab, &over, "song", true, None);
        win.set_default_size(SONG, -1);
        win.set_resizable(false);
        let board = Board::new(self, tab, &win);
        over.set_child(Some(&board.as_player(self)));
        board.name(song);
        self.keys(&win, &board);
        win.present();
    }

    fn small_window(self: &Rc<Self>, tab: &Rc<Tab>, over: &gtk::Overlay, css: &str, song: bool, was: Option<gdk::Texture>) -> gtk::Window {
        let win = gtk::Window::builder().title(tab.shown_title()).css_classes([css]).child(over).build();
        // An empty bar of its own: no title bar, but the edges still resize it.
        win.set_titlebar(Some(&gtk::Box::builder().visible(false).build()));
        tab.floating.set(true);
        self.floating.set(Some(Floating { tab: tab.clone(), win: win.clone(), song, follows: false, over: over.clone(), was }));
        let app = self;
        win.connect_close_request(clone!(#[weak] app, #[upgrade_or] glib::Propagation::Proceed, move |_| {
            app.unfloat(!song);
            glib::Propagation::Stop
        }));
        if let Some(w) = tab.window() {
            w.changed(tab);
        }
        win
    }

    fn keys(self: &Rc<Self>, win: &gtk::Window, board: &Rc<Board>) {
        let app = self;
        let keys = gtk::EventControllerKey::builder().propagation_phase(gtk::PropagationPhase::Capture).build();
        keys.connect_key_pressed(clone!(#[weak] app, #[weak] board, #[upgrade_or] glib::Propagation::Proceed, move |_, key, _, state| {
            let held = state & gtk::accelerator_get_default_mod_mask();
            let shift = gdk::ModifierType::CONTROL_MASK | gdk::ModifierType::SHIFT_MASK;
            if key == gdk::Key::Escape && held.is_empty() || key.to_lower() == gdk::Key::p && held == shift {
                app.toggle_float(None);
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
    }

    /// Back into its tab; `show`: with that tab in front.
    pub fn unfloat(self: &Rc<Self>, show: bool) {
        let Some(Floating { tab, win, over, song, was, .. }) = self.floating.take() else { return };
        tab.floating.set(false);
        if !song {
            // First in the page, so that it lies as it did by the time it is large again.
            if let Some(view) = tab.view() {
                run(&view, "__seek.float(false)");
            }
            over.set_child(None::<&gtk::Widget>);
            if let Some(view) = tab.view() {
                tab.say(None);
                tab.page.append(&view);
            }
        }
        win.set_child(None::<&gtk::Widget>);
        win.destroy();
        let Some(w) = tab.window().filter(|w| !w.closing.get()) else { return };
        w.changed(&tab);
        if show && self.find(tab.id).is_some() {
            w.show_tab(&tab);
            w.win.present();
        }
        if let Some(was) = was.filter(|_| w.is_front(&tab)) {
            w.cover.show(&tab, &was, SETTLE_MS);
        }
    }

    /// Its video goes back into it first, without bringing it to the front.
    pub fn unfloat_if(self: &Rc<Self>, tab: &Rc<Tab>) {
        if self.floating.get().is_some_and(|f| Rc::ptr_eq(&f.tab, tab)) {
            self.unfloat(false);
        }
    }
}

fn button(icon: &str, tip: &str) -> gtk::Button {
    gtk::Button::builder().icon_name(icon).tooltip_text(tip).valign(Align::Center).build()
}

fn row(css: &str, all: &[&gtk::Widget]) -> gtk::Box {
    let out = gtk::Box::builder().spacing(4).css_classes([css]).build();
    all.iter().for_each(|w| out.append(*w));
    out
}

fn space() -> gtk::Box {
    gtk::Box::builder().hexpand(true).build()
}

fn label(css: &str) -> gtk::Label {
    gtk::Label::builder().xalign(0.0).ellipsize(pango::EllipsizeMode::End).max_width_chars(1).hexpand(true).css_classes([css]).build()
}

/// The small window's buttons.
struct Board {
    tab: Weak<Tab>,
    win: gtk::Window,
    all: gtk::Box,
    play: gtk::Button,
    sound: gtk::Button,
    back: gtk::Button,
    on: gtk::Button,
    line: gtk::Scale,
    time: gtk::Label,
    left: gtk::Label,
    title: gtk::Label,
    by: gtk::Label,
    art: gtk::Picture,
    /// Whether the page has a next and a previous of its own.
    steps: Cell<bool>,
    song: RefCell<Song>,
    /// The three in the middle of a video, which come and go with the rest.
    steps_box: RefCell<Option<gtk::Box>>,
    ticks: Cell<u32>,
}

fn clock(s: f64) -> String {
    let s = s.max(0.0) as i64;
    if s >= 3600 { format!("{}:{:02}:{:02}", s / 3600, s / 60 % 60, s % 60) } else { format!("{}:{:02}", s / 60, s % 60) }
}

impl Board {
    fn new(app: &Rc<App>, tab: &Rc<Tab>, win: &gtk::Window) -> Rc<Self> {
        let line = gtk::Scale::with_range(gtk::Orientation::Horizontal, 0.0, 1.0, 1.0);
        line.set_hexpand(true);
        let small = || gtk::Label::builder().css_classes(["float-time"]).build();
        let board = Rc::new(Board {
            tab: Rc::downgrade(tab),
            win: win.clone(),
            all: gtk::Box::builder().orientation(gtk::Orientation::Vertical).build(),
            play: button("media-playback-pause-symbolic", "Pause (Space)"),
            sound: button("audio-volume-high-symbolic", "Mute (M)"),
            back: button("media-seek-backward-symbolic", "Back 15 Seconds (←)"),
            on: button("media-seek-forward-symbolic", "On 15 Seconds (→)"),
            line,
            time: small(),
            left: small(),
            title: label("song-title"),
            by: label("song-by"),
            art: gtk::Picture::builder().content_fit(gtk::ContentFit::Cover).build(),
            steps: Cell::new(false),
            song: RefCell::default(),
            steps_box: RefCell::default(),
            ticks: Cell::new(0),
        });
        board.play.connect_clicked(clone!(#[weak] board, move |_| board.tell("{toggle: 1}")));
        board.sound.connect_clicked(clone!(#[weak] board, move |_| board.mute()));
        for (b, way) in [(&board.back, -1.0), (&board.on, 1.0)] {
            b.connect_clicked(clone!(#[weak] board, move |_| {
                let stepping = board.steps.get();
                board.tell(&if stepping { format!("{{step: {way}}}") } else { format!("{{by: {}}}", way * STEP) });
            }));
        }
        board.line.connect_change_value(clone!(#[weak] board, #[upgrade_or] glib::Propagation::Proceed, move |_, _, to| {
            board.tell(&format!("{{to: {}}}", to.max(0.0)));
            glib::Propagation::Proceed
        }));
        // It goes with the window: the timer is what holds it.
        let app = Rc::downgrade(app);
        glib::timeout_add_local(TICK, clone!(#[strong] board, move || {
            let here = app.upgrade().and_then(|a| a.floating.get()).is_some_and(|f| f.win == board.win);
            if here { board.tick() }
            if here { glib::ControlFlow::Continue } else { glib::ControlFlow::Break }
        }));
        board
    }

    fn tick(self: &Rc<Self>) {
        let song = self.win.has_css_class("song");
        if song || self.all.has_css_class("on") {
            self.tell("{}");
        }
        self.ticks.set(self.ticks.get() + 1);
        if song && self.ticks.get() % ASK_SONG == 0 {
            let board = self.clone();
            glib::spawn_future_local(async move {
                let Some(view) = board.tab.upgrade().and_then(|t| t.view()) else { return };
                let now = which(&view).await;
                if !now.title.is_empty() {
                    board.name(now);
                }
            });
        }
    }

    /// Over the picture, with the pointer.
    fn over_video(self: &Rc<Self>, app: &Rc<App>, over: &gtk::Overlay) {
        let board = self;
        let back = button("send-to-symbolic", "Bring It Back to Its Tab (Esc)");
        back.connect_clicked(clone!(#[weak] app, move |_| later(move || app.unfloat(true))));
        let listen = button("audio-x-generic-symbolic", "Only the Sound, in a Small Player");
        listen.connect_clicked(clone!(#[weak] app, #[weak] board, move |_| board.instead(&app, true)));
        let close = button("window-close-symbolic", "Pause and Close");
        close.connect_clicked(clone!(#[weak] app, #[weak] board, move |_| {
            board.tell("{pause: 1}");
            later(move || app.unfloat(false));
        }));
        let top = row("float-top", &[close.upcast_ref(), space().upcast_ref(), listen.upcast_ref(), back.upcast_ref()]);
        let fifteen = |b: &gtk::Button, icon: &str| {
            let face = gtk::Overlay::builder().child(&gtk::Image::builder().icon_name(icon).pixel_size(24).build()).build();
            face.add_overlay(&gtk::Label::builder().label("15").css_classes(["float-15"]).build());
            b.set_child(Some(&face));
        };
        fifteen(&self.back, "object-rotate-left-symbolic");
        fifteen(&self.on, "object-rotate-right-symbolic");
        self.play.add_css_class("float-play");
        let steps = row("float-steps", &[self.back.upcast_ref(), self.play.upcast_ref(), self.on.upcast_ref()]);
        steps.set_halign(Align::Center);
        steps.set_valign(Align::Center);
        let low = row("float-low", &[self.time.upcast_ref(), space().upcast_ref(), keep_on_top(&self.win).upcast_ref(), self.sound.upcast_ref()]);
        let middle = gtk::Box::builder().vexpand(true).build();
        let click = gtk::GestureClick::new();
        click.connect_released(clone!(#[weak] board, move |_, _, _, _| board.tell("{toggle: 1}")));
        middle.add_controller(click);
        self.all.add_css_class("float-board");
        self.all.append(&top);
        self.all.append(&middle);
        self.all.append(&low);
        self.all.append(&self.line);
        let board_over = gtk::Overlay::builder().child(&self.all).build();
        board_over.add_overlay(&steps);
        self.steps_box.replace(Some(steps));
        over.add_overlay(&gtk::WindowHandle::builder().child(&board_over).build());

        let near = gtk::EventControllerMotion::new();
        near.connect_enter(clone!(#[weak] board, move |_, _, _| board.show(true)));
        near.connect_leave(clone!(#[weak] board, move |_| board.show(false)));
        over.add_controller(near.clone());
        glib::timeout_add_local_once(KEEP, clone!(#[weak] board, #[weak] near, move || if !near.contains_pointer() { board.show(false) }));
        self.show(true);
    }

    /// As a player: the cover, the name, the line and the buttons.
    fn as_player(self: &Rc<Self>, app: &Rc<App>) -> gtk::WindowHandle {
        let board = self;
        let tab = button("go-previous-symbolic", "Show Its Tab");
        tab.connect_clicked(clone!(#[weak] board, move |_| if let Some((w, tab)) = board.tab.upgrade().and_then(|t| Some((t.window()?, t))) {
            w.show_tab(&tab);
            w.win.present();
        }));
        let watch = button("video-x-generic-symbolic", "Watch the Video in a Small Window");
        watch.connect_clicked(clone!(#[weak] app, #[weak] board, move |_| board.instead(&app, false)));
        let close = button("window-close-symbolic", "Close the Player; the Sound Goes On (Esc)");
        close.connect_clicked(clone!(#[weak] app, move |_| later(move || app.unfloat(false))));
        let names = gtk::Box::builder().orientation(gtk::Orientation::Vertical).spacing(2).valign(Align::Center).hexpand(true).build();
        names.append(&self.title);
        names.append(&self.by);
        let head = gtk::Box::builder().spacing(12).build();
        // A square of its own: the picture's size counts for nothing.
        let square = gtk::Box::builder().width_request(ART).height_request(ART).build();
        let art = gtk::Overlay::builder().child(&square).valign(Align::Center).overflow(gtk::Overflow::Hidden).css_classes(["song-art"]).build();
        art.add_overlay(&self.art);
        head.append(&art);
        head.append(&names);
        close.set_valign(Align::Start);
        head.append(&close);
        let times = row("song-times", &[self.time.upcast_ref(), space().upcast_ref(), self.left.upcast_ref()]);
        self.play.add_css_class("song-play");
        let top = button("view-pin-symbolic", "Keep on Top: Choose Always on Top in the Menu");
        let low = gtk::CenterBox::new();
        low.set_start_widget(Some(&row("song-side", &[tab.upcast_ref(), watch.upcast_ref()])));
        low.set_center_widget(Some(&row("song-middle", &[self.back.upcast_ref(), self.play.upcast_ref(), self.on.upcast_ref()])));
        low.set_end_widget(Some(&row("song-side", &[window_menu(top.upcast(), &self.win).upcast_ref(), self.sound.upcast_ref()])));
        self.all.add_css_class("song-in");
        self.all.set_spacing(4);
        for w in [head.upcast_ref::<gtk::Widget>(), self.line.upcast_ref(), times.upcast_ref(), low.upcast_ref()] {
            self.all.append(w);
        }
        self.line.set_margin_top(6);
        gtk::WindowHandle::builder().child(&self.all).build()
    }

    /// The other of the two windows, whatever the page says it is.
    fn instead(self: &Rc<Self>, app: &Rc<App>, listen: bool) {
        let (app, tab) = (app.clone(), self.tab.clone());
        glib::spawn_future_local(async move {
            let Some(tab) = tab.upgrade() else { return };
            app.unfloat(false);
            let Some(view) = tab.view() else { return };
            if listen {
                let song = which(&view).await;
                app.play_song(&tab, song);
            } else {
                app.float_video(&tab, false).await;
            }
        });
    }

    /// The name and the cover of what plays now.
    fn name(self: &Rc<Self>, song: Song) {
        let was = self.song.replace(song.clone());
        if was == song {
            return;
        }
        self.title.set_label(&song.title);
        self.title.set_tooltip_text(Some(&song.title));
        self.by.set_label(&song.by);
        self.win.set_title(Some(&song.title));
        if was.art == song.art {
            return;
        }
        self.art.set_paintable(self.tab.upgrade().and_then(|t| t.favicon.get()).as_ref());
        let (board, Some(tab)) = (self.clone(), self.tab.upgrade()) else { return };
        let (page, private) = (tab.url.get(), tab.profile.private);
        let art = grab::picture_at(&song.art, &page);
        if art.is_empty() || private {
            return;
        }
        glib::spawn_future_local(async move {
            let Some((data, _)) = grab::get(&art, ART_MOST, Some(&page)).await else { return };
            if board.song.borrow().art != song.art {
                return; // the next one plays already
            }
            if let Ok(picture) = gdk::Texture::from_bytes(&glib::Bytes::from_owned(data)) {
                board.art.set_paintable(Some(&picture));
            }
        });
    }

    fn show(self: &Rc<Self>, on: bool) {
        let steps = self.steps_box.borrow().clone();
        for part in [Some(&self.all), steps.as_ref()].into_iter().flatten() {
            if on { part.add_css_class("on") } else { part.remove_css_class("on") }
        }
        if on {
            self.tell("{}");
        }
    }

    fn mute(self: &Rc<Self>) {
        if let Some((w, tab)) = self.tab.upgrade().and_then(|t| Some((t.window()?, t))) {
            w.mute(&tab);
            self.tell("{}");
        }
    }

    /// Tells the page what to do, and shows how things then stand.
    fn tell(self: &Rc<Self>, does: &str) {
        let Some(view) = self.tab.upgrade().and_then(|t| t.view()) else { return };
        let (board, none) = (self, None::<&gtk::gio::Cancellable>);
        view.evaluate_javascript(&format!("__seek.floated({does})"), Some(WORLD), None, none, clone!(#[weak] board, move |said| {
            let now: serde_json::Value = said.ok().and_then(|s| serde_json::from_str(&s.to_str()).ok()).unwrap_or_default();
            board.stands(&now);
        }));
    }

    fn stands(&self, now: &serde_json::Value) {
        let (Some(at), Some(long), Some(paused)) = (now["at"].as_f64(), now["long"].as_f64(), now["paused"].as_bool()) else { return };
        self.play.set_icon_name(if paused { "media-playback-start-symbolic" } else { "media-playback-pause-symbolic" });
        self.play.set_tooltip_text(Some(if paused { "Play (Space)" } else { "Pause (Space)" }));
        let muted = self.tab.upgrade().is_some_and(|t| t.muted());
        self.sound.set_icon_name(if muted { "audio-volume-muted-symbolic" } else { "audio-volume-high-symbolic" });
        self.sound.set_tooltip_text(Some(if muted { "Unmute (M)" } else { "Mute (M)" }));
        let song = self.win.has_css_class("song");
        let steps = song && now["next"] == true;
        if self.steps.replace(steps) != steps {
            let (back, on) = if steps { (("media-skip-backward-symbolic", "Previous"), ("media-skip-forward-symbolic", "Next")) }
                else { (("media-seek-backward-symbolic", "Back 15 Seconds (←)"), ("media-seek-forward-symbolic", "On 15 Seconds (→)")) };
            for (b, (icon, tip)) in [(&self.back, back), (&self.on, on)] {
                b.set_icon_name(icon);
                b.set_tooltip_text(Some(tip));
            }
        }
        self.back.set_sensitive(!steps || now["previous"] == true);
        self.line.set_opacity(if long > 0.0 { 1.0 } else { 0.0 });
        self.line.set_sensitive(long > 0.0);
        self.line.set_range(0.0, long.max(1.0));
        self.line.set_value(at);
        self.left.set_label(&if long > 0.0 { clock(long) } else { String::new() });
        self.time.set_label(&match long > 0.0 {
            true if song => clock(at),
            true => format!("{} / {}", clock(at), clock(long)),
            false => "Live".into(),
        });
    }
}

/// Opens the desktop's own menu for the window, where Always on Top is: no app may
/// choose that for itself.
fn keep_on_top(win: &gtk::Window) -> gtk::Widget {
    let b = gtk::Label::builder().label("Keep on Top…").tooltip_text("Choose Always on Top in the menu that opens").css_classes(["float-keep"]).build();
    window_menu(b.upcast(), win)
}

fn window_menu(b: gtk::Widget, win: &gtk::Window) -> gtk::Widget {
    let press = gtk::GestureClick::builder().propagation_phase(gtk::PropagationPhase::Capture).build();
    press.connect_pressed(clone!(#[weak] win, move |g, _, _, _| {
        g.set_state(gtk::EventSequenceState::Claimed);
        if let (Some(event), Some(top)) = (g.current_event(), win.surface().and_downcast::<gdk::Toplevel>()) {
            top.show_window_menu(event);
        }
    }));
    b.add_controller(press);
    b
}
