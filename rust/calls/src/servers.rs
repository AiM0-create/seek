//! The helpers a page names for its calls, so two homes reach each other: a STUN
//! server says which address this computer has on the outside (RFC 8489), and a TURN
//! server carries the call where no direct way is found (RFC 8656). Over UDP only.
//! Nothing is sent from here: `due` says what to send, and when to ask again.

use hmac::{Hmac, KeyInit, Mac};
use std::collections::HashMap;
use std::net::{IpAddr, Ipv4Addr, Ipv6Addr, SocketAddr};
use std::time::{Duration, Instant};

use crate::md5::md5;

const MAGIC: u32 = 0x2112_A442;
const MOST: usize = 6;
const TRIES: u32 = 6;
const FIRST_WAIT: Duration = Duration::from_millis(400);
const PERMITTED: Duration = Duration::from_secs(4 * 60); // the server forgets after five
const MOST_PEERS: usize = 64;
const LEAST_LIFE: u32 = 60;

const BIND: u16 = 0x001;
const ALLOCATE: u16 = 0x003;
const REFRESH: u16 = 0x004;
const PERMIT: u16 = 0x008;
const SEND: u16 = 0x016; // an indication
const DATA: u16 = 0x017;
const OK: u16 = 0x100;
const ERROR: u16 = 0x110;

const USERNAME: u16 = 0x0006;
const INTEGRITY: u16 = 0x0008;
const CODE: u16 = 0x0009;
const LIFETIME: u16 = 0x000D;
const PEER: u16 = 0x0012;
const BYTES: u16 = 0x0013;
const REALM: u16 = 0x0014;
const NONCE: u16 = 0x0015;
const RELAYED: u16 = 0x0016;
const TRANSPORT: u16 = 0x0019;
const MAPPED: u16 = 0x0020;

pub type Parcel = (SocketAddr, Vec<u8>);
type Id = [u8; 12];

#[derive(Clone)]
pub struct Login {
    pub user: String,
    pub password: String,
}

/// A way for the other side to reach this one.
#[derive(Debug, PartialEq)]
pub enum Way {
    Outside(SocketAddr),
    Relay(SocketAddr),
}

#[derive(Debug, PartialEq)]
pub enum Heard {
    /// Not from a server: the call's own.
    Other,
    Nothing,
    Ways(Vec<Way>),
    /// From `from` by way of the relay at `to`.
    Carried { from: SocketAddr, to: SocketAddr, data: Vec<u8> },
}

struct Asked {
    what: u16,
    id: Id,
    message: Vec<u8>,
    tries: u32,
    next: Instant,
}

struct Server {
    at: SocketAddr,
    login: Option<Login>,
    realm: Vec<u8>,
    nonce: Vec<u8>,
    key: Option<[u8; 16]>,
    asked: Vec<Asked>,
    relay: Option<SocketAddr>,
    refresh: Option<Instant>,
    permitted: HashMap<IpAddr, Instant>,
    settled: bool, // it has said what it can, or never will
}

#[derive(Default)]
pub struct Servers {
    all: Vec<Server>,
    /// The page's list has come: there are no more to wait for.
    pub named: bool,
    told: bool,
}

fn fresh() -> Id {
    let mut id = [0u8; 12];
    // No file is opened for it: this process can't.
    let got = unsafe { libc::getrandom(id.as_mut_ptr().cast(), id.len(), 0) };
    assert_eq!(got, id.len() as isize, "no random numbers");
    id
}

struct Message(Vec<u8>);

impl Message {
    fn new(kind: u16, id: &Id) -> Self {
        let mut m = Vec::with_capacity(128);
        m.extend(kind.to_be_bytes());
        m.extend([0, 0]);
        m.extend(MAGIC.to_be_bytes());
        m.extend(id);
        Self(m)
    }

    fn with(mut self, attribute: u16, value: &[u8]) -> Self {
        self.0.extend(attribute.to_be_bytes());
        self.0.extend((value.len() as u16).to_be_bytes());
        self.0.extend(value);
        while self.0.len() % 4 != 0 {
            self.0.push(0);
        }
        self.length(0);
        self
    }

    fn length(&mut self, more: usize) {
        let n = (self.0.len() - 20 + more) as u16;
        self.0[2..4].copy_from_slice(&n.to_be_bytes());
    }

    fn signed(mut self, key: &[u8]) -> Self {
        self.length(24); // counts the signature itself
        let sum = integrity(key, &self.0);
        self.with(INTEGRITY, &sum)
    }
}

fn integrity(key: &[u8], message: &[u8]) -> [u8; 20] {
    let mut mac = <Hmac<sha1::Sha1> as KeyInit>::new_from_slice(key).expect("any length is a key");
    mac.update(message);
    mac.finalize().into_bytes().into()
}

/// An address as these messages write it, and back.
fn mixed(at: SocketAddr, id: &Id) -> Vec<u8> {
    let magic = MAGIC.to_be_bytes();
    let port = (at.port() ^ (MAGIC >> 16) as u16).to_be_bytes();
    let mask = magic.iter().chain(id);
    let (kind, ip) = match at.ip() {
        IpAddr::V4(ip) => (1, ip.octets().to_vec()),
        IpAddr::V6(ip) => (2, ip.octets().to_vec()),
    };
    let mut out = vec![0, kind, port[0], port[1]];
    out.extend(ip.iter().zip(mask).map(|(a, b)| a ^ b));
    out
}

fn unmixed(v: &[u8], id: &Id) -> Option<SocketAddr> {
    let port = u16::from_be_bytes([*v.get(2)?, *v.get(3)?]) ^ (MAGIC >> 16) as u16;
    let plain: Vec<u8> = v[4..].iter().zip(MAGIC.to_be_bytes().iter().chain(id)).map(|(a, b)| a ^ b).collect();
    let ip = match (v[1], plain.len()) {
        (1, 4) => IpAddr::from(Ipv4Addr::from(<[u8; 4]>::try_from(plain).ok()?)),
        (2, 16) => IpAddr::from(Ipv6Addr::from(<[u8; 16]>::try_from(plain).ok()?)),
        _ => return None,
    };
    Some(SocketAddr::new(ip, port))
}

struct Said<'a> {
    kind: u16,
    id: Id,
    parts: Vec<(u16, &'a [u8])>,
}

impl<'a> Said<'a> {
    fn read(m: &'a [u8]) -> Option<Self> {
        if m.len() < 20 || m[0] & 0xC0 != 0 || m[4..8] != MAGIC.to_be_bytes() || usize::from(u16::from_be_bytes([m[2], m[3]])) != m.len() - 20 {
            return None;
        }
        let (mut parts, mut at) = (vec![], 20);
        while at + 4 <= m.len() {
            let n = usize::from(u16::from_be_bytes([m[at + 2], m[at + 3]]));
            parts.push((u16::from_be_bytes([m[at], m[at + 1]]), m.get(at + 4..at + 4 + n)?));
            at += 4 + n.div_ceil(4) * 4;
        }
        Some(Self { kind: u16::from_be_bytes([m[0], m[1]]), id: m[8..20].try_into().ok()?, parts })
    }

    fn part(&self, what: u16) -> Option<&'a [u8]> {
        self.parts.iter().find(|p| p.0 == what).map(|p| p.1)
    }

    fn address(&self, what: u16) -> Option<SocketAddr> {
        unmixed(self.part(what)?, &self.id)
    }

    fn life(&self) -> u32 {
        self.part(LIFETIME).and_then(|v| v.try_into().ok()).map_or(600, u32::from_be_bytes)
    }
}

impl Server {
    /// `parts` are made with the message's own number, which addresses are mixed with.
    fn ask(&mut self, what: u16, now: Instant, parts: impl FnOnce(&Id) -> Vec<(u16, Vec<u8>)>) {
        let id = fresh();
        let mut m = Message::new(what, &id);
        for (attribute, value) in parts(&id) {
            m = m.with(attribute, &value);
        }
        if let (Some(key), Some(login)) = (&self.key, &self.login) {
            m = m.with(USERNAME, login.user.as_bytes()).with(REALM, &self.realm).with(NONCE, &self.nonce).signed(key);
        }
        self.asked.push(Asked { what, id, message: m.0, tries: 0, next: now });
    }

    fn allocate(&mut self, now: Instant) {
        self.ask(ALLOCATE, now, |_| vec![(TRANSPORT, vec![17, 0, 0, 0])]); // UDP
    }

    fn permit(&mut self, peer: SocketAddr, now: Instant) {
        let before = self.permitted.get(&peer.ip());
        if before.is_some_and(|at| now.duration_since(*at) < PERMITTED) || before.is_none() && self.permitted.len() >= MOST_PEERS {
            return;
        }
        self.permitted.insert(peer.ip(), now);
        self.ask(PERMIT, now, |id| vec![(PEER, mixed(peer, id))]);
    }

    /// It wants a name and password, or its word for them has changed.
    fn logs_in(&mut self, said: &Said) -> bool {
        let code = said.part(CODE).and_then(|v| Some(u32::from(*v.get(2)? & 7) * 100 + u32::from(*v.get(3)?)));
        let (Some(login), Some(nonce)) = (&self.login, said.part(NONCE)) else { return false };
        if !(code == Some(438) || code == Some(401) && self.key.is_none()) {
            return false;
        }
        self.nonce = nonce.to_vec();
        if let Some(realm) = said.part(REALM) {
            self.realm = realm.to_vec();
        }
        self.key = Some(md5(&[login.user.as_bytes(), b":", &self.realm, b":", login.password.as_bytes()].concat()));
        true
    }

    fn answered(&mut self, said: &Said, now: Instant) -> Vec<Way> {
        let Some(i) = self.asked.iter().position(|a| a.id == said.id && (said.kind == a.what | OK || said.kind == a.what | ERROR)) else { return vec![] };
        let what = self.asked.remove(i).what;
        if said.kind & ERROR == ERROR {
            let again = self.logs_in(said);
            match what {
                ALLOCATE if again => self.allocate(now),
                REFRESH if again => self.ask(REFRESH, now, |_| vec![]),
                PERMIT => self.permitted.clear(), // asked again with the next parcel
                _ => self.settled = true,
            }
            return vec![];
        }
        let mut ways = vec![];
        if matches!(what, BIND | ALLOCATE) {
            self.settled = true;
            ways.extend(said.address(MAPPED).map(Way::Outside));
        }
        if what == ALLOCATE {
            self.relay = said.address(RELAYED);
            ways.extend(self.relay.map(Way::Relay));
        }
        if matches!(what, ALLOCATE | REFRESH) {
            self.refresh = Some(now + Duration::from_secs(u64::from(said.life().max(LEAST_LIFE) / 2)));
        }
        ways
    }
}

impl Servers {
    pub fn add(&mut self, at: SocketAddr, login: Option<Login>, now: Instant) {
        if self.all.len() >= MOST || self.all.iter().any(|s| s.at == at && s.login.is_some() == login.is_some()) {
            return;
        }
        let relays = login.is_some();
        let mut new = Server {
            at, login, realm: vec![], nonce: vec![], key: None, asked: vec![], relay: None, refresh: None, permitted: HashMap::new(), settled: false,
        };
        if relays { new.allocate(now) } else { new.ask(BIND, now, |_| vec![]) }
        self.all.push(new);
    }

    /// What to send now, and when to look again.
    pub fn due(&mut self, now: Instant) -> (Vec<Parcel>, Option<Instant>) {
        let (mut out, mut next) = (vec![], None::<Instant>);
        for s in &mut self.all {
            if s.refresh.is_some_and(|at| at <= now) {
                s.refresh = None;
                s.ask(REFRESH, now, |_| vec![]);
            }
            for a in &mut s.asked {
                if a.next <= now && a.tries < TRIES {
                    out.push((s.at, a.message.clone()));
                    a.next = now + FIRST_WAIT * 2u32.pow(a.tries.min(3));
                    a.tries += 1;
                }
            }
            if s.asked.iter().any(|a| a.tries >= TRIES && a.next <= now) {
                s.asked.retain(|a| a.tries < TRIES || a.next > now);
                s.settled = true; // it doesn't answer
            }
            next = s.asked.iter().map(|a| a.next).chain(s.refresh).chain(next).min();
        }
        (out, next)
    }

    /// True once: every server has said what it can.
    pub fn done(&mut self) -> bool {
        self.named && !self.told && self.all.iter().all(|s| s.settled) && {
            self.told = true;
            true
        }
    }

    pub fn heard(&mut self, from: SocketAddr, data: &[u8], now: Instant) -> Heard {
        let Some(s) = self.all.iter_mut().find(|s| s.at == from) else { return Heard::Other };
        let Some(said) = Said::read(data) else { return Heard::Other };
        if said.kind == DATA {
            return match (s.relay, said.address(PEER), said.part(BYTES)) {
                (Some(to), Some(from), Some(data)) if s.permitted.contains_key(&from.ip()) => Heard::Carried { from, to, data: data.to_vec() },
                _ => Heard::Nothing,
            };
        }
        // Two servers can be at one address: with a login and without.
        for s in self.all.iter_mut().filter(|s| s.at == from) {
            if s.asked.iter().any(|a| a.id == said.id) {
                return Heard::Ways(s.answered(&said, now));
            }
        }
        Heard::Other
    }

    /// What leaves by the relay at `by`, wrapped for its server; None: `by` is no relay.
    pub fn carry(&mut self, by: SocketAddr, to: SocketAddr, data: &[u8], now: Instant) -> Option<Parcel> {
        let s = self.all.iter_mut().find(|s| s.relay == Some(by))?;
        s.permit(to, now);
        let id = fresh();
        Some((s.at, Message::new(SEND, &id).with(PEER, &mixed(to, &id)).with(BYTES, data).0))
    }

    /// The relays are let go of.
    pub fn end(&mut self, now: Instant) -> Vec<Parcel> {
        let relays = self.all.iter_mut().filter(|s| s.relay.is_some());
        relays.filter_map(|s| {
            s.ask(REFRESH, now, |_| vec![(LIFETIME, vec![0; 4])]);
            s.asked.pop().map(|a| (s.at, a.message))
        }).collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn at(s: &str) -> SocketAddr {
        s.parse().unwrap()
    }

    /// RFC 5769, 2.4: a request signed with a name and password.
    #[test]
    fn signed_as_in_rfc_5769() {
        let id = [0x78, 0xad, 0x34, 0x33, 0xc6, 0xad, 0x72, 0xc0, 0x29, 0xda, 0x41, 0x2e];
        let user = "\u{30de}\u{30c8}\u{30ea}\u{30c3}\u{30af}\u{30b9}";
        let key = md5(format!("{user}:example.org:TheMatrIX").as_bytes());
        let m = Message::new(BIND, &id).with(USERNAME, user.as_bytes()).with(NONCE, b"f//499k954d6OL34oL9FSTvy64sA").with(REALM, b"example.org").signed(&key).0;
        let want = [0xf6, 0x70, 0x24, 0x65, 0x6d, 0xd6, 0x4a, 0x3e, 0x02, 0xb8, 0xe0, 0x71, 0x2e, 0x85, 0xc9, 0xa2, 0x8c, 0xa8, 0x96, 0x66];
        assert_eq!(m[m.len() - 20..], want);
        assert_eq!(Said::read(&m).unwrap().part(REALM), Some(&b"example.org"[..]));
    }

    #[test]
    fn addresses() {
        let id = fresh();
        for a in ["192.0.2.1:32853", "[2001:db8:1234:5678:11:2233:4455:6677]:32853"] {
            assert_eq!(unmixed(&mixed(at(a), &id), &id), Some(at(a)));
        }
        for odd in [&[][..], &[0, 1, 0], &[0, 1, 0, 0, 1], &[0, 3, 0, 0, 1, 2, 3, 4]] {
            assert!(unmixed(odd, &id).is_none());
        }
    }

    #[test]
    fn outside_and_silence() {
        let (mut s, now, server) = (Servers::default(), Instant::now(), at("198.51.100.1:3478"));
        s.add(server, None, now);
        s.add(at("198.51.100.2:3478"), None, now);
        s.named = true;
        let (sent, next) = s.due(now);
        assert!(sent.len() == 2 && next.is_some() && s.due(now).0.is_empty() && !s.done());
        let id: Id = sent[0].1[8..20].try_into().unwrap();
        let answer = Message::new(BIND | OK, &id).with(MAPPED, &mixed(at("203.0.113.9:4000"), &id)).0;
        assert_eq!(s.heard(at("192.0.2.77:3478"), &answer, now), Heard::Other, "only the server itself is believed");
        assert_eq!(s.heard(server, &Message::new(BIND | OK, &fresh()).0, now), Heard::Other, "and only about what was asked");
        assert_eq!(s.heard(server, &answer, now), Heard::Ways(vec![Way::Outside(at("203.0.113.9:4000"))]));
        // The other never answers: asked a few times, then it is settled.
        let (mut later, mut times) = (now, 1);
        for _ in 0..600 {
            later += Duration::from_millis(100);
            times += s.due(later).0.len();
        }
        assert!(times as u32 == TRIES && s.done() && !s.done(), "{times}");
    }

    #[test]
    fn rubbish() {
        let mut x = 7u32;
        for n in 0..3000usize {
            let mut m: Vec<u8> = (0..n % 90).map(|_| { x = x.wrapping_mul(1_103_515_245).wrapping_add(12345); (x >> 16) as u8 }).collect();
            if m.len() >= 20 {
                let len = (m.len() - 20) as u16;
                m[0] &= 0x3f;
                m[2..4].copy_from_slice(&len.to_be_bytes());
                m[4..8].copy_from_slice(&MAGIC.to_be_bytes());
            }
            if let Some(said) = Said::read(&m) {
                let _ = (said.address(PEER), said.life(), said.part(CODE));
            }
        }
    }
}
