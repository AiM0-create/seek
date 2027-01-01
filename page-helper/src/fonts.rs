//! Fonts found at once. For every name a page's style asks for, WebKit's font code
//! (Skia) asks fontconfig for all that could stand in, two hundred names, and then finds
//! where the asked-for ones end by matching against each name in turn: up to 17 ms for
//! each name and weight, seconds on some pages, and again in each new process. It does
//! so only to see whether the font fontconfig chose has one of those names. fontconfig
//! marks them itself (they are "strong"), so here the choice is made first, and the copy
//! Skia makes for its search gets the one name that settles it. The font is the same.

use crate::Ptr;
use core::ffi::{c_char, c_int, c_long, c_void, CStr};
use core::mem::transmute;
use core::ptr::{null, null_mut};
use core::sync::atomic::{AtomicBool, AtomicPtr, Ordering::{Acquire, Relaxed, Release}};

type Get = unsafe extern "C" fn(Ptr, *const c_char, c_int, *mut [u64; 2], *mut c_int) -> c_int;
type Remove = unsafe extern "C" fn(Ptr, *const c_char, c_int) -> c_int;
type Copy = unsafe extern "C" fn(Ptr) -> Ptr;

extern "C" {
    fn dlopen(name: *const c_char, flags: c_int) -> Ptr;
    fn dlsym(lib: Ptr, name: *const c_char) -> Ptr;
    fn dlinfo(lib: Ptr, what: c_int, to: *mut c_void) -> c_int;
    fn mprotect(at: Ptr, size: usize, how: c_int) -> c_int;
    fn sysconf(name: c_int) -> c_long;
}

type Substitute = unsafe extern "C" fn(Ptr, Ptr, c_int) -> c_int;
type Match = unsafe extern "C" fn(Ptr, Ptr, *mut c_int) -> Ptr;
type Add = unsafe extern "C" fn(Ptr, *const c_char, *const c_char) -> c_int;
type Same = unsafe extern "C" fn(*const c_char, *const c_char) -> c_int;
type Free = unsafe extern "C" fn(Ptr);

/// fontconfig's own, by the order of NAMES. The first three are replaced.
const NAMES: [&CStr; 8] = [c"FcConfigSubstitute", c"FcPatternDuplicate", c"FcFontMatch", c"FcPatternGetWithBinding", c"FcPatternRemove",
    c"FcPatternAddString", c"FcStrCmpIgnoreCase", c"FcPatternDestroy"];
static OWN: [AtomicPtr<c_void>; 8] = [const { AtomicPtr::new(null_mut()) }; 8];

fn own(which: usize) -> Ptr {
    OWN[which].load(Relaxed)
}

const FAMILY: *const c_char = c"family".as_ptr();

/// What was asked for with a weight, in which setup; and the font found for it.
struct Asked {
    pattern: Ptr,
    setup: Ptr,
    found: Ptr,
}

static BUSY: AtomicBool = AtomicBool::new(false);
static mut ASKED: Asked = Asked { pattern: null_mut(), setup: null_mut(), found: null_mut() };

/// None while another thread is at it: then things go the long way.
unsafe fn with<T>(act: impl FnOnce(&mut Asked) -> T) -> Option<T> {
    if BUSY.swap(true, Acquire) {
        return None;
    }
    let said = act(&mut *&raw mut ASKED);
    BUSY.store(false, Release);
    Some(said)
}

fn forget(asked: &mut Asked) {
    if !asked.found.is_null() {
        unsafe { transmute::<Ptr, Free>(own(7))(asked.found) };
    }
    *asked = Asked { pattern: null_mut(), setup: null_mut(), found: null_mut() };
}

unsafe extern "C" fn substitute(setup: Ptr, pattern: Ptr, kind: c_int) -> c_int {
    let get: Get = transmute(own(3));
    let (mut value, mut binding) = ([0u64; 2], 0);
    // Without a weight it asks for a whole family, and looks for more than one font.
    let one = kind == 0 && get(pattern, c"weight".as_ptr(), 0, &mut value, &mut binding) == 0;
    with(|asked| {
        forget(asked);
        if one {
            (asked.pattern, asked.setup) = (pattern, setup);
        }
    });
    transmute::<Ptr, Substitute>(own(0))(setup, pattern, kind)
}

unsafe extern "C" fn copy(pattern: Ptr) -> Ptr {
    let (get, remove): (Get, Remove) = (transmute(own(3)), transmute(own(4)));
    let new = transmute::<Ptr, Copy>(own(1))(pattern);
    if new.is_null() {
        return new;
    }
    let (mut value, mut binding) = ([0u64; 2], 0);
    let (mut count, mut keep) = (0, 0);
    while get(new, FAMILY, count, &mut value, &mut binding) == 0 {
        count += 1;
        if binding != 0 {
            keep = count; // strong, or the same as what was asked for
        }
    }
    // With no strong name Skia leaves them all, so they all stay.
    if keep == 0 {
        return new;
    }
    while count > keep {
        count -= 1;
        remove(new, FAMILY, count);
    }
    let found = with(|asked| {
        if asked.pattern != pattern || !asked.found.is_null() {
            return null_mut();
        }
        let mut how = 0;
        asked.found = transmute::<Ptr, Match>(own(2))(asked.setup, pattern, &mut how);
        asked.found
    });
    let Some(found) = found.filter(|f| !f.is_null()) else { return new };
    // Its name among those asked for, or the first of them, which then isn't its.
    let same: Same = transmute(own(6));
    let mut settles: *const c_char = null();
    let mut i = 0;
    while settles.is_null() && get(found, FAMILY, i, &mut value, &mut binding) == 0 {
        let name = value[1] as *const c_char;
        let (mut k, mut other) = (0, [0u64; 2]);
        while settles.is_null() && get(new, FAMILY, k, &mut other, &mut binding) == 0 {
            if same(name, other[1] as *const c_char) == 0 {
                settles = name;
            }
            k += 1;
        }
        i += 1;
    }
    let left = if settles.is_null() { 1 } else { 0 };
    while remove(new, FAMILY, left) != 0 {}
    if !settles.is_null() {
        transmute::<Ptr, Add>(own(5))(new, FAMILY, settles);
    }
    new
}

unsafe extern "C" fn choose(setup: Ptr, pattern: Ptr, how: *mut c_int) -> Ptr {
    let found = with(|asked| {
        let found = if asked.pattern == pattern && asked.setup == setup { core::mem::replace(&mut asked.found, null_mut()) } else { null_mut() };
        forget(asked);
        found
    });
    match found.filter(|f| !f.is_null()) {
        Some(found) => {
            if !how.is_null() {
                *how = 0;
            }
            found
        }
        None => transmute::<Ptr, Match>(own(2))(setup, pattern, how),
    }
}

/// Puts these where WebKit's library has the addresses of fontconfig's own. If anything
/// isn't as expected, nothing is changed: fonts are found as before, only slower.
pub unsafe fn begin() {
    const NOW_IF_LOADED: c_int = 2 | 4;
    let (web, fonts) = (dlopen(c"libwebkitgtk-6.0.so.4".as_ptr(), NOW_IF_LOADED), dlopen(c"libfontconfig.so.1".as_ptr(), NOW_IF_LOADED));
    if web.is_null() || fonts.is_null() {
        return;
    }
    for (name, own) in NAMES.iter().zip(&OWN) {
        let at = dlsym(fonts, name.as_ptr());
        if at.is_null() {
            return;
        }
        own.store(at, Relaxed);
    }
    // struct link_map: where it is loaded, its name, its dynamic section
    let mut map: *const [usize; 3] = null();
    if dlinfo(web, 2, (&raw mut map).cast()) != 0 || map.is_null() {
        return;
    }
    let (base, mut entry) = ((*map)[0], (*map)[2] as *const [usize; 2]);
    let (mut strings, mut symbols, mut jumps, mut size) = (0, 0, 0, 0);
    while (*entry)[0] != 0 {
        match *entry {
            [5, at] => strings = at,
            [6, at] => symbols = at,
            [23, at] => jumps = at,
            [2, bytes] => size = bytes,
            _ => {}
        }
        entry = entry.add(1);
    }
    if base == 0 || strings < base || symbols < base || jumps < base {
        return;
    }
    let mut slots: [*mut Ptr; 3] = [null_mut(); 3];
    for i in 0..size / 24 {
        // where, what (the symbol in its upper half), and what to add
        let [place, what, _] = *(jumps as *const [usize; 3]).add(i);
        let symbol = (symbols + (what >> 32) * 24) as *const u32;
        let name = CStr::from_ptr((strings + *symbol as usize) as *const c_char);
        if let Some(n) = NAMES[..3].iter().position(|n| *n == name) {
            slots[n] = (base + place) as *mut Ptr;
        }
    }
    if (0..3).any(|n| slots[n].is_null() || *slots[n] != own(n)) {
        return;
    }
    let page = sysconf(30).max(4096) as usize;
    let new = [substitute as *const () as Ptr, copy as *const () as Ptr, choose as *const () as Ptr];
    for (slot, new) in slots.into_iter().zip(new) {
        let start = (slot as usize & !(page - 1)) as Ptr;
        if mprotect(start, page, 1 | 2) == 0 {
            *slot = new; // each does its part alone too
            mprotect(start, page, 1);
        }
    }
}
