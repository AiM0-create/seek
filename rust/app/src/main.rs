//! Seek: a small, quiet web browser for Linux.

mod actions;
mod app;
mod ask;
mod aside;
mod bar;
mod column;
mod content;
mod context;
mod cookies;
mod covers;
mod dock;
mod dots;
mod downloads;
mod downloads_page;
mod dusk;
mod ease;
mod engine;
mod extras;
mod field;
mod findbar;
mod float;
mod folders_card;
mod folding;
mod glass;
mod group;
mod group_edit;
mod held;
mod history_page;
mod keys;
mod little;
mod marks;
mod memory_page;
mod menu;
mod motion;
mod page;
mod pages;
mod peek;
mod permissions;
mod pictures;
mod pin;
mod plate;
mod preview;
mod profile;
mod rows;
mod settings;
mod settings_page;
mod shield;
mod shortcuts;
mod signin;
mod sitecard;
mod sleeper;
mod slots;
mod spaces_page;
mod split;
mod switcher;
mod tab;
mod tabs;
mod timer;
mod watchers;
mod weigh;
mod window;

fn main() -> gtk::glib::ExitCode {
    let words: Vec<String> = std::env::args().skip(1).collect();
    if words.first().is_some_and(|w| w == "--compile-rules") {
        return shield::compile_rules(&words[1..]);
    }
    // Until docs/parity.md is done, never the folders of the Seek in use.
    if std::env::var_os("SEEK_PROFILE").is_none() {
        std::env::set_var("SEEK_PROFILE", gtk::glib::user_data_dir().join("seek-rust"));
    }
    app::run()
}
