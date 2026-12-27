//! Seek: a small, quiet web browser for Linux.

mod actions;
mod app;
mod ask;
mod bar;
mod column;
mod content;
mod downloads;
mod downloads_page;
mod ease;
mod engine;
mod field;
mod findbar;
mod folders_card;
mod held;
mod history_page;
mod memory_page;
mod menu;
mod motion;
mod page;
mod pages;
mod permissions;
mod plate;
mod settings;
mod settings_page;
mod shield;
mod shortcuts;
mod sitecard;
mod sleeper;
mod tab;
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
