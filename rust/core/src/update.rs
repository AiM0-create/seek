//! Newer versions of Seek: what is said about one, whether it was signed with Seek's
//! own key, and which of those on this computer to start.
//!
//! One that came is a folder, `updates/<version>`, beside Seek's data. The Seek that
//! was installed stays as it is and is always what starts first: it hands over to the
//! newest that works. A new one that didn't get as far as its window isn't used again.

use p256::ecdsa::signature::Verifier;
use p256::ecdsa::{Signature, VerifyingKey};
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

const TRIES_GOOD: u32 = 3; // one that has worked before gets this many

#[derive(Clone, Debug, Deserialize, PartialEq)]
pub struct Package {
    pub name: String,
    pub size: u64,
    pub sha256: String,
}

/// What is signed: the version, and its package for each kind of processor.
#[derive(Clone, Debug, Deserialize, PartialEq)]
pub struct Release {
    pub version: String,
    pub packages: BTreeMap<String, Package>,
}

/// "1.2.3" as numbers; None for anything else, such as a path.
pub fn version(text: &str) -> Option<[u32; 3]> {
    let mut parts = text.split('.');
    let mut next = || parts.next().filter(|p| !p.is_empty() && p.len() < 7 && p.bytes().all(|b| b.is_ascii_digit()))?.parse().ok();
    let all = [next()?, next()?, next()?];
    parts.next().is_none().then_some(all)
}

pub fn newer(a: &str, than: &str) -> bool {
    matches!((version(a), version(than)), (Some(a), Some(b)) if a > b)
}

fn bytes(hex: &str) -> Option<Vec<u8>> {
    let hex = hex.trim();
    if hex.len() % 2 != 0 || !hex.is_ascii() {
        return None;
    }
    (0..hex.len()).step_by(2).map(|i| u8::from_str_radix(&hex[i..i + 2], 16).ok()).collect()
}

/// The release, if `signature` (DER, over SHA-256) was made with the key whose public half
/// this is (hex of the point). Nothing in it is read before.
pub fn signed(key: &str, said: &[u8], signature: &[u8]) -> Option<Release> {
    let key = VerifyingKey::from_sec1_bytes(&bytes(key)?).ok()?;
    key.verify(said, &Signature::from_der(signature).ok()?).ok()?;
    let release: Release = serde_json::from_slice(said).ok()?;
    version(&release.version)?;
    let plain = |p: &Package| !p.name.is_empty() && !p.name.starts_with('.') && p.name.bytes().all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b));
    release.packages.values().all(plain).then_some(release)
}

pub fn is_it(package: &Package, data: &[u8]) -> bool {
    data.len() as u64 == package.size && bytes(&package.sha256).is_some_and(|sum| sum == Sha256::digest(data).as_slice())
}

/// Those that came, the newest first.
fn all(updates: &Path) -> Vec<(String, PathBuf)> {
    let there = fs::read_dir(updates).into_iter().flatten().flatten();
    let mut all: Vec<_> = there.filter_map(|e| Some((e.file_name().into_string().ok()?, e.path()))).filter(|(v, _)| version(v).is_some()).collect();
    all.sort_by_key(|(v, _)| std::cmp::Reverse(version(v)));
    all
}

fn is_running(pid: u32) -> bool {
    Path::new("/proc").join(pid.to_string()).exists()
}

/// (who is starting it, how many starts in a row didn't get to a window)
fn trying(folder: &Path) -> Option<(u32, u32)> {
    let said = fs::read_to_string(folder.join("trying")).ok()?;
    let mut words = said.split_whitespace().map(|w| w.parse().ok());
    Some((words.next()??, words.next()??))
}

/// The one to hand over to: newer than `own`, and not known to fail. Noted as being
/// tried until `went_well`.
pub fn choose(updates: &Path, own: &str, pid: u32) -> Option<PathBuf> {
    for (_, folder) in all(updates).into_iter().filter(|(v, _)| newer(v, own)) {
        if folder.join("bad").exists() || !folder.join("seek").is_file() {
            continue;
        }
        let before = trying(&folder);
        if before.is_some_and(|(who, _)| who != pid && is_running(who)) {
            return Some(folder); // the one it is about will say
        }
        let failed = before.map_or(0, |(_, n)| n);
        if failed >= if folder.join("good").exists() { TRIES_GOOD } else { 1 } {
            doesnt_start(&folder);
            continue;
        }
        if fs::write(folder.join("trying"), format!("{pid} {}", failed + 1)).is_err() {
            continue; // it couldn't be told whether it works
        }
        return Some(folder);
    }
    None
}

pub fn doesnt_start(folder: &Path) {
    let _ = fs::write(folder.join("bad"), "");
    let _ = fs::remove_file(folder.join("trying"));
}

/// Its window is there. `seen`: it was, and not only a word to the Seek already open.
pub fn went_well(folder: &Path, seen: bool) {
    if seen {
        let _ = fs::write(folder.join("good"), "");
    }
    let _ = fs::remove_file(folder.join("trying"));
}

/// Those this one has come after.
pub fn clear_old(updates: &Path, own: &str) {
    for (_, folder) in all(updates).into_iter().filter(|(v, _)| !newer(v, own) && v != own) {
        let _ = fs::remove_dir_all(folder);
    }
}

/// Whether that version came already: Some(false) where it came and doesn't work here.
pub fn came(updates: &Path, version: &str) -> Option<bool> {
    let folder = updates.join(version);
    folder.is_dir().then(|| !folder.join("bad").exists())
}

#[cfg(test)]
mod tests {
    use super::*;

    // Made with openssl for this test; the private half was thrown away.
    const KEY: &str = include_str!("../tests/update-key.txt");
    const SAID: &[u8] = include_bytes!("../tests/update.json");
    const SIGNATURE: &[u8] = include_bytes!("../tests/update.json.sig");

    #[test]
    fn versions() {
        assert!(newer("0.3.10", "0.3.9") && newer("1.0.0", "0.99.99") && !newer("0.3.0", "0.3.0") && !newer("0.2.9", "0.3.0"));
        for odd in ["", "1.2", "1.2.3.4", "1.2.x", "../1.2.3", "1.2.-3", "1..3", "99999999999.0.0", "1.2.+3"] {
            assert!(version(odd).is_none(), "{odd}");
        }
    }

    #[test]
    fn only_what_was_signed() {
        let release = signed(KEY, SAID, SIGNATURE).expect("signed with openssl");
        assert_eq!(release.version, "9.9.9");
        let changed = String::from_utf8_lossy(SAID).replace("9.9.9", "9.9.8");
        assert!(signed(KEY, changed.as_bytes(), SIGNATURE).is_none());
        let mut bad = SIGNATURE.to_vec();
        *bad.last_mut().unwrap() ^= 1;
        assert!(signed(KEY, SAID, &bad).is_none() && signed(KEY, SAID, b"").is_none());
        // Another key: the curve's own base point.
        let other = "046b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c2964fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5";
        assert!(signed(other, SAID, SIGNATURE).is_none() && signed("", SAID, SIGNATURE).is_none());
        assert!(is_it(&release.packages["x86_64"], b"hello\n") && !is_it(&release.packages["x86_64"], b"hellO\n"));
    }

    #[test]
    fn falls_back() {
        let updates = std::env::temp_dir().join(format!("seek-update-{}", std::process::id()));
        let _ = fs::remove_dir_all(&updates);
        for v in ["0.2.0", "0.3.1", "0.3.2", "not one"] {
            fs::create_dir_all(updates.join(v)).unwrap();
            fs::write(updates.join(v).join("seek"), "").unwrap();
        }
        let (new, older, gone, me) = (updates.join("0.3.2"), updates.join("0.3.1"), 4_000_000_000, std::process::id());
        // Starting: another start meanwhile goes with it. It ended without a window: never again.
        assert_eq!(choose(&updates, "0.3.0", me), Some(new.clone()));
        assert_eq!(choose(&updates, "0.3.0", gone), Some(new.clone()));
        fs::write(new.join("trying"), format!("{gone} 1")).unwrap();
        assert_eq!(choose(&updates, "0.3.0", me), Some(older.clone()));
        assert_eq!(came(&updates, "0.3.2"), Some(false));
        // One that has worked gets more tries, and a window wipes them out.
        went_well(&older, true);
        for _ in 0..TRIES_GOOD {
            assert_eq!(choose(&updates, "0.3.0", gone), Some(older.clone()));
        }
        assert_eq!(choose(&updates, "0.3.0", gone), None);
        // Nothing older than itself, and those go.
        assert_eq!(choose(&updates, "0.4.0", me), None);
        clear_old(&updates, "0.3.1");
        assert!(!updates.join("0.2.0").exists() && older.exists() && new.exists());
        fs::remove_dir_all(&updates).unwrap();
    }
}
