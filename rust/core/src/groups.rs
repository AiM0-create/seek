//! Groups: named runs of tabs in the column, under a heading that folds.
//! A group of pinned tabs is called a folder.

use serde_json::{json, Map, Value};
use std::collections::HashMap;

pub const MOST: usize = 40; // letters in a name
pub const COLOURS: i64 = 6;

/// The groups of a stored row, by id. What isn't one is dropped.
pub fn parse(value: Option<&Value>) -> Map<String, Value> {
    let mut out = Map::new();
    for g in value.and_then(Value::as_array).into_iter().flatten() {
        let Some(id) = g.get("id").and_then(Value::as_str).filter(|i| !i.is_empty()) else { continue };
        let name = g.get("name").and_then(Value::as_str).filter(|n| !n.trim().is_empty()).unwrap_or("Group");
        let colour = g.get("colour").and_then(Value::as_i64).filter(|c| (0..COLOURS).contains(c)).unwrap_or(0);
        let on = |key| g.get(key) == Some(&Value::Bool(true));
        out.insert(
            id.into(),
            json!({"id": id, "name": name.chars().take(MOST).collect::<String>(), "colour": colour,
                   "pinned": on("pinned"), "collapsed": on("collapsed")}),
        );
    }
    out
}

// -- moving a tab: each gives the row's new order. The two of a split go as one. --

/// A tab in its row, as the moves see it.
#[derive(Clone, Debug)]
pub struct Seat {
    pub id: u64,
    pub pinned: bool,
    pub group: Option<String>,
    /// Itself, or the two of its split in their order.
    pub both: Vec<u64>,
}

type Row = Vec<Seat>;

fn seat<'a>(tabs: &'a [Seat], id: u64) -> Option<&'a Seat> {
    tabs.iter().find(|t| t.id == id)
}

fn pick(tabs: &[Seat], ids: &[u64]) -> Row {
    ids.iter().filter_map(|i| seat(tabs, *i)).cloned().collect()
}

fn without(tabs: &[Seat], ids: &[u64]) -> Row {
    tabs.iter().filter(|t| !ids.contains(&t.id)).cloned().collect()
}

fn joined(rest: &[Seat], at: usize, moving: Row) -> Row {
    [&rest[..at], &moving, &rest[at..]].concat()
}

/// The groups of these tabs, in their order.
pub fn of(tabs: &[Seat]) -> Vec<String> {
    let mut out: Vec<String> = vec![];
    for g in tabs.iter().filter_map(|t| t.group.as_ref()) {
        if !out.contains(g) {
            out.push(g.clone());
        }
    }
    out
}

/// [(the site, its group or None, the loose tabs that go in it)]: two or more
/// loose tabs of one site, or any of a site that has its group. `site`: a
/// tab's site, or None for one that stays out; `named`: a group's name.
pub fn by_site(
    tabs: &[Seat],
    site: impl Fn(u64) -> Option<String>,
    named: impl Fn(&str) -> String,
) -> Vec<(String, Option<String>, Vec<u64>)> {
    let mut have: HashMap<String, String> = HashMap::new();
    for g in of(tabs) {
        if tabs.iter().any(|t| t.group.as_ref() == Some(&g) && !t.pinned) {
            have.insert(named(&g), g);
        }
    }
    let mut loose: Vec<(String, Vec<u64>)> = vec![];
    for t in tabs.iter().filter(|t| t.group.is_none() && !t.pinned) {
        let Some(name) = site(t.id).filter(|n| !n.is_empty()) else { continue };
        match loose.iter_mut().find(|l| l.0 == name) {
            Some(l) => l.1.push(t.id),
            None => loose.push((name, vec![t.id])),
        }
    }
    let worth = |(name, ts): (String, Vec<u64>)| {
        let group = have.get(&name).cloned();
        (group.is_some() || ts.len() > 1).then_some((name, group, ts))
    };
    loose.into_iter().filter_map(worth).collect()
}

fn pins(tabs: &[Seat]) -> usize {
    tabs.iter().filter(|t| t.pinned).count()
}

/// The tabs with the two of each split next to each other, in its order.
pub fn together(tabs: &[Seat]) -> Row {
    let mut ids: Vec<u64> = vec![];
    for id in tabs.iter().flat_map(|t| &t.both) {
        if !ids.contains(id) {
            ids.push(*id);
        }
    }
    pick(tabs, &ids)
}

/// Loose pins, folders, then the rest, with each group's tabs together where
/// its first one is.
pub fn arranged(tabs: &[Seat]) -> Row {
    let mut sorted: Vec<&Seat> = tabs.iter().collect();
    sorted.sort_by_key(|t| if !t.pinned { 2 } else { t.group.is_some() as u8 });
    let (mut out, mut seen) = (vec![], vec![]);
    for t in sorted {
        match &t.group {
            None => out.push(t.clone()),
            Some(g) if !seen.contains(&g) => {
                seen.push(g);
                out.extend(tabs.iter().filter(|x| x.group.as_ref() == Some(g)).cloned());
            }
            _ => {}
        }
    }
    out
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Line {
    Heading(String),
    Tab(u64),
}

/// What the column's rows show: headings and tabs. A folded group still shows
/// the tab in front, and the one beside it.
pub fn lines(tabs: &[Seat], active: Option<u64>, collapsed: impl Fn(&str) -> bool) -> Vec<Line> {
    let (mut out, mut last) = (vec![], None);
    for t in tabs {
        if t.group.is_none() && t.pinned {
            continue; // a square
        }
        if let Some(g) = t.group.as_ref().filter(|g| last != Some(*g)) {
            out.push(Line::Heading(g.clone()));
        }
        last = t.group.as_ref();
        if !t.group.as_ref().is_some_and(|g| collapsed(g)) || active.is_some_and(|a| t.both.contains(&a)) {
            out.push(Line::Tab(t.id));
        }
    }
    out
}

/// `tab` at `index` among the others: after the pins, unless it is one.
pub fn put(tabs: &[Seat], tab: u64, mut index: usize) -> Row {
    let Some(t) = seat(tabs, tab).cloned() else { return tabs.to_vec() };
    if let Some(other) = t.both.iter().find(|i| **i != tab) {
        index -= tabs.iter().filter(|x| x.id != tab).take(index).any(|x| x.id == *other) as usize;
    }
    let rest = without(tabs, &t.both);
    let mut at = index.min(rest.len()).max(if t.pinned { 0 } else { pins(&rest) });
    if 0 < at && at < rest.len() && rest[at].both.len() > 1 && rest[at].both == rest[at - 1].both {
        at += 1; // not between two that are together
    }
    joined(&rest, at, pick(tabs, &t.both))
}

/// `tab` out of its group, to just after it. From a folder it's a square again.
pub fn put_out(tabs: &[Seat], tab: u64) -> Row {
    let Some(t) = seat(tabs, tab).cloned() else { return tabs.to_vec() };
    let mut moving = pick(tabs, &t.both);
    moving.iter_mut().for_each(|x| x.group = None);
    let rest = without(tabs, &t.both);
    // Looked up as Python does, where its group is None by now if it had none.
    let last = rest.iter().rposition(|x| x.group == t.group);
    let at = last.map_or(if t.pinned { 0 } else { pins(&rest) }, |l| l + 1);
    joined(&rest, at, moving)
}

/// The whole group, to where the tab `before` is, or its group; None: last.
pub fn moved(tabs: &[Seat], group: &str, before: Option<u64>) -> Row {
    let inside = |t: &Seat| t.group.as_deref() == Some(group);
    let (moving, rest): (Row, Row) = tabs.iter().cloned().partition(inside);
    let Some(before) = before.and_then(|b| seat(tabs, b)) else { return [rest, moving].concat() };
    let same = |t: &Seat| before.both.contains(&t.id) || before.group.is_some() && t.group == before.group;
    let (Some(first), Some(last)) = (tabs.iter().position(same), tabs.iter().rposition(same)) else { return tabs.to_vec() };
    let Some(from) = tabs.iter().position(inside) else { return tabs.to_vec() };
    // Dragged down, it goes past what it's dropped on; up, before it.
    let down = from < first;
    let target = tabs[if down { last } else { first }].id;
    match rest.iter().position(|t| t.id == target) {
        Some(at) => joined(&rest, at + down as usize, moving),
        None => tabs.to_vec(), // on itself
    }
}

/// `tab` one place up or down: past one tab (or both of a split), into a group
/// at its near end or out of it, or past one that's folded. None if there is
/// nowhere to go.
pub fn stepped(tabs: &[Seat], tab: u64, down: bool, collapsed: impl Fn(&str) -> bool) -> Option<Row> {
    let t = seat(tabs, tab)?.clone();
    let mut items: Vec<&Vec<u64>> = vec![];
    for x in tabs {
        if !items.contains(&&x.both) {
            items.push(&x.both);
        }
    }
    let i = items.iter().position(|x| **x == t.both)?;
    let j = if down { Some(i + 1) } else { i.checked_sub(1) };
    let beyond = j.and_then(|j| items.get(j)).and_then(|ids| seat(tabs, ids[0])).filter(|x| !x.pinned);
    let regrouped = |group: Option<String>| {
        let change = |x: &Seat| Seat { group: if t.both.contains(&x.id) { group.clone() } else { x.group.clone() }, ..x.clone() };
        tabs.iter().map(change).collect::<Row>()
    };
    if t.group.is_some() && beyond.is_none_or(|b| b.group != t.group) {
        return Some(regrouped(None)); // at its end: out of the group, and no further
    }
    let beyond = beyond?;
    if beyond.group == t.group {
        items.swap(i, j?);
        let ids: Vec<u64> = items.into_iter().flatten().copied().collect();
        return Some(pick(tabs, &ids));
    }
    let g = beyond.group.as_deref()?;
    if !collapsed(g) {
        return Some(regrouped(Some(g.into())));
    }
    let rest = without(tabs, &t.both);
    let inside = |x: &Seat| x.group.as_deref() == Some(g);
    let at = if down { rest.iter().rposition(inside)? + 1 } else { rest.iter().position(inside)? };
    Some(joined(&rest, at, pick(tabs, &t.both)))
}
