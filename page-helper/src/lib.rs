//! Loaded by WebKit into each page's process. Two things need to be in there:
//! - How much memory the process holds, said when Seek asks. WebKit doesn't
//!   tell which process is whose, so only the page itself can answer.
//! - The filter lists' scripts for this site, run before its own (scripts.rs).
//! A page's own scripts can't reach this.
//!
//! No std: it is in every page's process, and is 5 KB this way. What it calls
//! is WebKit's and GLib's, both already there.
#![no_std]

mod scripts;

use core::ffi::{c_char, c_int, c_ulong, c_void};
use core::ptr::null_mut;
use core::sync::atomic::{AtomicU64, Ordering::Relaxed};

type Ptr = *mut c_void;

extern "C" {
    fn abort() -> !;
    fn open(path: *const c_char, flags: c_int, ...) -> c_int;
    fn read(fd: c_int, buf: *mut u8, n: usize) -> isize;
    fn close(fd: c_int) -> c_int;
    fn strcmp(a: *const c_char, b: *const c_char) -> c_int;
    fn g_random_int() -> u32;
    fn g_variant_new(format: *const c_char, ...) -> Ptr;
    fn g_signal_connect_data(on: Ptr, signal: *const c_char, f: *const c_void, data: Ptr, free: Ptr, flags: c_int) -> c_ulong;
    fn webkit_user_message_new(name: *const c_char, parameters: Ptr) -> Ptr;
    fn webkit_user_message_get_name(message: Ptr) -> *const c_char;
    fn webkit_user_message_send_reply(message: Ptr, reply: Ptr);
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    unsafe { abort() }
}

const NAME: *const c_char = c"seek-memory".as_ptr();
const CLOEXEC: c_int = 0o2000000;

/// Which process this is: in WebKit's sandbox every page thinks it is number 2.
static WHICH: AtomicU64 = AtomicU64::new(0);

/// This process's share of memory in KB ("Pss:"), or 0.
fn held() -> u64 {
    let mut buf = [0u8; 1024];
    let n = unsafe {
        let fd = open(c"/proc/self/smaps_rollup".as_ptr(), CLOEXEC);
        if fd < 0 {
            return 0;
        }
        let n = read(fd, buf.as_mut_ptr(), buf.len());
        close(fd);
        n
    };
    let text = buf.get(..n.max(0) as usize).unwrap_or(&[]);
    for line in text.split(|b| *b == b'\n') {
        if let Some(rest) = line.strip_prefix(b"Pss:") {
            return rest.iter().filter(|b| b.is_ascii_digit())
                .fold(0u64, |sum, b| sum.wrapping_mul(10).wrapping_add((*b - b'0') as u64));
        }
    }
    0
}

extern "C" fn asked(_page: Ptr, message: Ptr, _data: Ptr) -> c_int {
    unsafe {
        if strcmp(webkit_user_message_get_name(message), NAME) != 0 {
            return 0;
        }
        let answer = g_variant_new(c"(tt)".as_ptr(), WHICH.load(Relaxed), held());
        webkit_user_message_send_reply(message, webkit_user_message_new(NAME, answer));
    }
    1
}

extern "C" fn page_made(_extension: Ptr, page: Ptr, _data: Ptr) {
    unsafe {
        g_signal_connect_data(page, c"user-message-received".as_ptr(), asked as *const c_void, null_mut(), null_mut(), 0);
    }
}

/// # Safety
/// WebKit calls it, once, with its extension object and the folder the ad
/// blocker keeps its scripts in.
#[no_mangle]
pub unsafe extern "C" fn webkit_web_process_extension_initialize_with_user_data(extension: Ptr, folder: Ptr) {
    WHICH.store((g_random_int() as u64) << 32 | g_random_int() as u64, Relaxed);
    g_signal_connect_data(extension, c"page-created".as_ptr(), page_made as *const c_void, null_mut(), null_mut(), 0);
    scripts::start(folder);
}
