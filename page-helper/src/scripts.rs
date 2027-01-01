//! Runs what the filter lists ask for on this site before its first script.
//! Two files in the ad blocker's folder say what: pages.bin, which seek-adblock
//! writes (its scripts.rs has the layout), and off, the sites blocking is off
//! for ("*": all). Both are opened for each page and let go again, so nothing
//! stays in memory and what Seek puts there next is what the next page gets.

use crate::{g_signal_connect_data, hides, Ptr};
use core::ffi::{c_char, c_int, c_void, CStr};
use core::ptr::{null, null_mut};
use core::sync::atomic::{AtomicPtr, Ordering::Relaxed};

extern "C" {
    fn g_variant_get_string(v: Ptr, length: *mut usize) -> *const c_char;
    fn g_variant_get_type_string(v: Ptr) -> *const c_char;
    pub fn g_build_filename(first: *const c_char, ...) -> *mut c_char;
    pub fn g_free(p: Ptr);
    pub fn g_object_unref(p: Ptr);
    fn g_mapped_file_new(path: *const c_char, writable: c_int, error: Ptr) -> Ptr;
    fn g_mapped_file_get_contents(f: Ptr) -> *const u8;
    fn g_mapped_file_get_length(f: Ptr) -> usize;
    fn g_mapped_file_unref(f: Ptr);
    pub fn g_string_sized_new(size: usize) -> Ptr;
    pub fn g_string_append_len(s: Ptr, text: *const u8, length: isize) -> Ptr;
    pub fn g_string_free(s: Ptr, whole: c_int) -> *mut c_char;
    fn webkit_script_world_get_default() -> Ptr;
    fn webkit_web_page_get_uri(page: Ptr) -> *const c_char;
    fn webkit_frame_get_uri(frame: Ptr) -> *const c_char;
    pub fn webkit_frame_get_js_context_for_script_world(frame: Ptr, world: Ptr) -> Ptr;
    pub fn jsc_context_evaluate(context: Ptr, code: *const c_char, length: isize) -> Ptr;
    pub fn jsc_context_clear_exception(context: Ptr);
    fn jsc_value_to_string(value: Ptr) -> *mut c_char;
}

const NOT: u32 = 1 << 31;
const OFF: u32 = u32::MAX;
const MOST: usize = 256; // scripts on one page
/// What comes before a country's ending: `a.*` is a.co.uk too.
const SECOND: [&[u8]; 9] = [b"com", b"co", b"net", b"org", b"gov", b"edu", b"ac", b"ne", b"or"];

static PAGES: AtomicPtr<c_char> = AtomicPtr::new(null_mut());
static OFF_FOR: AtomicPtr<c_char> = AtomicPtr::new(null_mut());

pub struct Mapped(Ptr);

impl Mapped {
    pub fn new(path: &AtomicPtr<c_char>) -> Option<Mapped> {
        let path = path.load(Relaxed);
        if path.is_null() {
            return None;
        }
        let f = unsafe { g_mapped_file_new(path, 0, null_mut()) };
        if f.is_null() { None } else { Some(Mapped(f)) }
    }

    pub fn bytes(&self) -> &[u8] {
        unsafe {
            let at = g_mapped_file_get_contents(self.0);
            if at.is_null() { &[] } else { core::slice::from_raw_parts(at, g_mapped_file_get_length(self.0)) }
        }
    }
}

impl Drop for Mapped {
    fn drop(&mut self) {
        unsafe { g_mapped_file_unref(self.0) }
    }
}

/// The host in an http(s) address.
fn host(address: &[u8]) -> Option<&[u8]> {
    let rest = address.strip_prefix(b"https://").or_else(|| address.strip_prefix(b"http://"))?;
    let rest = rest.split(|b| matches!(b, b'/' | b'?' | b'#')).next()?;
    let rest = rest.rsplit(|b| *b == b'@').next()?;
    let h = rest.split(|b| *b == b':').next()?;
    (!h.is_empty()).then_some(h)
}

fn under(host: &[u8], parent: &[u8]) -> bool {
    host.strip_suffix(parent).is_some_and(|h| h.is_empty() || h.ends_with(b"."))
}

fn off(sites: &[u8], page: &[u8]) -> bool {
    sites.split(|b| *b == b'\n').any(|s| !s.is_empty() && (s == b"*" || under(page, s)))
}

pub fn number(file: &[u8], at: usize) -> Option<usize> {
    let b = file.get(at..at.checked_add(4)?)?;
    Some(u32::from_le_bytes([b[0], b[1], b[2], b[3]]) as usize)
}

pub fn part(file: &[u8], at: usize, length: usize) -> Option<&[u8]> {
    file.get(at..at.checked_add(length)?)
}

/// The scripts one page gets.
struct Found {
    rules: [u32; MOST],
    count: usize,
    none: bool,
}

impl Found {
    fn add(&mut self, rule: u32) {
        if rule == OFF {
            self.none = true;
        } else if self.count < MOST && !self.rules[..self.count].contains(&rule) {
            self.rules[self.count] = rule;
            self.count += 1;
        }
    }

    /// The rules of the site whose name is these three put together.
    fn look(&mut self, file: &[u8], name: [&[u8]; 3]) -> Option<()> {
        let (mut low, mut high) = (0, number(file, 8)?);
        while low < high {
            let mid = low + (high - low) / 2;
            let at = 24 + mid * 16;
            let there = part(file, number(file, at)?, number(file, at + 4)?)?;
            match there.iter().cmp(name.iter().flat_map(|n| n.iter())) {
                core::cmp::Ordering::Less => low = mid + 1,
                core::cmp::Ordering::Greater => high = mid,
                core::cmp::Ordering::Equal => {
                    let (from, many) = (number(file, at + 8)?, number(file, at + 12)?);
                    for i in 0..many {
                        self.add(number(file, from + i * 4)? as u32);
                    }
                    return Some(());
                }
            }
        }
        Some(())
    }

    /// Every name that takes in this host: a.b.com, b.com, com, and a.b.*, b.*
    fn all(&mut self, file: &[u8], within: &[u8], host: &[u8]) {
        let mut ends = [host.len(); 2];
        if let Some(dot) = host.iter().rposition(|b| *b == b'.') {
            ends[0] = dot;
            if let Some(second) = host[..dot].iter().rposition(|b| *b == b'.') {
                if SECOND.contains(&&host[second + 1..dot]) {
                    ends[1] = second;
                }
            }
        }
        let mut from = 0;
        loop {
            self.look(file, [within, &host[from..], b""]);
            for end in ends {
                if end < host.len() && from < end {
                    self.look(file, [within, &host[from..end], b".*"]);
                }
            }
            match host[from..].iter().position(|b| *b == b'.') {
                Some(dot) => from += dot + 1,
                None => return,
            }
        }
    }

    fn runs(&self) -> impl Iterator<Item = u32> + '_ {
        let all = &self.rules[..self.count];
        all.iter().copied().filter(move |r| !self.none && r & NOT == 0 && !all.contains(&(r | NOT)))
    }
}

/// The code for a page at `page` in a frame at `frame`, or None.
fn code(file: &[u8], page: &[u8], frame: &[u8]) -> Option<Ptr> {
    if part(file, 0, 8)? != b"SEEKJS1\n" {
        return None;
    }
    let mut found = Found { rules: [0; MOST], count: 0, none: false };
    found.all(file, b"", frame);
    found.all(file, b">>", page);
    found.runs().next()?;
    let script = part(file, number(file, 16)?, number(file, 20)?)?;
    let calls = 24 + number(file, 8)? * 16;
    unsafe {
        let out = g_string_sized_new(script.len() + 1024);
        let add = |text: &[u8]| { g_string_append_len(out, text.as_ptr(), text.len() as isize); };
        add(b"(()=>{");
        add(script);
        for rule in found.runs() {
            let at = calls + rule as usize * 8;
            if let Some(call) = number(file, at).zip(number(file, at + 4)).and_then(|(a, l)| part(file, a, l)) {
                add(call);
            }
        }
        add(b"})()");
        Some(out)
    }
}

unsafe fn text<'a>(s: *const c_char) -> &'a [u8] {
    if s.is_null() { b"" } else { CStr::from_ptr(s).to_bytes() }
}

/// A frame's window is new and nothing has run in it.
extern "C" fn cleared(world: Ptr, page: Ptr, frame: Ptr, _data: Ptr) {
    unsafe {
        let Some(top) = host(text(webkit_web_page_get_uri(page))) else { return };
        if Mapped::new(&OFF_FOR).is_some_and(|f| off(f.bytes(), top)) {
            return;
        }
        let address = text(webkit_frame_get_uri(frame));
        if let Some(from) = host(address) {
            hides::start(frame, top, from);
        }
        let Some(file) = Mapped::new(&PAGES) else { return };
        let mut context: Ptr = null_mut();
        let mut origin: *mut c_char = null_mut();
        let from = if address.starts_with(b"about:") || address.is_empty() {
            // Written by another page: it is that one's.
            context = webkit_frame_get_js_context_for_script_world(frame, world);
            let value = jsc_context_evaluate(context, c"self.origin".as_ptr(), -1);
            if !value.is_null() {
                origin = jsc_value_to_string(value);
                g_object_unref(value);
            }
            host(text(origin))
        } else {
            host(address)
        };
        if let Some(code) = from.and_then(|from| code(file.bytes(), top, from)) {
            if context.is_null() {
                context = webkit_frame_get_js_context_for_script_world(frame, world);
            }
            let code = g_string_free(code, 0);
            let value = jsc_context_evaluate(context, code, -1);
            if !value.is_null() {
                g_object_unref(value);
            }
            jsc_context_clear_exception(context);
            g_free(code as Ptr);
        }
        g_free(origin as Ptr);
        if !context.is_null() {
            g_object_unref(context);
        }
    }
}

pub unsafe fn start(folder: Ptr) {
    if folder.is_null() || *g_variant_get_type_string(folder) != b's' as c_char {
        return;
    }
    let folder = g_variant_get_string(folder, null_mut());
    let end: *const c_char = null();
    PAGES.store(g_build_filename(folder, c"pages.bin".as_ptr(), end), Relaxed);
    OFF_FOR.store(g_build_filename(folder, c"off".as_ptr(), end), Relaxed);
    hides::ready(g_build_filename(folder, c"hides.bin".as_ptr(), end));
    g_signal_connect_data(webkit_script_world_get_default(), c"window-object-cleared".as_ptr(),
                          cleared as *const c_void, null_mut(), null_mut(), 0);
}
