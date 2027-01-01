//! What the filter lists hide on every site, for the classes and ids this page
//! has. seek/hides.js watches for them in a world of its own, which the page's
//! scripts can't reach, and asks here; the answers are in hides.bin, which
//! seek-adblock writes (its hides.rs has the layout).

use crate::scripts::*;
use crate::Ptr;
use core::ffi::{c_char, c_uint, CStr};
use core::ptr::null_mut;
use core::sync::atomic::{AtomicPtr, Ordering::Relaxed};

extern "C" {
    fn webkit_script_world_new() -> Ptr;
    fn jsc_value_new_function(context: Ptr, name: *const c_char, f: extern "C" fn(*const c_char, Ptr) -> *mut c_char,
                              data: Ptr, free: Ptr, gives: usize, count: c_uint, ...) -> Ptr;
    fn jsc_context_set_value(context: Ptr, name: *const c_char, value: Ptr);
}

const STRING: usize = 16 << 2; // G_TYPE_STRING

static FILE: AtomicPtr<c_char> = AtomicPtr::new(null_mut());
static WORLD: AtomicPtr<core::ffi::c_void> = AtomicPtr::new(null_mut());

/// The text kept under the name these two make together.
fn find<'a>(file: &'a [u8], name: [&[u8]; 2]) -> Option<&'a [u8]> {
    let letters = || name.iter().flat_map(|n| n.iter());
    let hash = letters().fold(0x811c9dc5u32, |h, b| (h ^ *b as u32).wrapping_mul(0x01000193)) as usize;
    let count = number(file, 8)?;
    let (mut low, mut high) = (0, count);
    while low < high {
        let mid = low + (high - low) / 2;
        if number(file, 12 + mid * 20)? < hash { low = mid + 1 } else { high = mid }
    }
    while low < count {
        let at = 12 + low * 20;
        if number(file, at)? != hash {
            break;
        }
        if part(file, number(file, at + 4)?, number(file, at + 8)?)?.iter().eq(letters()) {
            return part(file, number(file, at + 12)?, number(file, at + 16)?);
        }
        low += 1;
    }
    None
}

fn table() -> Option<Mapped> {
    Mapped::new(&FILE).filter(|f| f.bytes().starts_with(b"SEEKHID1"))
}

/// Names, one on a line, to what is kept under them. The caller frees it.
extern "C" fn look(names: *const c_char, _data: Ptr) -> *mut c_char {
    unsafe {
        let out = g_string_sized_new(0);
        if let Some(file) = table().filter(|_| !names.is_null()) {
            for name in CStr::from_ptr(names).to_bytes().split(|b| *b == b'\n') {
                if let Some(text) = find(file.bytes(), [name, b""]).filter(|t| !t.is_empty()) {
                    g_string_append_len(out, text.as_ptr(), text.len() as isize);
                    g_string_append_len(out, b"\n".as_ptr(), 1);
                }
            }
        }
        g_string_free(out, 0)
    }
}

/// Whether the lists leave this site, or one it is under, alone.
fn off(file: &[u8], mut host: &[u8]) -> bool {
    loop {
        if find(file, [b"@", host]).is_some() {
            return true;
        }
        match host.iter().position(|b| *b == b'.') {
            Some(dot) => host = &host[dot + 1..],
            None => return false,
        }
    }
}

/// For a frame from `host`, in a page from `top`, in which nothing has run.
pub unsafe fn start(frame: Ptr, top: &[u8], host: &[u8]) {
    let Some(file) = table() else { return };
    let file = file.bytes();
    let Some(script) = find(file, [b"!", b""]).filter(|_| !off(file, top) && !off(file, host)) else { return };
    let mut world = WORLD.load(Relaxed);
    if world.is_null() {
        world = webkit_script_world_new();
        WORLD.store(world, Relaxed);
    }
    let context = webkit_frame_get_js_context_for_script_world(frame, world);
    let ask = jsc_value_new_function(context, c"look".as_ptr(), look, null_mut(), null_mut(), STRING, 1, STRING);
    jsc_context_set_value(context, c"look".as_ptr(), ask);
    g_object_unref(ask);
    // In brackets: a page that is opened again in the same window has it run again.
    let code = g_string_sized_new(script.len() + 8);
    for text in [b"{\n", script, b"}"] {
        g_string_append_len(code, text.as_ptr(), text.len() as isize);
    }
    let code = g_string_free(code, 0);
    let value = jsc_context_evaluate(context, code, -1);
    if !value.is_null() {
        g_object_unref(value);
    }
    jsc_context_clear_exception(context);
    g_free(code as Ptr);
    g_object_unref(context);
}

/// `file`: where hides.bin is.
pub fn ready(file: *mut c_char) {
    FILE.store(file, Relaxed);
}
