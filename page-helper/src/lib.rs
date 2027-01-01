//! Loaded by WebKit into each page's process. Five things need to be in there:
//! - How much memory the process holds, said when Seek asks. WebKit doesn't
//!   tell which process is whose, so only the page itself can answer.
//! - The filter lists' scripts for this site, run before its own (scripts.rs).
//! - What they hide on every site, for what this page has (hides.rs).
//! - Finding fonts without a second of work (fonts.rs).
//! - Ending a process no page came to (unused).
//! A page's own scripts can't reach this.
//!
//! No std: it is in every page's process, and is 5 KB this way. What it calls
//! is WebKit's and GLib's, both already there.
#![no_std]

mod fonts;
mod hides;
mod scripts;

use core::ffi::{c_char, c_int, c_uint, c_ulong, c_void};
use core::ptr::null_mut;
use core::sync::atomic::{AtomicBool, AtomicU64, Ordering::Relaxed};

type Ptr = *mut c_void;

extern "C" {
    fn abort() -> !;
    fn _exit(code: c_int) -> !;
    fn open(path: *const c_char, flags: c_int, ...) -> c_int;
    fn read(fd: c_int, buf: *mut u8, n: usize) -> isize;
    fn close(fd: c_int) -> c_int;
    fn strcmp(a: *const c_char, b: *const c_char) -> c_int;
    fn g_dir_open(path: *const c_char, flags: c_uint, error: Ptr) -> Ptr;
    fn g_dir_read_name(dir: Ptr) -> *const c_char;
    fn g_dir_close(dir: Ptr);
    fn g_file_get_contents(path: *const c_char, text: *mut *mut c_char, length: Ptr, error: Ptr) -> c_int;
    fn g_strdup_printf(format: *const c_char, ...) -> *mut c_char;
    fn g_free(it: Ptr);
    fn g_random_int() -> u32;
    fn g_thread_new(name: *const c_char, f: extern "C" fn(Ptr) -> Ptr, data: Ptr) -> Ptr;
    fn g_thread_unref(thread: Ptr);
    fn g_idle_add(f: extern "C" fn(Ptr) -> c_int, data: Ptr) -> c_uint;
    fn g_object_ref(it: Ptr) -> Ptr;
    fn g_object_unref(it: Ptr);
    fn g_timeout_add_seconds(seconds: c_uint, f: extern "C" fn(Ptr) -> c_int, data: Ptr) -> c_uint;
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
        // 20 ms for a big page: not on the thread that draws it.
        g_thread_unref(g_thread_new(c"weigh".as_ptr(), weigh, g_object_ref(message)));
    }
    1
}

static HELD: AtomicU64 = AtomicU64::new(0);

extern "C" fn weigh(message: Ptr) -> Ptr {
    HELD.store(held(), Relaxed);
    unsafe { g_idle_add(answer, message) };
    null_mut()
}

extern "C" fn answer(message: Ptr) -> c_int {
    unsafe {
        let said = g_variant_new(c"(tt)".as_ptr(), WHICH.load(Relaxed), HELD.load(Relaxed));
        webkit_user_message_send_reply(message, webkit_user_message_new(NAME, said));
        g_object_unref(message);
    }
    0
}

/// How long a process waits for its first page.
const WAIT_S: c_uint = 20;
static USED: AtomicBool = AtomicBool::new(false);

/// The connections this process has, by their threads: one to Seek, and one to
/// the network once it is a page's or a site's background worker's.
unsafe fn connections() -> u32 {
    let mut count = 0;
    let threads = g_dir_open(c"/proc/self/task".as_ptr(), 0, null_mut());
    if threads.is_null() {
        return 0;
    }
    loop {
        let thread = g_dir_read_name(threads);
        if thread.is_null() {
            break;
        }
        let path = g_strdup_printf(c"/proc/self/task/%s/comm".as_ptr(), thread);
        let mut name = null_mut();
        if g_file_get_contents(path, &mut name, null_mut(), null_mut()) != 0 {
            count += (strcmp(name, c"ReceiveQueue\n".as_ptr()) == 0) as u32;
            g_free(name.cast());
        }
        g_free(path.cast());
    }
    g_dir_close(threads);
    count
}

/// WebKit 2.52 starts a spare process after each page that loads, and forgets
/// it: 8 MB stayed behind for every tab closed or put to sleep.
extern "C" fn unused(_data: Ptr) -> c_int {
    unsafe {
        if !USED.load(Relaxed) && connections() == 1 {
            _exit(0)
        }
    }
    0
}

extern "C" fn page_made(_extension: Ptr, page: Ptr, _data: Ptr) {
    USED.store(true, Relaxed);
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
    g_timeout_add_seconds(WAIT_S, unused, null_mut());
    fonts::begin();
    scripts::start(folder);
}
