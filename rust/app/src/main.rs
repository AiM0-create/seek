//! Seek: a small, quiet web browser for Linux.

mod app;
mod bar;
mod column;
mod engine;
mod field;
mod held;
mod tab;
mod window;

fn main() -> gtk::glib::ExitCode {
    // Until docs/parity.md is done, never the folders of the Seek in use.
    if std::env::var_os("SEEK_PROFILE").is_none() {
        std::env::set_var("SEEK_PROFILE", gtk::glib::user_data_dir().join("seek-rust"));
    }
    app::run()
}
