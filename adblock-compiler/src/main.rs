//! seek-adblock: turns Adblock Plus-style filter lists (EasyList, EasyPrivacy,
//! uBlock filters, Brave's lists) into WebKit content-blocker JSON, using
//! Brave's own engine (the `adblock` crate, adblock-rust).
//!
//! WebKit enforces the result inside its network stack, before a request is
//! made, so blocking costs nothing while the page runs.
//!
//! Usage: seek-adblock OUT.json LIST.txt [LIST.txt ...]

use adblock::content_blocking::CbType;
use adblock::lists::{FilterSet, ParseOptions};

/// WebKit refuses a list with more than 150,000 rules.
const WEBKIT_MAX_RULES: usize = 150_000;
use std::{env, fs, process};

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.len() < 2 {
        eprintln!("usage: seek-adblock OUT.json LIST.txt [LIST.txt ...]");
        process::exit(2);
    }
    let out = &args[0];
    let mut set = FilterSet::new(true); // debug=true keeps the raw rules, needed to convert
    for path in &args[1..] {
        match fs::read_to_string(path) {
            Ok(text) => {
                set.add_filter_list(text, ParseOptions::default());
            }
            Err(e) => eprintln!("seek-adblock: skipping {path}: {e}"),
        }
    }
    let (mut rules, used) = match set.into_content_blocking() {
        Ok(r) => r,
        Err(()) => {
            eprintln!("seek-adblock: conversion failed");
            process::exit(1);
        }
    };
    if rules.len() > WEBKIT_MAX_RULES {
        // Too many for WebKit: drop blocking rules from the end of the
        // blocking part, but keep every exception (ignore-previous-rules),
        // which must stay last and are what keep sites from breaking.
        let (exceptions, mut blocking): (Vec<_>, Vec<_>) = rules
            .into_iter()
            .partition(|r| matches!(r.action.typ, CbType::IgnorePreviousRules));
        blocking.truncate(WEBKIT_MAX_RULES.saturating_sub(exceptions.len()));
        eprintln!("seek-adblock: over WebKit's limit, kept {} blocking rules", blocking.len());
        blocking.extend(exceptions);
        rules = blocking;
    }
    let json = serde_json::to_string(&rules).expect("serialize");
    let tmp = format!("{out}.tmp");
    fs::write(&tmp, json).and_then(|_| fs::rename(&tmp, out)).unwrap_or_else(|e| {
        eprintln!("seek-adblock: cannot write {out}: {e}");
        process::exit(1);
    });
    println!("{} rules from {} filters", rules.len(), used.len());
}
