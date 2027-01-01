//! What a window shows over its page or beside it: the Peek, a pin's preview, the
//! Ctrl+Tab cards, the bookmarks bar, the panel for questions, the sign-in card.

use gtk::{glib, glib::clone, prelude::*};
use std::cell::OnceCell;
use std::rc::Rc;

use crate::aside::Aside;
use crate::collect::Collect;
use crate::held::Held;
use crate::marks::MarksBar;
use crate::peek::Peek;
use crate::preview::Preview;
use crate::signin::SignIn;
use crate::switcher::Switcher;
use crate::tab::Tab;
use crate::window::Window;

pub struct Extras {
    pub peek: Rc<Peek>,
    pub preview: Rc<Preview>,
    pub switcher: Rc<Switcher>,
    pub signin: Rc<SignIn>,
    /// Made the first time they are on.
    marks: OnceCell<Rc<MarksBar>>,
    pub aside: OnceCell<Rc<Aside>>,
    pub collect: OnceCell<Rc<Collect>>,
    /// The card of a page just kept in the bookmarks.
    pub mark_card: Held<Option<gtk::Popover>>,
}

impl Extras {
    pub fn new(card: &gtk::Overlay) -> Self {
        let peek = Peek::new();
        card.add_overlay(&peek.root);
        Self {
            peek,
            preview: Preview::new(),
            switcher: Switcher::new(),
            signin: SignIn::new(),
            marks: OnceCell::new(),
            aside: OnceCell::new(),
            collect: OnceCell::new(),
            mark_card: Held::default(),
        }
    }

    pub fn belong_to(&self, w: &Rc<Window>) {
        self.peek.belongs_to(w);
        self.preview.belongs_to(w);
        self.switcher.belongs_to(w);
        self.signin.belongs_to(w);
        w.root.add_overlay(&self.preview.root);
        w.root.add_overlay(&self.switcher.root);
    }

    /// The window isn't the one in use any more.
    pub fn left(&self) {
        self.switcher.stop();
        self.preview.hide();
        self.signin.close();
    }

    /// The window goes.
    pub fn gone(&self, _w: &Rc<Window>) {
        self.peek.close(false);
        self.left();
        if let Some(bar) = self.marks.get() {
            bar.follow(None);
        }
        if let Some(aside) = self.aside.get() {
            aside.gone();
        }
        if let Some(collect) = self.collect.get() {
            collect.gone();
        }
    }
}

impl Window {
    /// Another page over this one (Shift+click).
    pub fn peek_at(self: &Rc<Self>, uri: &str, from: &Rc<Tab>) {
        self.site_card.close();
        self.extras.preview.hide();
        self.extras.peek.open(uri, from);
    }

    /// A page opens a tab: which one it goes after. From a Peek it comes in front of it,
    /// not behind. A link's new page has no opener, so the Peek can go; a script's (a
    /// sign-in, say) may need it, so the Peek becomes a tab.
    pub fn peek_opens(self: &Rc<Self>, opener: &Rc<Tab>, link: bool) -> Rc<Tab> {
        let peek = &self.extras.peek;
        if peek.tab().is_some_and(|t| Rc::ptr_eq(&t, opener)) {
            if let Some(origin) = peek.origin.get().filter(|_| link) {
                // Not while WebKit is still asking for the new page: just after it.
                let (w, gone) = (self, Rc::downgrade(opener));
                glib::idle_add_local_full(glib::Priority::HIGH_IDLE, clone!(#[weak] w, #[upgrade_or] glib::ControlFlow::Break, move || {
                    if w.extras.peek.tab().is_some_and(|t| gone.ptr_eq(&Rc::downgrade(&t))) {
                        w.extras.peek.close(true);
                    }
                    glib::ControlFlow::Break
                }));
                return origin;
            }
            peek.keep();
        }
        opener.clone()
    }

    /// The bookmarks bar above the page, made the first time it's on.
    pub fn show_marks(self: &Rc<Self>, on: bool) {
        if !on && self.extras.marks.get().is_none() {
            return;
        }
        let bar = self.extras.marks.get_or_init(|| {
            let bar = MarksBar::new(self);
            self.over_page.insert_child_after(&bar.root, Some(&self.bar.root));
            bar
        });
        bar.root.set_visible(on);
        bar.follow(on.then(|| self.profile.get().marks()));
    }

    /// Those of the space on screen.
    pub fn follow_marks(&self) {
        if let Some(bar) = self.extras.marks.get().filter(|b| b.root.is_visible()) {
            bar.follow(Some(self.profile.get().marks()));
        }
    }

    /// The panel under the page that collects what it lists.
    pub fn show_collect(self: &Rc<Self>, on: Option<bool>) {
        let shown = self.extras.collect.get().is_some_and(|c| c.root.is_visible());
        let on = on.unwrap_or(!shown);
        if !on {
            if let Some(panel) = self.extras.collect.get().filter(|_| shown) {
                panel.root.set_visible(false);
                self.link.set_margin_bottom(self.link.margin_start());
                panel.gone();
                if let Some(view) = self.page_tab().and_then(|t| t.view()) {
                    view.grab_focus();
                }
            }
            return;
        }
        let panel = self.extras.collect.get_or_init(|| {
            let panel = Collect::new(self);
            self.over_page.append(&panel.root);
            panel
        });
        panel.fit();
        panel.root.set_visible(true);
        // A link's address is shown above it.
        self.link.set_margin_bottom(panel.root.height_request() + self.link.margin_start());
        panel.look();
    }

    /// Another page is in front, or its page has come.
    pub fn follow_collect(&self) {
        if let Some(panel) = self.extras.collect.get().filter(|c| c.root.is_visible()) {
            panel.follow();
        }
    }

    /// The panel that asks a model about the page: shown, put away, or the other of
    /// the two.
    pub fn show_aside(self: &Rc<Self>, on: Option<bool>) {
        let shown = self.extras.aside.get().is_some_and(|a| a.root.is_visible());
        let on = on.unwrap_or(!shown);
        if on == shown {
            return;
        }
        if on {
            let aside = self.extras.aside.get_or_init(|| {
                let aside = Aside::new(self);
                self.beside.append(&aside.root);
                aside
            });
            aside.root.set_visible(true);
            aside.focus();
        } else {
            if let Some(aside) = self.extras.aside.get() {
                aside.root.set_visible(false);
            }
            if let Some(view) = self.page_tab().and_then(|t| t.view()) {
                view.grab_focus();
            }
        }
    }
}
