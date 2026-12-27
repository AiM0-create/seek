//! Seek: a small, quiet web browser for Linux.

mod app;
mod bar;
mod column;
mod content;
mod engine;
mod field;
mod held;
mod motion;
mod page;
mod shield;
mod sleeper;
mod tab;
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
