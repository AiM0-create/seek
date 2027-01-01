//! What Seek and its pages hold, and giving memory back: glibc keeps what a big
//! job freed until it's asked.

use std::cell::Cell;
use std::collections::HashMap;
use std::fs;

const GREW_MB: f64 = 64.0; // worth asking for, since the last time

thread_local!(static LAST: Cell<Option<f64>> = const { Cell::new(None) });

/// The figure in KB on the line that starts with `name`, in MB.
fn figure(path: &str, name: &str) -> f64 {
    let text = fs::read_to_string(path).unwrap_or_default();
    let line = text.lines().find_map(|l| l.strip_prefix(name));
    line.and_then(|l| l.split_whitespace().next()?.parse::<f64>().ok()).unwrap_or(0.0) / 1024.0
}

/// All this computer has.
pub fn whole_mb() -> u64 {
    figure("/proc/meminfo", "MemTotal:") as u64
}

/// What this process really costs, its share of shared pages included.
pub fn pss_mb() -> f64 {
    figure("/proc/self/smaps_rollup", "Pss:")
}

/// The pages' processes, near or far below Seek's: the sandbox's own stand
/// between.
fn pages() -> Vec<u32> {
    let mut parent = HashMap::new();
    let mut some = vec![];
    for entry in fs::read_dir("/proc").into_iter().flatten().flatten() {
        let Some(pid) = entry.file_name().to_str().and_then(|n| n.parse::<u32>().ok()) else { continue };
        let Ok(stat) = fs::read_to_string(entry.path().join("stat")) else { continue };
        let Some((name, rest)) = stat.split_once('(').and_then(|s| s.1.rsplit_once(')')) else { continue };
        let Some(up) = rest.split_whitespace().nth(1).and_then(|p| p.parse().ok()) else { continue };
        parent.insert(pid, up);
        if name.starts_with("WebKitWebProc") {
            some.push(pid);
        }
    }
    let me = std::process::id();
    let ours = |pid: &u32| std::iter::successors(parent.get(pid), |up| parent.get(up)).take(64).any(|up| *up == me);
    some.retain(ours);
    some
}

/// What the pages' processes hold between them. Only what is theirs alone, a
/// little under what they cost: the exact figure takes the kernel far longer.
pub fn pages_mb() -> f64 {
    pages().iter().map(|p| figure(&format!("/proc/{p}/status"), "RssAnon:")).sum()
}

/// How much `percent` of this computer's memory is.
pub fn allowed_mb(percent: f64) -> f64 {
    let [pages, size] = [libc::_SC_PHYS_PAGES, libc::_SC_PAGE_SIZE].map(|what| unsafe { libc::sysconf(what) } as f64);
    pages * size / 1024.0 / 1024.0 * percent / 100.0
}

/// Hand freed memory back to the system now.
pub fn trim() {
    #[cfg(target_env = "gnu")]
    unsafe {
        libc::malloc_trim(0);
    }
    LAST.set(Some(pss_mb()));
}

/// trim(), when this process has grown by GREW_MB since it last looked.
pub fn trim_if_grown() {
    let now = pss_mb();
    match LAST.get() {
        Some(last) if now - last > GREW_MB => trim(),
        Some(last) if now >= last => {}
        _ => LAST.set(Some(now)),
    }
}

/// Pages come first: this process gets what time they leave.
pub fn step_back() {
    unsafe {
        libc::nice(10);
    }
}
