//! Small pictures of pages, for the Ctrl+Tab cards and a pin's preview. In memory
//! only, and only for the tabs left last.

use adw::prelude::*;
use gtk::{gdk, gdk_pixbuf as pixbuf, gio, glib};
use std::rc::Rc;
use webkit::prelude::WebViewExt;

use crate::covers::Page;
use crate::tab::Tab;

pub const WIDTH: i32 = 352;
pub const SHAPE: f64 = 0.62; // height over width
const KEPT: usize = 10;

/// Picture the tab's page as it is now. A sleeping tab is left asleep.
pub fn take(tab: &Rc<Tab>, done: impl FnOnce() + 'static) {
    let Some(view) = tab.view().filter(|v| !tab.floating.get() && v.width() > 0 && tab.url.get() != "about:blank") else { return };
    let tab = tab.clone();
    glib::spawn_future_local(async move {
        let taken = view.snapshot_future(webkit::SnapshotRegion::Visible, webkit::SnapshotOptions::NONE).await;
        let Some(page) = taken.ok().filter(|t| t.width() > 8 && t.height() > 8).map(Page::of) else { return };
        let small = gio::spawn_blocking(move || small(&page)).await;
        if let Some((width, height, row, bytes)) = small.ok().flatten().filter(|_| tab.has(&view)) {
            let picture = gdk::MemoryTexture::new(width, height, gdk::MemoryFormat::R8g8b8a8, &glib::Bytes::from_owned(bytes), row);
            tab.picture.set(Some(picture.upcast()));
            done();
        }
    });
}

/// The top of the page, WIDTH wide.
fn small(page: &Page) -> Option<(i32, i32, usize, Vec<u8>)> {
    let (w, h) = (page.width, page.height.min((f64::from(page.width) * SHAPE).round() as i32));
    let scale = (f64::from(WIDTH) / f64::from(w)).min(1.0);
    let size = |n: i32| ((f64::from(n) * scale).round() as i32).max(1);
    let small = page.pixels().new_subpixbuf(0, 0, w, h).scale_simple(size(w), size(h), pixbuf::InterpType::Bilinear)?;
    Some((small.width(), small.height(), small.rowstride() as usize, small.read_pixel_bytes().to_vec()))
}

/// (what to show, its picture): the picture filling exactly this room, whatever
/// its own size.
pub fn frame(width: i32, height: i32) -> (gtk::Overlay, gtk::Picture) {
    let picture = gtk::Picture::builder().content_fit(gtk::ContentFit::Cover).build();
    let room = gtk::Box::builder().width_request(width).height_request(height).build();
    let over = gtk::Overlay::builder().child(&room).overflow(gtk::Overflow::Hidden).build();
    over.add_overlay(&picture);
    (over, picture)
}

/// Keep the pictures of the tabs left last, and drop the rest.
pub fn forget(tabs: &[Rc<Tab>]) {
    let mut all: Vec<_> = tabs.iter().filter(|t| t.picture.get().is_some()).collect();
    all.sort_by(|a, b| b.left.get().total_cmp(&a.left.get()));
    all.iter().skip(KEPT).for_each(|t| t.picture.set(None));
}
