//! The picture over a tab that is waking, so its page doesn't come back as a
//! blank. Taken as it falls asleep and kept in a cache folder emptied at launch;
//! never for a private tab.

use adw::prelude::*;
use gtk::{gdk, gdk_pixbuf as pixbuf, gio};
use std::cell::Cell;
use std::path::PathBuf;
use std::rc::Rc;
use webkit::prelude::WebViewExt;

use crate::tab::Tab;
use crate::timer::Timer;

const LONGEST_MS: u64 = 4000; // over a page that is slow to come
pub const AFTER_COMMIT_MS: u64 = 450; // by then a page has something to show

fn folder(tab: &Tab) -> Option<PathBuf> {
    Some(tab.window()?.app.folders.cache.join("covers"))
}

fn path_of(tab: &Tab) -> Option<PathBuf> {
    Some(folder(tab)?.join(format!("{}.jpg", tab.id)))
}

/// Picture the tab's page, and come back whatever came of it.
pub async fn save(tab: &Rc<Tab>, view: &webkit::WebView) {
    let Some(path) = path_of(tab).filter(|_| !tab.profile.private && view.width() > 0) else { return };
    let taken = view.snapshot_future(webkit::SnapshotRegion::Visible, webkit::SnapshotOptions::NONE).await;
    let Some(page) = taken.ok().filter(|t| t.width() > 8 && t.height() > 8).map(Page::of) else { return };
    // Copying and packing a whole page takes longer than a frame.
    gio::spawn_blocking(move || {
        let _ = path.parent().map(std::fs::create_dir_all);
        if page.save(&path).is_none() {
            let _ = std::fs::remove_file(&path);
        }
    });
}

/// A picture's bytes, which another thread may have.
pub struct Page {
    pub width: i32,
    pub height: i32,
    row: usize,
    bytes: Vec<u8>,
}

impl Page {
    pub fn of(texture: gdk::Texture) -> Self {
        let (width, height) = (texture.width(), texture.height());
        let mut down = gdk::TextureDownloader::new(&texture);
        down.set_format(gdk::MemoryFormat::R8g8b8a8);
        let (bytes, row) = down.download_bytes();
        Self { width, height, row, bytes: bytes.to_vec() }
    }

    pub fn pixels(&self) -> pixbuf::Pixbuf {
        let bytes = gtk::glib::Bytes::from(&self.bytes);
        pixbuf::Pixbuf::from_bytes(&bytes, pixbuf::Colorspace::Rgb, true, 8, self.width, self.height, self.row as i32)
    }

    fn save(&self, path: &std::path::Path) -> Option<()> {
        // JPEG has no clear pixels.
        let solid = pixbuf::Pixbuf::new(pixbuf::Colorspace::Rgb, false, 8, self.width, self.height)?;
        solid.fill(0xFFFF_FFFF);
        self.pixels().composite(&solid, 0, 0, self.width, self.height, 0.0, 0.0, 1.0, 1.0, pixbuf::InterpType::Nearest, 255);
        solid.savev(path, "jpeg", &[("quality", "80")]).ok()
    }
}

pub fn forget(tab: &Tab) {
    if let Some(path) = path_of(tab) {
        let _ = std::fs::remove_file(path);
    }
}

/// A window's: over its pages, showing the one that is waking as it was.
pub struct Cover {
    pub root: gtk::Picture,
    of: Cell<Option<u64>>,
    timer: Timer,
}

impl Cover {
    pub fn new() -> Rc<Self> {
        let root = gtk::Picture::builder().content_fit(gtk::ContentFit::Cover).can_target(false).visible(false).build();
        Rc::new(Self { root, of: Cell::new(None), timer: Timer::default() })
    }

    pub fn is_of(&self, tab: &Tab) -> bool {
        self.of.get() == Some(tab.id)
    }

    pub fn lay(self: &Rc<Self>, tab: &Tab) {
        self.lift(0);
        if let Some(path) = path_of(tab).filter(|p| tab.pair.get().is_none() && p.exists()) {
            self.root.set_filename(Some(path));
            self.root.set_visible(true);
            self.of.set(Some(tab.id));
            self.lift(LONGEST_MS);
        }
    }

    /// The tab as it was before its video floated, while its page settles.
    pub fn show(self: &Rc<Self>, tab: &Tab, picture: &gdk::Texture, ms: u64) {
        self.lift(0);
        if tab.pair.get().is_none() {
            self.root.set_paintable(Some(picture));
            self.root.set_visible(true);
            self.of.set(Some(tab.id));
            self.lift(ms);
        }
    }

    /// Take it off, at once or in a moment.
    pub fn lift(self: &Rc<Self>, after: u64) {
        self.timer.stop();
        if after > 0 {
            let own = Rc::downgrade(self);
            return self.timer.start(after, move || if let Some(own) = own.upgrade() { own.lift(0) });
        }
        self.of.set(None);
        self.root.set_visible(false);
        self.root.set_paintable(None::<&gdk::Paintable>);
    }
}
