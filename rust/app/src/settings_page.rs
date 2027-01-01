//! seek://settings: a rail of sections with one pill that glides between them, a
//! field that finds a setting by any word, and rows made from SECTIONS.

use adw::prelude::*;
use gtk::{gio, glib, glib::clone, Align};
use seek_core::{folders, memory, names::display, settings_index, storage, translate};
use serde_json::{json, Value};
use std::cell::{Cell, RefCell};
use std::rc::{Rc, Weak};

use crate::app::App;
use crate::motion;
use crate::pages::{Here, Page};
use crate::plate::{self, Line};
use crate::window::Window;
use crate::{ask::sure, folders_card};

const ROW: i32 = 30; // a section in the rail
const DESKTOP_ID: &str = "seek.desktop"; // install.sh
const SLEEP: &[i64] = &[0, 5, 10, 15, 30, 60, 120, 240];
const RECENT: &[i64] = &[0, 200, 300, 500, 1000, 2000, 4000];
const SHARE: &[i64] = &[0, 10, 15, 25, 50];
const REFRESH: &[i64] = &[1, 2, 4, 7, 14];
const CLOSE: &[i64] = &[0, 12, 24, 168, 720];
const STRENGTH: &[i64] = &[10, 20, 30, 40, 50, 60, 70, 80, 90, 100];
/// The languages a page can be translated into.
const TONGUES: &[(&str, &str)] = &{
    let mut all = [("", "The system's"); translate::LANGUAGES.len() + 1];
    let mut i = 0;
    while i < translate::LANGUAGES.len() {
        all[i + 1] = (translate::LANGUAGES[i].0, translate::LANGUAGES[i].1);
        i += 1;
    }
    all
};
const SMALLEST: &[i64] = &[0, 10, 12, 14, 16, 18, 20, 24]; // px

#[derive(Clone, Copy)]
enum Detail {
    Is(&'static str),
    /// How things are now.
    Now(fn(&Rc<App>) -> String),
}

/// (the value kept, its words)
type Options = &'static [(&'static str, &'static str)];

#[derive(Clone, Copy)]
enum Control {
    Switch(&'static str),
    Segments(&'static str, Options),
    List(&'static str, Options),
    Steps(&'static str, &'static [i64], fn(i64) -> String),
    Button(&'static str, fn(&Rc<Settings>, &Rc<Window>)),
    /// To one of Seek's other pages.
    Open(&'static str),
    Calls,
    Nothing,
}

/// One setting. `also`: what else people call it. `needs`: the setting it hangs
/// on, and the reason shown while that is off.
struct Row {
    title: &'static str,
    detail: Detail,
    control: Control,
    also: &'static str,
    needs: Option<(&'static str, &'static str)>,
    advanced: bool,
}

const fn row(title: &'static str, detail: &'static str, control: Control, also: &'static str) -> Row {
    Row { title, detail: Detail::Is(detail), control, also, needs: None, advanced: false }
}

const fn now(title: &'static str, detail: fn(&Rc<App>) -> String, control: Control, also: &'static str) -> Row {
    Row { title, detail: Detail::Now(detail), control, also, needs: None, advanced: false }
}

impl Row {
    const fn needs(mut self, key: &'static str, reason: &'static str) -> Self {
        self.needs = Some((key, reason));
        self
    }

    const fn advanced(mut self) -> Self {
        self.advanced = true;
        self
    }
}

type Group = (&'static str, &'static [Row]);
const BLOCKING: &str = "Only while ads are blocked";

const SECTIONS: &[(&str, &str, &[Group])] = &[
    ("General", "preferences-system-symbolic", &[
        ("Search", &[
            row("Search with", "Where words typed in the address field go", Control::List("search_engine", &[
                ("brave", "Brave"), ("duckduckgo", "DuckDuckGo"), ("google", "Google"), ("startpage", "Startpage"), ("kagi", "Kagi"),
            ]), "search engine default google brave duckduckgo startpage kagi"),
        ]),
        ("Starting", &[
            row("Open the tabs from last time", "And stay signed in to their sites. Off, Seek starts with an empty window",
                Control::Switch("restore_session"), "restore session startup start reopen windows homepage home page"),
            row("Open video calls in your other browser", "Seek's own calls are new, so a Meet, Zoom or Teams link goes there. It asks the first time",
                Control::Calls, "google meet zoom teams webex jitsi camera microphone webrtc"),
            now("Default browser", default_detail, Control::Button("Make Default", make_default), "links other apps open system"),
        ]),
        ("Coming from another browser", &[
            row("Bring things over", "Bookmarks, history, passwords and open tabs from Brave, Chrome, Edge or Chromium", Control::Open("import"),
                "import bookmarks migrate transfer chrome brave edge"),
        ]),
        ("Your other computers", &[
            row("Sync", "Bookmarks, history and settings, through a folder you share between them already. Encrypted, with no account",
                Control::Open("sync"), "synchronise account google drive dropbox nextcloud syncthing devices profile cloud"),
        ]),
        ("Language models", &[
            row("Ask about a page", "Connect Ollama, Claude, OpenAI, Gemini or another model of your own. A page's ⋮ menu asks it (Ctrl+Shift+A)",
                Control::Open("models"), "ai llm chatgpt gpt claude gemini ollama assistant summarise api key subscription"),
        ]),
        ("Files", &[
            now("Save downloads in", |app| folders::short(&app.downloads_folder().to_string_lossy()), Control::Button("Choose…", choose_folder),
                "downloads download folder location directory"),
            row("Sort them by type", "Into Pictures, Videos, Music, Documents, Archives and Apps, inside that folder",
                Control::Switch("downloads_by_kind"), "group kind smart organise images files downloads"),
            now("Folders for sites", site_folders, Control::Button("Manage…", |_, w| folders_card::manage(w)),
                "downloads per site website default folder smart group organise"),
        ]),
    ]),
    ("Appearance", "applications-graphics-symbolic", &[
        ("Look", &[
            row("Theme", "Light or dark, or whichever the desktop uses",
                Control::Segments("theme", &[("system", "Auto"), ("light", "Light"), ("dark", "Dark")]), "colour color light dark night mode system"),
            row("Glass", "The frame round the page is frosted glass, with your wallpaper soft behind it", Control::Switch("glass"),
                "liquid frosted transparent translucent blur mica"),
            row("Glass strength", "How much of the wallpaper comes through", Control::Steps("glass_strength", STRENGTH, percent),
                "liquid frosted transparent translucent blur opacity").needs("glass", "Turn on Glass first"),
            row("Darken light pages", "While Seek is dark, sites with no dark look of their own get one. Ctrl+Shift+L switches the site \
                 you're on", Control::Switch("darken_pages"), "dark mode night dusk black websites"),
            row("Tab position", "Ctrl+S collapses them",
                Control::Segments("sidebar_side", &[("left", "Left"), ("right", "Right"), ("top", "Top"), ("bottom", "Bottom")]),
                "where the tabs are bar sidebar column move side left right top bottom strip vertical horizontal fold hide collapse"),
            row("Collapse to icons", "Tabs on the left or right stay as their icons. Off, Ctrl+S hides them, and the window's edge brings \
                 them out", Control::Switch("fold_to_icons"), "hide tabs column fold narrow slim small sidebar icons only favicons"),
            row("Address bar above the page", "Back, forward, reload, the address and the page's menu. Off, Ctrl+L or Ctrl+T brings the \
                 address, and the main menu brings the bar back", Control::Switch("show_address"),
                "search bar toolbar url navigation back forward reload refresh buttons top"),
            row("Bookmarks bar above the page", "The bookmarks in no folder, and the folders. Ctrl+Shift+B", Control::Switch("bookmarks_bar"),
                "favourites favorites toolbar"),
        ]),
        ("Advanced", &[
            row("Smooth wheel scrolling", "Each notch of a mouse wheel glides", Control::Switch("smooth_wheel"),
                "mouse animation cpu").advanced(),
        ]),
    ]),
    ("Tabs", "view-paged-symbolic", &[
        ("Memory", &[
            row("Put unused tabs to sleep after", "A sleeping tab gives its memory back and opens where you left it. Tabs playing sound, \
                 in a call or with something typed in them stay awake", Control::Steps("sleep_after_minutes", SLEEP, minutes),
                "suspend discard ram idle background minutes"),
            row("Keep recent pages ready, up to", "While open pages hold more than this, the ones you left over 2 minutes ago sleep early. \
                 The page you were on before this one stays, and so does any still doing something",
                Control::Steps("pages_recent_mb", RECENT, recent), "memory saver ram working set light"),
            row("Memory open pages may use", "Past it, the tabs unused longest sleep early, until the rest fit. A tab used in the last 5 \
                 minutes stays, and so does any the row above keeps awake", Control::Steps("pages_memory_percent", SHARE, share),
                "limit ram cap gigabytes"),
            row("Show a tab's memory", "Rest the pointer on a tab, and its name gives way to what its page holds",
                Control::Switch("tab_memory"), "ram usage hover megabytes"),
            row("What each tab uses", "Every open page, the heaviest first, to put to sleep or close", Control::Open("memory"),
                "ram usage task manager heavy"),
        ]),
        ("Spaces", &[
            row("Spaces", "Rows of tabs that take turns in the column, each with its own sign-ins if you like. Swipe sideways over the tabs, \
                 or Ctrl+Alt+1 to 9", Control::Open("spaces"), "profiles workspaces accounts containers work personal"),
        ]),
        ("Groups", &[
            row("Group links with their page", "A link opened behind the page you're on goes in a group with it, named after the site",
                Control::Switch("group_links"), "ctrl click middle tab groups automatic"),
            row("Group tabs by site", "Once, for the tabs open now. Also in the menu, or Ctrl+Alt+S",
                Control::Button("Group", |_, w| w.group_by_site()), "sort organise organize tidy smart automatic"),
        ]),
        ("Tidying up", &[
            row("Close tabs left alone for", "Pinned tabs, tabs playing sound and tabs with something typed in them stay",
                Control::Steps("close_after_hours", CLOSE, hours), "archive auto close old unused"),
            row("Closed tabs", "The ones Seek closed, kept for 30 days", Control::Open("closed"), "archive reopen"),
        ]),
    ]),
    ("Browsing", "web-browser-symbolic", &[
        ("Links", &[
            row("Links from other apps in a small window", "Keep moves the page to the main window. Off, they open as tabs",
                Control::Switch("little_window"), "little external mail popup"),
            row("Show where a link goes", "At the foot of the page, while the pointer is on it", Control::Switch("status_line"),
                "status bar hover url preview"),
            row("Float videos by themselves", "Leave a tab that plays a video and it comes along in a small window. Off, it plays on in its tab",
                Control::Switch("float_by_itself"), "float floating follows auto picture in picture pip popout small window youtube background"),
            row("Peek with Shift-click", "Opens a link in a panel over the page. Off, it opens in a new tab in front", Control::Switch("peek"),
                "preview panel"),
        ]),
        ("Translation", &[
            row("Offer to translate", "For a page in a language that isn't your system's, the address bar has a Translate button. Right-click it \
                 for always, or never. It all happens on this computer", Control::Switch("translate_offer"), "translate language foreign google mozilla firefox"),
            row("Translate pages to", "", Control::List("translate_to", TONGUES), "translate language target english hindi"),
            now("Languages kept", |app| app.languages_kept(), Control::Button("Remove", remove_languages), "translate language model download delete space offline"),
        ]),
    ]),
    ("Privacy", "security-high-symbolic", &[
        ("Blocking", &[
            row("Block ads, trackers and cookie notices", "With the lists Brave uses. Pages already open change when they're reloaded. \
                 For one site only, use its site card (Ctrl+I)", Control::Switch("block_ads"), "adblock shield ublock easylist adverts banners"),
            now("Filter lists", |app| app.shield.status(), Control::Button("Update Now", update_lists), "adblock refresh easylist")
                .needs("block_ads", BLOCKING),
        ]),
        ("Connections", &[
            row("Ask for https first", "The plain http page opens only when a site has no secure one", Control::Switch("https_first"),
                "encrypted secure tls ssl http"),
            row("Let sites ask for the camera", "Each site asks first, and nothing opens before you say yes. Off, no page can reach it at all. \
                 Counts once Seek has started again", Control::Switch("camera"), "webcam video permission microphone photo"),
            row("Block third-party cookies", "Cookies from sites other than the one you're on", Control::Switch("block_third_party_cookies"),
                "tracking"),
        ]),
        ("Passwords", &[
            row("Offer your accounts in sign-in forms", "Nothing is filled until you pick one", Control::Switch("fill_passwords"),
                "autofill login username"),
            row("Offer to save passwords", "Kept in the desktop's keyring. Never asked in a private window", Control::Switch("save_passwords"),
                "remember login keyring"),
            row("Suggest strong passwords", "On sign-up forms. A password Seek makes is kept as you send the form, so it needs the offer to \
                 save, above", Control::Switch("suggest_passwords"), "generate random new sign up"),
            row("Your passwords", "Every account Seek keeps", Control::Open("passwords"), "logins accounts manager"),
        ]),
        ("What Seek remembers", &[
            row("History", "Kept on this computer only", Control::Button("Clear…", clear_history), "clear delete erase forget browsing visited"),
            row("Cookies and site data", "Clearing them signs you out of every site", Control::Button("Clear…", clear_site_data),
                "clear delete log sign out storage cache"),
        ]),
        ("Advanced", &[
            row("Update filter lists every", "They're downloaded in the background", Control::Steps("adblock_refresh_days", REFRESH, days),
                "adblock refresh days").needs("block_ads", BLOCKING).advanced(),
        ]),
    ]),
    ("Accessibility", "preferences-desktop-accessibility-symbolic", &[
        ("Seeing", &[
            row("Colour blindness", "Moves the colours that look alike apart, in Seek and in every page. Menus keep theirs",
                Control::List("colour_help", &[
                    ("off", "Off"), ("red", "Red looks dark (protan)"), ("green", "Red and green look alike (deutan)"),
                    ("blue", "Blue and yellow (tritan)"), ("grey", "No colour at all"),
                ]), "color blind colorblind daltonism protanopia deuteranopia tritanopia greyscale grayscale filter"),
            row("Smallest text on pages", "Smaller letters are drawn at this size. To make one site bigger, Ctrl++",
                Control::Steps("smallest_text", SMALLEST, smallest), "font size larger bigger letters zoom"),
            row("Underline links", "On every page, so colour isn't all that tells a link", Control::Switch("underline_links"), "colour color blind"),
            row("Stronger contrast", "Darker words and lines in Seek itself", Control::Switch("strong_contrast"), "high contrast low vision grey"),
        ]),
        ("Motion", &[
            row("Less motion", "Nothing slides or springs, and pages are asked to keep still too. Off, Seek does as the desktop does",
                Control::Switch("less_motion"), "reduce animations motion effects dizzy vestibular"),
        ]),
    ]),
    ("Keyboard & Mouse", "input-keyboard-symbolic", &[
        ("Keyboard", &[
            row("Keyboard shortcuts", "Every key Seek listens for (Ctrl+?)", Control::Button("Show", |_, w| crate::shortcuts::show(&w.win)),
                "keys hotkeys bindings"),
        ]),
    ]),
    ("About", "help-about-symbolic", &[
        ("Seek", &[
            row(concat!("Seek ", env!("CARGO_PKG_VERSION")), "A small browser for Linux, on WebKitGTK",
                Control::Button("What's New", |_, w| crate::news::show(&w.win)), "version update release"),
            row("Update by itself", "Once a day Seek asks GitHub for a newer version, without a word about you. It comes in the background, is used only if \
                 Seek's own key signed it, and starts the next time you open Seek", Control::Switch("updates"), "automatic automatically updates updating upgrade version new release"),
            now("Updates", |app| app.updates().status(), Control::Button("Check Now", |_, w| w.app.updates().look()), "automatic update upgrade newest version check now"),
            row("Made from", "Search by Office Commun (MIT), Brave's adblock-rust (MPL 2.0) and the EasyList and uBlock Origin filter lists",
                Control::Nothing, "licence license credits open source"),
        ]),
    ]),
];

fn minutes(n: i64) -> String {
    match n {
        0 => "Never".into(),
        n if n < 60 || n % 60 != 0 => format!("{n} min"),
        n => format!("{} hour{}", n / 60, if n > 60 { "s" } else { "" }),
    }
}

fn recent(n: i64) -> String {
    match n {
        0 => "All of them".into(),
        n if n < 1000 => format!("{n} MB"),
        n => format!("{} GB", n / 1000),
    }
}

fn smallest(n: i64) -> String {
    if n == 0 { "As the page has it".into() } else { format!("{n} px") }
}

fn percent(n: i64) -> String {
    format!("{n}%")
}

fn share(n: i64) -> String {
    if n == 0 { "No limit".into() } else { format!("{n}% · {:.1} GB", memory::allowed_mb(n as f64) / 1024.0) }
}

fn hours(n: i64) -> String {
    match n {
        0 => "Never".into(),
        24 => "A day".into(),
        168 => "A week".into(),
        720 => "A month".into(),
        n => format!("{n} hours"),
    }
}

fn days(n: i64) -> String {
    if n == 1 { "Every day".into() } else { format!("{n} days") }
}

fn default_app() -> Option<gio::AppInfo> {
    gio::AppInfo::all().into_iter().find(|a| a.id().is_some_and(|id| id == DESKTOP_ID))
}

fn default_detail(_: &Rc<App>) -> String {
    let now = gio::AppInfo::default_for_uri_scheme("https").and_then(|a| a.id());
    if now.is_some_and(|id| id == DESKTOP_ID) {
        "Seek opens links from other apps".into()
    } else if default_app().is_some() {
        "Links from other apps open in Seek".into()
    } else {
        "Install Seek first, with ./install.sh".into()
    }
}

fn make_default(page: &Rc<Settings>, w: &Rc<Window>) {
    let Some(app) = default_app() else { return w.toast("Seek isn't installed yet: run ./install.sh") };
    let kinds = ["x-scheme-handler/http", "x-scheme-handler/https", "text/html"];
    if let Err(e) = kinds.iter().try_for_each(|kind| app.set_as_default_for_type(kind)) {
        w.toast(&format!("Couldn't make Seek the default: {}", e.message()));
    }
    page.refresh();
}

fn remove_languages(page: &Rc<Settings>, w: &Rc<Window>) {
    let Some(app) = page.here.app() else { return };
    app.forget_languages();
    app.set("translate_always", json!([]));
    w.toast("Removed. No language is translated by itself any more");
}

fn choose_folder(page: &Rc<Settings>, w: &Rc<Window>) {
    folders_card::choose(w, "Save downloads in", &w.app.downloads_folder(), clone!(#[weak] page, move |path| page.set("downloads_folder", path.into())));
}

fn site_folders(app: &Rc<App>) -> String {
    let of = folders::rules(&app.settings.borrow().values);
    if of.is_empty() {
        return "Always save what comes from a site in a folder you choose".into();
    }
    let shown: Vec<_> = of.iter().take(2).map(|(host, folder)| format!("{} in {}", display(host), folders::short(folder))).collect();
    shown.join(", ") + &if of.len() > 2 { format!(", and {} more", of.len() - 2) } else { String::new() }
}

fn clear_history(_: &Rc<Settings>, w: &Rc<Window>) {
    let (app, profile) = (w.app.clone(), w.profile.get());
    sure(&w.win, &format!("Clear all history{}?", app.whose(w)), "Every page you've visited is forgotten. This can't be undone.", "Clear", move || app.clear_history(&profile));
}

fn clear_site_data(_: &Rc<Settings>, w: &Rc<Window>) {
    let (app, profile) = (w.app.clone(), w.profile.get());
    let text = "You'll be signed out of every site. This can't be undone.";
    sure(&w.win, &format!("Clear all cookies and site data{}?", app.whose(w)), text, "Clear", move || app.clear_site_data(&profile));
}

fn update_lists(_: &Rc<Settings>, w: &Rc<Window>) {
    let shield = w.app.shield.clone();
    glib::spawn_future_local(async move { shield.refresh().await });
    w.toast("Updating filter lists…");
}

fn part(name: &str) -> String {
    name.to_lowercase().chars().filter(|c| c.is_alphabetic()).collect()
}

struct Settings {
    here: Here,
    find: gtk::SearchEntry,
    chosen: gtk::Box,
    gliding: RefCell<Option<adw::Animation>>,
    /// The rail's buttons, and how many rows each has of what is looked for.
    buttons: Vec<(gtk::Button, gtk::Label)>,
    body: gtk::Box,
    scroller: gtk::ScrolledWindow,
    section: Cell<usize>,
    live: RefCell<Vec<(&'static Row, Line, Option<gtk::Widget>)>>, // on show now
    /// (its section, the row, every word it is found by)
    index: Vec<(usize, &'static Row)>,
    texts: Vec<String>,
}

/// (its name, its address)
pub fn sections() -> impl Iterator<Item = (&'static str, String)> {
    SECTIONS.iter().map(|s| (s.0, format!("seek://settings/{}", part(s.0))))
}

/// The settings meant by what is typed in the address field.
pub fn named(typed: &str) -> Vec<&'static str> {
    let rows: Vec<_> = SECTIONS.iter().flat_map(|s| s.2).flat_map(|g| g.1).collect();
    let names: Vec<_> = rows.iter().map(|r| (r.title.to_string(), settings_index::text_of(&[r.title, r.also]))).collect();
    settings_index::named(&names, typed, 2).into_iter().map(|i| rows[i].title).collect()
}

fn settings(here: &Here, section: usize, split: &gtk::Box) -> Rc<Settings> {
    Rc::new_cyclic(|page: &Weak<Settings>| {
        let rail = plate::vbox("plate-rail", 0);
        rail.set_width_request(196);
        let find = plate::hunt("Find a setting", clone!(#[strong] page, move || if let Some(page) = page.upgrade() { page.search() }));
        rail.append(&find);
        let chosen = gtk::Box::builder().valign(Align::Start).height_request(ROW).margin_top(section as i32 * (ROW + 2));
        let chosen = chosen.css_classes(["chosen"]).build();
        let names = plate::vbox("", 2);
        let buttons = SECTIONS.iter().enumerate().map(|(i, (name, icon, _))| {
            let (inside, count) = (gtk::Box::new(gtk::Orientation::Horizontal, 8), plate::label("", "count"));
            inside.append(&gtk::Image::from_icon_name(icon));
            inside.append(&gtk::Label::builder().label(*name).xalign(0.0).hexpand(true).build());
            inside.append(&count);
            let b = gtk::Button::builder().child(&inside).css_classes(["section"]).build();
            b.connect_clicked(clone!(#[strong] page, move |_| if let Some(page) = page.upgrade() { page.go(i) }));
            names.append(&b);
            (b, count)
        }).collect();
        let over = gtk::Overlay::builder().child(&chosen).build();
        over.add_overlay(&names);
        over.set_measure_overlay(&names, true);
        rail.append(&over);
        let body = plate::vbox("plate-column", 18);
        let scroller = plate::column(&body, 600);
        split.append(&rail);
        split.append(&scroller);
        let (mut index, mut texts) = (vec![], vec![]);
        for (i, (name, _, groups)) in SECTIONS.iter().enumerate() {
            for (group, row) in groups.iter().flat_map(|(group, rows)| rows.iter().map(move |r| (group, r))) {
                let detail = if let Detail::Is(text) = row.detail { text } else { "" };
                texts.push(settings_index::text_of(&[row.title, detail, row.also, name, group]));
                index.push((i, row));
            }
        }
        Settings {
            here: here.clone(),
            find,
            chosen,
            gliding: RefCell::default(),
            buttons,
            body,
            scroller,
            section: Cell::new(section),
            live: RefCell::default(),
            index,
            texts,
        }
    })
}

/// These rows alone, for another page: what keeps them, and their card.
pub fn some_rows(here: &Here, titles: &[&str]) -> (Rc<dyn std::any::Any>, gtk::Box) {
    let page = settings(here, 0, &gtk::Box::default());
    let all = || SECTIONS.iter().flat_map(|s| s.2).flat_map(|g| g.1);
    let card = page.group("", titles.iter().filter_map(|t| all().find(|r| r.title == *t)));
    page.refresh();
    (page, card)
}

pub fn make(here: Here) -> Page {
    let asked = here.url.rsplit('/').next().unwrap_or("").to_lowercase(); // seek://settings/privacy
    let section = SECTIONS.iter().position(|s| part(s.0) == asked).unwrap_or(0);
    let split = gtk::Box::builder().vexpand(true).build();
    let page = settings(&here, section, &split);
    split.connect_map(clone!(#[weak] page, move |_| if page.find.text().is_empty() { page.show_section(page.section.get()) } else { page.search() }));
    if let Some(app) = here.app() {
        let page = Rc::downgrade(&page);
        let own = page.clone();
        app.updates().watchers.add(move |_| own.upgrade().map(|p| if p.body.is_mapped() { p.refresh() }).is_some());
        app.shield.watchers.add(move |_| page.upgrade().map(|p| if p.body.is_mapped() { p.refresh() }).is_some());
    }
    let at = Rc::downgrade(&page);
    let spot = move || format!("seek://settings/{}", at.upgrade().map_or(String::new(), |p| part(SECTIONS[p.section.get()].0)));
    let (scroller, find) = (page.scroller.clone(), page.find.clone());
    Page::new(&here, page, &split, &scroller, &find).at(spot)
}

impl Settings {
    fn set(self: &Rc<Self>, key: &str, value: Value) {
        self.here.with(|w, _| w.app.set(key, value));
        self.refresh();
    }

    fn go(self: &Rc<Self>, i: usize) {
        self.find.set_text("");
        for (b, count) in &self.buttons {
            b.remove_css_class("none");
            count.set_label("");
        }
        let glide = self.chosen.is_visible() && i != self.section.get();
        self.chosen.set_visible(true);
        if let Some(was) = self.gliding.take() {
            was.pause();
        }
        let (from, to, chosen) = (self.chosen.margin_top(), i as i32 * (ROW + 2), self.chosen.clone());
        if glide {
            let step = clone!(#[weak] chosen, move |y: f64| chosen.set_margin_top(y.max(0.0).round() as i32));
            self.gliding.replace(motion::animate(&chosen, from.into(), to.into(), motion::GLIDE, step));
        } else {
            chosen.set_margin_top(to);
        }
        self.show_section(i);
    }

    // -- the rows ------------------------------------------------------------------

    fn clear(&self) {
        self.live.borrow_mut().clear();
        plate::empty(&self.body);
        self.scroller.vadjustment().set_value(0.0);
    }

    fn show_section(self: &Rc<Self>, i: usize) {
        self.section.set(i);
        self.clear();
        let (name, _, groups) = SECTIONS[i];
        self.body.append(&plate::label(name, "plate-heading"));
        for (group, rows) in groups {
            if rows[0].advanced {
                self.body.append(&self.fold(rows.iter()));
            } else {
                self.body.append(&self.group(group, rows.iter()));
            }
        }
        self.refresh();
    }

    fn group(self: &Rc<Self>, name: &str, rows: impl Iterator<Item = &'static Row>) -> gtk::Box {
        let (all, card) = (plate::vbox("", 6), plate::vbox("plate-card", 0));
        if !name.is_empty() {
            all.append(&plate::label(name, "plate-group"));
        }
        for row in rows {
            card.append(&self.line(row));
        }
        all.append(&card);
        all
    }

    fn fold(self: &Rc<Self>, rows: impl Iterator<Item = &'static Row>) -> gtk::Box {
        let shown = gtk::Revealer::builder().child(&self.group("", rows)).transition_type(gtk::RevealerTransitionType::SlideDown).build();
        let (arrow, inside) = (gtk::Image::from_icon_name("pan-end-symbolic"), gtk::Box::new(gtk::Orientation::Horizontal, 4));
        inside.append(&arrow);
        inside.append(&gtk::Label::new(Some("Advanced")));
        let b = gtk::Button::builder().child(&inside).halign(Align::Start).css_classes(["advanced"]).build();
        b.connect_clicked(clone!(#[weak] shown, move |_| {
            let on = !shown.reveals_child();
            shown.set_reveal_child(on);
            arrow.set_icon_name(Some(if on { "pan-down-symbolic" } else { "pan-end-symbolic" }));
        }));
        let all = plate::vbox("", 4);
        all.append(&b);
        all.append(&shown);
        all
    }

    fn line(self: &Rc<Self>, row: &'static Row) -> gtk::Box {
        let mut line = Line::new(row.title, " ");
        let control = self.control(row.control);
        if let Some(control) = &control {
            control.update_property(&[gtk::accessible::Property::Label(row.title)]);
            line = line.end(control);
        }
        let all = line.row.clone();
        self.live.borrow_mut().push((row, line, control));
        all
    }

    fn control(self: &Rc<Self>, control: Control) -> Option<gtk::Widget> {
        let app = self.here.app()?;
        let page = self;
        let kept = |key: &str| app.settings.borrow().values.get(key).cloned().unwrap_or_default();
        // One of the options; what is none of them is shown as "Custom" and kept.
        let choice = |key: &'static str, options: Options| {
            let now = kept(key).as_str().unwrap_or("").to_string();
            let at = options.iter().position(|o| o.0 == now);
            let mut words: Vec<_> = options.iter().map(|o| o.1).collect();
            if at.is_none() {
                words.push("Custom");
            }
            let act = clone!(#[weak] page, move |i: usize| page.set(key, options.get(i).map_or(now.as_str(), |o| o.0).into()));
            (words, at.unwrap_or(options.len()), act)
        };
        Some(match control {
            Control::Switch(key) => {
                plate::switch(kept(key) == json!(true), clone!(#[weak] page, move |on| page.set(key, on.into()))).upcast()
            }
            Control::Segments(key, options) => {
                let (words, at, act) = choice(key, options);
                plate::segmented(&words, at, act).upcast()
            }
            Control::List(key, options) => {
                let (words, at, act) = choice(key, options);
                plate::dropdown(&words, at, act).upcast()
            }
            Control::Steps(key, values, text) => {
                let (now, usual) = (kept(key).as_f64().unwrap_or(0.0) as i64, storage::defaults()[key].as_i64().unwrap_or(0));
                plate::steps(values, now, usual, text, clone!(#[weak] page, move |n| page.set(key, n.into()))).upcast()
            }
            Control::Button(text, act) => plate::pill(text, clone!(#[weak] page, move || page.here.with(|w, _| act(&page, w)))).upcast(),
            Control::Open(name) => {
                let here = self.here.clone();
                plate::pill("Open", move || here.soon(move |w, _| w.open_page(name))).upcast()
            }
            // "away" once the first was agreed to (calls.rs).
            Control::Calls => plate::switch(kept("calls") != json!("here"), clone!(#[weak] page, move |on| page.set("calls", if on { "ask" } else { "here" }.into()))).upcast(),
            Control::Nothing => return None,
        })
    }

    /// After any change: details that say how things are, and rows that depend on
    /// another.
    fn refresh(&self) {
        let Some(app) = self.here.app() else { return };
        for (row, line, control) in self.live.borrow().iter() {
            let without = row.needs.filter(|(key, _)| app.settings.borrow().values.get(*key) != Some(&json!(true)));
            line.detail.set_label(&match (without, row.detail) {
                (Some((_, reason)), _) => reason.into(),
                (None, Detail::Is(text)) => text.to_string(),
                (None, Detail::Now(text)) => text(&app),
            });
            if without.is_some() { line.row.add_css_class("dimmed") } else { line.row.remove_css_class("dimmed") }
            if let Some(control) = control {
                control.set_sensitive(without.is_none());
            }
        }
    }

    // -- finding one -------------------------------------------------------------------

    fn search(self: &Rc<Self>) {
        let text = self.find.text().trim().to_string();
        if text.is_empty() {
            if !self.chosen.is_visible() {
                self.go(self.section.get()); // else a section is on show already: the empty field says so too
            }
            return;
        }
        self.chosen.set_visible(false);
        self.clear();
        self.body.append(&plate::label("Settings", "plate-heading"));
        let found: Vec<_> = settings_index::find(&self.texts, &text).into_iter().map(|at| self.index[at]).collect();
        for (i, (b, count)) in self.buttons.iter().enumerate() {
            let rows: Vec<_> = found.iter().filter(|f| f.0 == i).map(|f| f.1).collect();
            count.set_label(&if rows.is_empty() { String::new() } else { rows.len().to_string() });
            if rows.is_empty() {
                b.add_css_class("none");
            } else {
                b.remove_css_class("none");
                self.body.append(&self.group(SECTIONS[i].0, rows.into_iter()));
            }
        }
        if found.is_empty() {
            self.body.append(&plate::label(&format!("No setting matches “{text}”"), "plate-nothing"));
        }
        self.refresh();
    }
}
