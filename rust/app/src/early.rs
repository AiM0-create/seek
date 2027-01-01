//! What has to be so before GTK starts.
//!
//! Only the graphics driver for the GPU the desktop is on is opened. The others are
//! never drawn with, and cost memory for as long as Seek runs: 45 MB where NVIDIA, AMD
//! and software drivers are installed. The same goes for EGL, which WebKit uses, where
//! Mesa draws (11 MB). And malloc keeps to two arenas instead of eight a core, since
//! each keeps what it once held (9 MB).

use std::cell::RefCell;
use std::path::Path;

const NVIDIA: &str = "0x10de";
const DRIVERS: [(&str, &str); 3] = [("0x1002", "*radeon*"), ("0x8086", "*intel*"), (NVIDIA, "*nvidia*,*nouveau*")]; // by PCI vendor
const MESA_EGL: &str = "/usr/share/glvnd/egl_vendor.d/50_mesa.json";
const CHOSEN_BY_SOMEBODY: [&str; 7] = ["VK_LOADER_", "VK_DRIVER_", "VK_ICD_", "DRI_PRIME", "MESA_VK_", "__NV_", "__EGL_"];

thread_local!(static CHOSEN: RefCell<Vec<&'static str>> = const { RefCell::new(vec![]) });

/// Before anything else runs: no thread reads the environment yet.
pub fn start() {
    #[cfg(target_env = "gnu")]
    unsafe {
        libc::mallopt(libc::M_ARENA_MAX, 2);
    }
    one_driver(Path::new("/sys/class/drm"));
    // NVIDIA's VP8 decoder (in gstreamer1.0-plugins-bad) fails in a page's sandbox, and
    // WebKit prefers it: a call had sound and no picture.
    let ranks = std::env::var("GST_PLUGIN_FEATURE_RANK").map_or(String::new(), |r| r + ",");
    std::env::set_var("GST_PLUGIN_FEATURE_RANK", ranks + "nvvp8dec:NONE");
}

/// Once a window is there: GTK has its driver, and what Seek starts chooses its own.
pub fn shown() {
    for name in CHOSEN.take() {
        std::env::remove_var(name);
    }
}

/// Have the Vulkan loader open only the driver of the GPU the desktop started on.
/// Without that driver GTK draws with OpenGL, as it would have rather than with the
/// software one. Left alone when somebody chose.
fn one_driver(gpus: &Path) {
    let somebody = std::env::vars_os().any(|(k, _)| CHOSEN_BY_SOMEBODY.iter().any(|c| k.to_string_lossy().starts_with(c)));
    if somebody || std::env::var_os("WAYLAND_DISPLAY").is_none() {
        return;
    }
    let read = |card: &Path, what: &str| std::fs::read_to_string(card.join(what)).unwrap_or_default().trim().to_string();
    let mut cards: Vec<_> = std::fs::read_dir(gpus).into_iter().flatten().flatten().map(|e| e.path().join("device")).collect();
    cards.sort();
    let Some(card) = cards.into_iter().find(|c| read(c, "boot_vga") == "1") else { return };
    let vendor = read(&card, "vendor");
    let Some((_, driver)) = DRIVERS.iter().find(|d| d.0 == vendor) else { return };
    let choose = |name: &'static str, value: &str| {
        std::env::set_var(name, value);
        CHOSEN.with_borrow_mut(|all| all.push(name));
    };
    choose("VK_LOADER_DRIVERS_SELECT", driver);
    if vendor != NVIDIA && Path::new(MESA_EGL).exists() {
        choose("__EGL_VENDOR_LIBRARY_FILENAMES", MESA_EGL);
    }
}
