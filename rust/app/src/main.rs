//! Seek: a small, quiet web browser for Linux.

mod actions;
mod app;
mod ask;
mod aside;
mod bar;
mod boards;
mod board_looks;
mod boards_page;
mod bookmarks_page;
mod calling;
mod calls;
mod collect;
mod column;
mod content;
mod context;
mod cookies;
mod covers;
mod dock;
mod dots;
mod downloads;
mod downloads_page;
#[cfg(feature = "drive")]
mod drive;
mod dusk;
mod ease;
mod early;
mod engine;
mod extras;
mod field;
mod findbar;
mod float;
mod folders_card;
mod folding;
mod glass;
mod grab;
mod group;
mod group_edit;
mod held;
mod history_page;
mod import_page;
mod keys;
mod little;
mod llm;
mod marks;
mod memory_page;
mod menu;
mod models_page;
mod motion;
mod news;
mod page;
mod pages;
mod passwords;
mod passwords_page;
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
mod skins;
mod sleeper;
mod slots;
mod spaces_page;
mod split;
mod switcher;
mod sync;
mod sync_page;
mod tab;
mod tabs;
mod timer;
mod translate;
mod update;
mod watchers;
mod weigh;
mod welcome;
mod window;

fn main() -> gtk::glib::ExitCode {
    let words: Vec<String> = std::env::args().skip(1).collect();
    if words.first().is_some_and(|w| w == "--compile-rules") {
        return shield::compile_rules(&words[1..]);
    }
    if words.first().is_some_and(|w| w == "--translate") {
        return translate::serve(&words[1..]);
    }
    if words.first().is_some_and(|w| w == "--version") {
        println!("Seek {}", update::version());
        return gtk::glib::ExitCode::SUCCESS;
    }
    update::hand_over(&words);
    early::start();
    app::run()
}
