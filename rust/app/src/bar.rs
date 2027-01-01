//! The row above the page: back, forward, reload, the address and the site.

use adw::prelude::*;
use gtk::{glib, pango, Align};
use seek_core::address::is_local;
use std::rc::Rc;
use webkit::prelude::*;

use crate::column::show_lock;
use crate::engine::{at_rest, host_of};
use crate::tab::Tab;

pub struct Bar {
    pub root: gtk::WindowHandle,
    pub row: gtk::Box,
    pub tabs: gtk::Button,
    pub back: gtk::Button,
    pub forward: gtk::Button,
    pub reload: gtk::Button,
    pub address: gtk::Button,
    label: gtk::Label,
    /// Float the video, or bring it back.
    pub film: gtk::Button,
    pub site: gtk::Button,
    lock: gtk::Image,
    /// The page's menu.
    pub more: gtk::MenuButton,
}

impl Bar {
    pub fn new() -> Self {
        let button = |icon: &str, tip: &str| gtk::Button::builder().icon_name(icon).tooltip_text(tip).valign(Align::Center).build();
        let label = gtk::Label::builder().xalign(0.0).hexpand(true).ellipsize(pango::EllipsizeMode::Middle).build();
        let address = gtk::Button::builder().child(&label).hexpand(true).valign(Align::Center).margin_start(6).margin_end(6);
        let lock = gtk::Image::new();
        let bar = Self {
            root: gtk::WindowHandle::new(),
            row: gtk::Box::builder().spacing(2).css_classes(["address-bar"]).build(),
            tabs: button("sidebar-show-symbolic", "Show the Tabs (Ctrl+S)"),
            back: button("go-previous-symbolic", "Back (Alt+←)"),
            forward: button("go-next-symbolic", "Forward (Alt+→)"),
            reload: button("view-refresh-symbolic", "Reload (Ctrl+R)"),
            address: address.css_classes(["address"]).tooltip_text("Search or enter address (Ctrl+L)").build(),
            label,
            film: gtk::Button::builder().label("Float").valign(Align::Center).visible(false).css_classes(["film"]).build(),
            site: gtk::Button::builder().child(&lock).valign(Align::Center).build(),
            lock,
            more: gtk::MenuButton::builder().icon_name("view-more-symbolic").tooltip_text("This Page").valign(Align::Center).build(),
        };
        bar.tabs.set_visible(false); // until they are collapsed
        for b in [&bar.tabs, &bar.back, &bar.forward, &bar.reload, &bar.address, &bar.film, &bar.site] {
            bar.row.append(b);
        }
        bar.row.append(&bar.more);
        bar.root.set_child(Some(&bar.row));
        bar
    }

    /// The window's own buttons, at the end the desktop has them.
    pub fn take_controls(&self, controls: &gtk::WindowControls, end: bool) {
        if let Some(old) = controls.parent().and_downcast::<gtk::Box>() {
            old.remove(controls);
        }
        if end { self.row.append(controls) } else { self.row.prepend(controls) }
    }

    /// What the row says about the tab in front.
    pub fn show(&self, tab: Option<&Rc<Tab>>) {
        let view = tab.and_then(|t| t.view());
        self.back.set_sensitive(tab.is_some_and(|t| t.can_step(true)));
        self.forward.set_sensitive(tab.is_some_and(|t| t.can_step(false)));
        self.reload.set_sensitive(view.is_some());
        self.more.set_sensitive(view.is_some());
        let floating = tab.is_some_and(|t| t.floating.get());
        self.film.set_visible(floating || view.is_some() && tab.is_some_and(|t| t.film.get()));
        let song = floating && tab.is_some_and(|t| t.window().is_some_and(|w| w.app.floating.get().is_some_and(|f| f.song)));
        self.film.set_label(if song { "Close Player" } else if floating { "Bring Back" } else { "Float" });
        self.film.set_tooltip_text(Some(if song { "Close the Player, the Sound Goes On (Ctrl+Shift+P)" }
            else if floating { "Bring the Video Back (Ctrl+Shift+P)" } else { "A Small Window for What Plays Here (Ctrl+Shift+P)" }));
        let loading = view.is_some_and(|v| v.is_loading());
        self.reload.set_icon_name(if loading { "process-stop-symbolic" } else { "view-refresh-symbolic" });
        self.reload.set_tooltip_text(Some(if loading { "Stop (Esc)" } else { "Reload (Ctrl+R)" }));
        let url = tab.map(|t| t.url.get()).unwrap_or_default();
        let failed = tab.is_some_and(|t| t.failed.get());
        let dim = |t: &str| if t.is_empty() { String::new() } else { format!("<span alpha=\"55%\">{}</span>", glib::markup_escape_text(t)) };
        if url.is_empty() || url == "about:blank" {
            self.label.set_markup(&dim("Search or enter address"));
        } else if let Some(tab) = tab.filter(|t| t.native.get().is_some()) {
            self.label.set_label(&tab.title.get());
        } else {
            let (before, name, after) = at_rest(&url);
            let plain = url.starts_with("http://") && !failed && !is_local(&host_of(&url));
            let warning = dim(if plain { "Not secure — " } else { "" });
            let name = glib::markup_escape_text(&name);
            self.label.set_markup(&format!("{warning}{}<span weight=\"500\">{name}</span>{}", dim(&before), dim(&after)));
        }
        self.site.set_visible(url.starts_with("http") && !failed); // one never reached is neither safe nor unsafe
        let safe = tab.is_some_and(|t| t.safe());
        self.site.set_tooltip_text(Some("Site Information (Ctrl+I)"));
        show_lock(&self.lock, safe);
    }

    /// (x, y, width) of the address in the card, or None when hidden.
    pub fn spot(&self, card: &impl IsA<gtk::Widget>) -> Option<(i32, i32, i32)> {
        let b = self.address.compute_bounds(card).filter(|_| self.root.is_mapped())?;
        Some((b.x() as i32, b.y() as i32, b.width() as i32))
    }
}
