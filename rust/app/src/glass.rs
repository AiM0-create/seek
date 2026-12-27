//! The frosted look, for those who want it: the frame round the page is glass, with
//! the desktop's wallpaper soft behind it.
//!
//! GTK can't blur what is behind a window, and GNOME won't, so the wallpaper is blurred
//! once, small, and drawn enlarged under a tint. It costs a few KB and nothing while
//! somebody browses.

use gtk::{gdk, gdk_pixbuf as pixbuf, gio, glib, glib::clone, prelude::*};
use serde_json::json;
use std::cell::{Cell, OnceCell, RefCell};
use std::path::PathBuf;
use std::rc::Rc;

use crate::app::App;
use crate::board_looks::Folder;

const SCHEMA: &str = "org.gnome.desktop.background";
const WIDE: i32 = 72; // the small picture's; its height follows
const BLUR: usize = 3; // the reach of one pass over it, in its own pixels
const PASSES: usize = 3;
const RICH: f64 = 0.9; // how much of the wallpaper's colour stays, once its brightness is evened out
const STRONGEST: f64 = 0.9; // how much of the tint the strongest glass takes away

/// RGB bytes, softened: a box blur each way, a few times over.
fn blurred(mut px: Vec<u8>, w: usize, h: usize) -> Vec<u8> {
    let window = 2 * BLUR + 1;
    for _ in 0..PASSES {
        for (lines, length, step, along) in [(h, w, w * 3, 3), (w, h, 3, w * 3)] {
            let mut out = px.clone();
            for at in (0..lines).flat_map(|line| (0..3).map(move |c| line * step + c)) {
                let of = |i: usize| usize::from(px[at + i.saturating_sub(BLUR).min(length - 1) * along]);
                let mut total: usize = (0..window).map(of).sum();
                for i in 0..length {
                    out[at + i * along] = (total / window) as u8;
                    total = total + of(i + window) - of(i);
                }
            }
            px = out;
        }
    }
    px
}

/// Richer in colour, as light through glass is, and kept away from the ink's own
/// brightness, so words on it can be read on any wallpaper.
fn calmed(px: &[u8], dark: bool) -> Vec<u8> {
    let (low, high, least, most) = if dark { (10.0, 76.0, 0.0, 80.0) } else { (178.0, 250.0, 140.0, 255.0) };
    px.chunks_exact(3).flat_map(|p| {
        let [r, g, b] = [p[0], p[1], p[2]].map(f64::from);
        let light = 0.299 * r + 0.587 * g + 0.114 * b;
        let base = low + (high - low) * light / 255.0;
        [r, g, b].map(|v: f64| (base + (v - light) * RICH).trunc().clamp(least, most) as u8)
    }).collect()
}

/// The wallpaper at `path` as a small soft PNG, in base64. Without one that can be read
/// (none, or a slide show): plain light from a corner.
fn picture(path: Option<PathBuf>, dark: bool) -> String {
    let read = path.and_then(|p| pixbuf::Pixbuf::from_file_at_scale(p, WIDE, WIDE, true).ok());
    let (data, w, h) = match read {
        Some(pix) => {
            let (w, h, n, stride) = (pix.width() as usize, pix.height() as usize, pix.n_channels() as usize, pix.rowstride() as usize);
            let raw = pix.read_pixel_bytes();
            ((0..h).flat_map(|y| (0..w).map(move |x| y * stride + x * n)).flat_map(|at| [raw[at], raw[at + 1], raw[at + 2]]).collect(), w, h)
        }
        None => {
            let (w, h) = (WIDE as usize, WIDE as usize * 5 / 8);
            let at = |x: usize, y: usize| (x as f64 / w as f64 + y as f64 / h as f64) / 2.0;
            let light = |t: f64| [(92.0, 226.0), (132.0, 168.0), (214.0, 190.0)].map(|(a, b): (f64, f64)| (a + (b - a) * t) as u8);
            ((0..h).flat_map(|y| (0..w).flat_map(move |x| light(at(x, y)))).collect(), w, h)
        }
    };
    let bytes = glib::Bytes::from_owned(calmed(&blurred(data, w, h), dark));
    let pix = pixbuf::Pixbuf::from_bytes(&bytes, pixbuf::Colorspace::Rgb, false, 8, w as i32, h as i32, w as i32 * 3);
    pix.save_to_bufferv("png", &[]).map_or(String::new(), |png| glib::base64_encode(&png).into())
}

/// The style, for 10 to 100 % of strength.
fn sheet(light: &str, dark: &str, strength: f64) -> String {
    let s = strength.clamp(10.0, 100.0) / 100.0;
    let (tint, panel) = (1.0 - STRONGEST * s, 1.0 - STRONGEST * s * 0.4);
    let mut css = String::new();
    for (mode, image, frame, ground, ink, edge, share) in [
        ("", light, "@frame", "@ground", "@ink", "rgba(255, 255, 255, 0.75)", 0.07),
        (".dark", dark, "@frame_dark", "@ground_dark", "@ink_dark", "rgba(255, 255, 255, 0.13)", 0.11),
    ] {
        let under = |colour: &str, alpha: f64| {
            let c = format!("alpha({colour}, {alpha:.3})");
            format!("background-color: {colour}; background-image: linear-gradient({c}, {c}), url('data:image/png;base64,{image}'); \
                     background-size: 100% 100%, cover; background-position: center; background-repeat: no-repeat;")
        };
        let win = format!("window.seek-window{mode}");
        for n in 0..6 {
            // A space's colour stays in it.
            let wash = if n > 0 { format!(".wash-{n}") } else { String::new() };
            let colour = if n > 0 { format!("mix({frame}, @colour_{n}, {})", share * 2.0) } else { frame.into() };
            let glass = under(&colour, tint);
            css += &format!("{win}{wash}, {win}{wash}.background, {win}{wash} .column.over, {win}{wash} .column.lifted {{ {glass} }}\n\
                             {win}{wash} .column:not(.over):not(.lifted) {{ background: none; }}\n");
        }
        let soft = |v: f64| format!("alpha({ink}, {v})");
        let (title, muted, faint, on, hover) = (soft(0.86), soft(0.72), soft(0.55), soft(0.11), soft(0.06));
        let (c, over) = (format!("{win} .column"), under(ground, panel));
        css += &format!(
            "{win} .card:not(.bare) {{ border-color: alpha({ink}, 0.10); box-shadow: 0 0 0 1px {edge}, 0 6px 22px rgba(0, 0, 0, 0.14); }}\n\
             {c} .highlight, {c} button.pin.active, {c} .spaces button.current {{ background: {on}; box-shadow: inset 0 1px {edge}; }}\n\
             {c} button.pin, {c} .tab-row .letter {{ background: {hover}; }}\n\
             {c} .tab-row:not(.selected):hover, {c} button.pin:hover, {c} button.fold:hover, {c} .column-foot button:hover, \
             {c} .spaces button:hover, {c} button.tab-close:hover {{ background: {hover}; }}\n\
             {c} .tab-row .title {{ color: {title}; }}\n\
             {c} .column-foot button, {c} .column-foot .host, {c} button.fold, {c} button.pin {{ color: {muted}; }}\n\
             {c} .tab-row.new-tab, {c} .tab-row.new-tab label {{ color: {faint}; }}\n\
             {win} .field, {win} popover.site-card > contents, {win} .find-bar {{ {over} border-color: {edge}; }}\n"
        );
    }
    css
}

#[derive(Default)]
struct Glass {
    /// On the display while the look is on.
    css: RefCell<Option<gtk::CssProvider>>,
    images: RefCell<Option<(String, String)>>, // light, dark
    made: RefCell<String>,                     // what they were made from
    turn: Cell<u32>,
    desk: OnceCell<Option<gio::Settings>>,
}

thread_local!(static GLASS: Rc<Glass> = Rc::default());

/// As the settings and the wallpaper are now.
pub fn show(app: &Rc<App>) {
    let g = GLASS.with(Rc::clone);
    let style = adw::StyleManager::default();
    if !app.is_on("glass") && g.css.borrow().is_none() {
        return;
    }
    let desk = g.desk.get_or_init(|| {
        style.connect_high_contrast_notify(clone!(#[weak] app, move |_| show(&app)));
        gio::SettingsSchemaSource::default()?.lookup(SCHEMA, true)?;
        let desk = gio::Settings::new(SCHEMA);
        desk.connect_changed(None, clone!(#[weak] app, move |_, key| if key.starts_with("picture-uri") { show(&app) }));
        Some(desk)
    });
    if !app.is_on("glass") || style.is_high_contrast() {
        return put(app, &g, None);
    }
    let kept = |key: &str| {
        let desk = desk.as_ref().filter(|d| d.settings_schema().is_some_and(|s| s.has_key(key)))?;
        Some(desk.string(key)).filter(|u| !u.is_empty())
    };
    let path = |uri: Option<glib::GString>| gio::File::for_uri(&uri?).path();
    let (light, dark) = (kept("picture-uri"), kept("picture-uri-dark"));
    let paths = (path(light.clone()), path(dark.or(light)));
    let (made, file) = (format!("{paths:?}"), app.folders.cache.join("glass.json"));
    if g.images.borrow().is_none() {
        // The last ones made: there from the first frame.
        let read = app.store.borrow().read(&file).unwrap_or_default();
        if let (Some(of), Some(light), Some(dark)) = (read["of"].as_str(), read["light"].as_str(), read["dark"].as_str()) {
            g.images.replace(Some((light.into(), dark.into())));
            g.made.replace(of.into());
        }
    }
    let css = g.images.borrow().as_ref().map(|(light, dark)| sheet(light, dark, app.number("glass_strength")));
    let stale = css.is_none() || *g.made.borrow() != made;
    if css.is_some() {
        put(app, &g, css);
    }
    if !stale {
        return;
    }
    g.turn.set(g.turn.get() + 1);
    let (turn, app) = (g.turn.get(), Rc::downgrade(app));
    glib::spawn_future_local(async move {
        let both = gio::spawn_blocking(move || (picture(paths.0, false), picture(paths.1, true))).await;
        let (Ok(both), Some(app)) = (both, app.upgrade()) else { return };
        if turn == g.turn.get() {
            app.store.borrow_mut().write(&file, json!({"of": made, "light": both.0, "dark": both.1}), false);
            g.images.replace(Some(both));
            g.made.replace(made);
            show(&app);
        }
    });
}

fn put(app: &App, g: &Glass, css: Option<String>) {
    let Some(display) = gdk::Display::default() else { return };
    if let Some(old) = g.css.take() {
        gtk::style_context_remove_provider_for_display(&display, &old);
    }
    let strength = if css.is_some() { app.number("glass_strength") / 100.0 } else { 0.0 };
    if let Some(css) = css {
        let new = gtk::CssProvider::new();
        new.load_from_string(&css);
        gtk::style_context_add_provider_for_display(&display, &new, gtk::STYLE_PROVIDER_PRIORITY_APPLICATION + 1);
        g.css.replace(Some(new));
    }
    app.windows.get().iter().for_each(|w| folders(w.win.upcast_ref(), strength));
}

/// Boards' folders draw their own glass (board_looks.rs): anew, now.
fn folders(widget: &gtk::Widget, strength: f64) {
    if let Some(folder) = widget.downcast_ref::<Folder>() {
        return folder.set_glass(strength);
    }
    let mut next = widget.first_child();
    while let Some(child) = next {
        folders(&child, strength);
        next = child.next_sibling();
    }
}
