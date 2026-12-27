//! The floating video. GTK 4 has no keep-above: the page gets a small plain window
//! of its own (GNOME's Always on Top keeps it over everything else).

use adw::prelude::*;
use webkit::prelude::WebViewExt;
use gtk::{gdk, glib, glib::clone, Align};
use std::rc::Rc;
use std::time::Duration;

use crate::app::App;
use crate::engine::WORLD;
use crate::page::{ask_page, run};
use crate::tab::Tab;

const SIZE: (i32, i32) = (480, 270);
const NOTE: &str = "Playing in a floating window · <a href=\"back\">Bring It Back</a>";
const KEEP: Duration = Duration::from_secs(5); // its button stays this long by itself
const FIT: Duration = Duration::from_millis(300);

#[derive(Clone)]
pub struct Floating {
    pub tab: Rc<Tab>,
    win: gtk::Window,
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
        self.floating.set(Some(Floating { tab: tab.clone(), win: win.clone(), over: over.clone() }));
        keep_on_top(&win, &over);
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
            glib::Propagation::Proceed
        }));
        win.add_controller(keys);
        win.present();
        if let Some(w) = tab.window() {
            w.changed(tab);
        }
        // The window in the video's own shape, its title bar apart.
        glib::timeout_add_local_once(FIT, clone!(#[weak] win, #[weak] view, move || {
            let none = None::<&gtk::gio::Cancellable>;
            view.clone().evaluate_javascript("__seek.shape()", Some(WORLD), None, none, clone!(#[weak] view, move |said| {
                let ratio = said.map_or(0.0, |s| s.to_double());
                if ratio > 0.0 && view.height() > 0 {
                    // A tall one no taller than a square one.
                    let wide = SIZE.0.min((f64::from(SIZE.0) * 0.75 / ratio) as i32);
                    let bar = win.height() - view.height();
                    win.set_default_size(wide, (f64::from(wide) * ratio) as i32 + bar);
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

/// A button that opens the desktop's own menu for the window, where Always on Top
/// is: no app may choose that for itself. There at first, and while the pointer is
/// over the video.
fn keep_on_top(win: &gtk::Window, over: &gtk::Overlay) {
    let b = gtk::Label::builder().label("Keep on Top…").halign(Align::End).valign(Align::Start).margin_top(10).margin_end(10);
    let b = b.tooltip_text("Choose Always on Top in the menu that opens").css_classes(["toast"]).build();
    let press = gtk::GestureClick::new();
    press.connect_pressed(clone!(#[weak] win, move |g, _, _, _| {
        g.set_state(gtk::EventSequenceState::Claimed);
        if let (Some(event), Some(top)) = (g.current_event(), win.surface().and_downcast::<gdk::Toplevel>()) {
            top.show_window_menu(event);
        }
    }));
    b.add_controller(press);
    over.add_overlay(&b);
    let near = gtk::EventControllerMotion::new();
    near.connect_enter(clone!(#[weak] b, move |_, _, _| b.set_opacity(1.0)));
    near.connect_leave(clone!(#[weak] b, move |_| b.set_opacity(0.0)));
    over.add_controller(near.clone());
    glib::timeout_add_local_once(KEEP, clone!(#[weak] b, #[weak] near, move || if !near.contains_pointer() { b.set_opacity(0.0) }));
}
