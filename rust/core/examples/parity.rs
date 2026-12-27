//! Asked by tests/rust_parity.py: one JSON question a line, one JSON answer.

use seek_core::{
    address, archive, boards, bookmarks, downloads, folders, groups, history, llm, loadqueue, memory, names, passwords, session, settings_index, sitecard, spaces, storage, sync, syncing, url,
};
use serde_json::{json, Value};
use std::io::{stdin, stdout, BufRead, Write};
use std::path::Path;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut store = storage::Store::default();
    let mut past = history::History::open(Path::new(":memory:"))?;
    let mut out = stdout().lock();
    for line in stdin().lock().lines() {
        let q: Vec<Value> = serde_json::from_str(&line?)?;
        let s = |i: usize| q[i].as_str().unwrap_or("");
        let f = |i: usize| q[i].as_f64().unwrap_or(0.0);
        let rows = |v: &Value| -> Vec<history::Row> { serde_json::from_value(v.clone()).unwrap_or_default() };
        let answer = match s(0) {
            "parse" => json!(address::parse(s(1))),
            "is_local" => json!(address::is_local(s(1))),
            "site_for" => json!(address::site_for(s(1), |h| q[2][h].as_f64().unwrap_or(0.0)).map(|s| s.name)),
            "keyword" => json!(address::keyword(s(1)).map(|(s, w)| (s.name, s.url(&w), w))),
            "query_of" => json!(address::SITES.iter().map(|x| x.query_of(s(1))).collect::<Vec<_>>()),
            "nearly" => json!(address::nearly(s(1), s(2))),
            "clean" => json!(address::clean(s(1))),
            "page_key" => json!(history::page_key(s(1))),
            "trails" => json!(history::trails(s(1))),
            "fit" => json!(history::fit(s(1), &s(1).split_whitespace().collect::<Vec<_>>(), s(2), s(3))),
            "day" => json!(history::day_name(f(1), f(2))),
            "open" => {
                past = history::History::open(Path::new(s(1)))?;
                json!(null)
            }
            "merge" => json!(past.merge(&rows(&q[1]))),
            "visit" => {
                past.visit(s(1), s(2), false);
                json!(null)
            }
            "title" => {
                past.set_title(s(1), s(2));
                json!(null)
            }
            "delete" => {
                past.delete(&serde_json::from_value::<Vec<String>>(q[1].clone())?, false);
                json!(null)
            }
            "clear" => {
                past.clear(q[1].as_f64());
                json!(null)
            }
            "search" => json!(past.search(s(1), 8)),
            "searches" => json!(past.searches(&address::SITES[1], s(1), 5)),
            "entries" => json!(past.entries(s(1), Some(50)).iter().map(|e| (&e.0, &e.1)).collect::<Vec<_>>()),
            "table" => json!(past.table().iter().map(|r| (&r.0, &r.1, r.2)).collect::<Vec<_>>()),
            "allowed" => json!(memory::allowed_mb(f(1))),
            "turns" => {
                // Pages come, go and are looked at; answered with who started, in what order.
                let mut queue = loadqueue::LoadQueue::new(f(1) as usize);
                let mut started = vec![];
                for (when, step) in q[4].as_array().into_iter().flatten().enumerate() {
                    let key = step[1].as_u64().unwrap_or(0);
                    match step[0].as_str() {
                        Some("ask") => queue.ask(key, when as f64),
                        Some("see") => {
                            queue.at_once(key);
                            started.push(key);
                            continue;
                        }
                        Some("shown") if queue.is_waiting(key) => {
                            queue.at_once(key);
                            started.push(key);
                            continue;
                        }
                        Some("done") => queue.done(key),
                        _ => continue,
                    }
                    while let Some(asked) = queue.asked() {
                        if queue.running() as f64 >= f(2) {
                            break;
                        }
                        let Some((key, _)) = queue.give(f(3) as usize % asked.len()) else { break };
                        started.push(key);
                    }
                }
                json!([started, queue.running()])
            }
            "find_setting" => {
                let texts: Vec<String> = serde_json::from_value(q[1].clone())?;
                let names: Vec<_> = texts.iter().map(|t| (t.split(' ').next().unwrap_or("").to_string(), t.clone())).collect();
                json!([settings_index::find(&texts, s(2)), settings_index::named(&names, s(2), 2), settings_index::core(s(2))])
            }
            "archive" => json!(archive::record(&archive::fresh(&archive::parse(Some(&q[1])), f(2)))),
            "downloads" => json!(downloads::parse(Some(&q[1])).iter().map(|i| i.record()).collect::<Vec<_>>()),
            "size" => json!(downloads::size_text(f(1))),
            "folders" => {
                let settings = q[1].as_object().cloned().unwrap_or_default();
                let hosts: Vec<String> = serde_json::from_value(q[2].clone())?;
                let (folder, missing) = folders::place(&settings, Path::new(s(4)), &hosts, s(3));
                let host = hosts.first().map_or("", |h| h.as_str());
                json!([folder, missing, folders::site_for(&settings, host), folders::with_site(&settings, host, Some("/x")),
                       folders::with_site(&settings, host, None)])
            }
            "marks" => {
                // Ids are new by nature: the tree is told by its titles and addresses.
                fn bare(v: &Value) -> Value {
                    v.as_array().into_iter().flatten().map(|n| match n.get("children") {
                        Some(c) => json!([n["title"], bare(c), n.get("from")]),
                        None => json!([n["title"], n["url"], n.get("from")]),
                    }).collect()
                }
                let mut b = bookmarks::Bookmarks::new(Some(&q[1]));
                let found = b.search(s(2), 9);
                let one = b.find(s(3)).map(|n| n.title.clone());
                let home: Vec<_> = b.home().iter().map(|n| n.title.clone()).collect();
                let counts = b.merge(bookmarks::parse(Some(&q[4])), Some("x"));
                let merged = bare(&b.record());
                let html = b.to_html(7);
                let back = bare(&bookmarks::record(&bookmarks::from_html(&html)));
                b.drop_from("x");
                json!([found, one, home, counts, merged, html, back, bare(&b.record())])
            }
            "html" => {
                fn bare(all: &[bookmarks::Node]) -> Value {
                    all.iter().map(|n| match n.url() {
                        Some(u) => json!([n.title, u]),
                        None => json!([n.title, bare(n.children())]),
                    }).collect()
                }
                bare(&bookmarks::from_html(s(1)))
            }
            "shift" => {
                let mut b = bookmarks::Bookmarks::new(Some(&q[1]));
                let done = b.shift(s(2), q[3].as_str(), q[4].as_str());
                let after = b.record();
                let was = b.remove(s(2));
                let gone = b.record();
                let back = was.is_some_and(|w| b.put_back(w));
                json!([done, after, gone, back, b.record()])
            }
            "boards" => boards::record(&boards::parse(Some(&q[1]))),
            "video" => json!([boards::youtube(s(1)), boards::kind_of(s(1))]),
            "spaces" => spaces::Spaces::parse(Some(&q[1])).record(),
            "beats" => json!(syncing::beats(&q[1], &q[2])),
            "agree" => {
                use syncing::Of;
                let of = |n: &str| Of::ALL.into_iter().find(|o| o.name() == n).unwrap_or(Of::Settings);
                let current: Vec<_> = q[1].as_array().into_iter().flatten().map(|c| (of(c[0].as_str().unwrap_or("")), c[1].as_object().cloned().unwrap_or_default())).collect();
                let joined: Vec<_> = q[3].as_array().into_iter().flatten().filter_map(Value::as_str).map(of).collect();
                let theirs: Vec<_> = q[4].as_array().into_iter().flatten().map(syncing::valid).collect();
                let all = syncing::agree(&current, &syncing::valid(&q[2]), &joined, &theirs, "me", f(5));
                json!([all, Of::ALL.map(|o| syncing::live(&all, o))])
            }
            "grown" => {
                let tree = syncing::grown(q[1].as_object().unwrap_or(&Default::default()));
                let mut mine = bookmarks::parse(Some(&q[2]));
                syncing::adopt(&mut mine, &tree);
                json!([bookmarks::record(&tree), syncing::flat(&tree), bookmarks::record(&mine)])
            }
            "visits" => syncing::visits(q[1].as_array().map_or(&[], Vec::as_slice)),
            "row" => {
                let seats: Vec<groups::Seat> = q[1].as_array().into_iter().flatten().map(|t| groups::Seat {
                    id: t[0].as_u64().unwrap_or(0), pinned: t[1] == json!(true), group: t[2].as_str().map(String::from),
                    both: serde_json::from_value(t[3].clone()).unwrap_or_default(),
                }).collect();
                let folded = |g: &str| q[2].as_array().is_some_and(|a| a.contains(&json!(g)));
                let (tab, n) = (q[3].as_u64().unwrap_or(0), q[4].as_u64().unwrap_or(0));
                let told = |r: Vec<groups::Seat>| r.into_iter().map(|t| json!([t.id, t.group])).collect::<Value>();
                let lines: Vec<Value> = groups::lines(&seats, Some(tab), folded).into_iter().map(|l| match l {
                    groups::Line::Heading(g) => json!(g),
                    groups::Line::Tab(t) => json!(t),
                }).collect();
                json!([told(groups::arranged(&seats)), told(groups::together(&seats)), lines, told(groups::put(&seats, tab, n as usize)),
                       told(groups::put_out(&seats, tab)), groups::stepped(&seats, tab, true, folded).map(told),
                       groups::stepped(&seats, tab, false, folded).map(told),
                       groups::by_site(&seats, |t| [None, Some("g"), Some("s"), Some("t")][t as usize % 4].map(String::from), |g| g.to_string()),
                       groups::of(&seats).iter().map(|g| told(groups::moved(&seats, g, seats.iter().find(|t| t.id == n && t.group.as_ref() != Some(g)).map(|t| t.id)))).collect::<Vec<_>>()])
            }
            "connection" => json!(sitecard::connection(s(1), q[2] == json!(true))),
            "heading" => json!(sitecard::heading(s(1), s(2))),
            "describe" => json!(sitecard::describe_selector(s(1))),
            "display" => json!(names::display(s(1))),
            "shown" => json!(names::address(s(1))),
            "groups" => json!(groups::parse(Some(&q[1]))),
            "session" => json!(session::parse_session(&q[1])),
            "read" => json!(store.read(Path::new(s(1)))),
            "write" => json!(store.write(Path::new(s(1)), q[2].clone(), q[3] == json!(true))),
            "settings" => json!(storage::Settings::parse(Some(q[1].clone())).values),
            "search_url" => json!(storage::Settings::parse(Some(json!({"search_engine": s(1)}))).search_url(s(2))),
            "zoom" => {
                let mut z = storage::Zoom::parse(Some(&q[1]));
                json!([z.set(s(2), f(3)).0, z.record()])
            }
            "download" => json!(storage::download_path(Path::new(s(1)), s(2))),
            "quote" => json!([url::quote(s(1)), url::quote_plus(s(1))]),
            "llm_address" => json!(llm::address(s(1)).unwrap_or_else(|e| format!("! {e}"))),
            "llm_key" => json!(llm::clean_key(s(1)).unwrap_or_else(|e| format!("! {e}"))),
            "llm_block" => json!(llm::page_block(s(1), s(2), s(3))),
            "llm_ask" => {
                let kind = kind_of(s(1));
                let (path, body, heads) = llm::question(kind, s(2), &[("user", s(3).into()), ("assistant", s(2).into())]);
                let pairs = |all: Vec<(&str, String)>| all.into_iter().map(|(k, v)| (k.to_string(), json!(v))).collect::<Value>();
                json!([path, body, pairs(heads), pairs(llm::headers(kind, s(3)))])
            }
            "llm_heard" => match llm::heard(kind_of(s(1)), s(2)) {
                Ok(h) => json!([h.text, h.note, h.over]),
                Err(e) => json!(e),
            },
            "llm_why" => json!(llm::why(f(1) as u32, s(2))),
            "llm_models" => json!(llm::models(kind_of(s(1)), s(2)).unwrap_or_else(|e| vec!["!".into(), e])),
            "llm_markup" => json!(llm::markup(s(1))),
            "derive" => json!(sync::derive(s(1), s(2).as_bytes()).iter().map(|b| format!("{b:02x}")).collect::<String>()),
            "unseal" => {
                let key = sync::derive(s(1), b"salt");
                json!(sync::unseal(&key, &sync::read(Path::new(s(2))).unwrap_or_default(), s(3)))
            }
            "seal" => {
                sync::write(Path::new(s(2)), &sync::seal(&sync::derive(s(1), b"salt"), &q[4], s(3)))?;
                json!(null)
            }
            "exchange" => {
                let key = sync::set_up(Path::new(s(1)), Some(s(2)))?.key;
                let here = sync::Here {
                    name: s(3).into(), tree: bookmarks::parse(Some(&q[5])), history: q[7].as_object().cloned(),
                    current: vec![(syncing::Of::Settings, q[6].as_object().cloned().unwrap_or_default())],
                };
                let out = sync::exchange(&sync::inside(Path::new(s(1))), &key, s(4), here, q[8].as_object().unwrap_or(&Default::default()), f(9), false);
                match out {
                    Ok(a) => json!([a.state, a.visits, a.drop]),
                    Err(e) => json!(e),
                }
            }
            "fits" => json!(sync::fits(s(1), &q[2])),
            "account" => json!(sync::account(s(1), s(2))),
            "place" => json!(passwords::place(s(1))),
            "bare_phrase" => json!(passwords::in_sixes(passwords::bare_phrase(s(1)).as_bytes())),
            "csv" => json!(passwords::from_csv(s(1)).map(|(all, left)| {
                (all.into_iter().map(|f| json!([f.host, f.user, f.scheme, f.password])).collect::<Vec<_>>(), left)
            })),
            other => return Err(format!("unknown question {other}").into()),
        };
        writeln!(out, "{answer}")?;
        out.flush()?;
    }
    Ok(())
}

fn kind_of(name: &str) -> llm::Kind {
    match name {
        "ollama" => llm::Kind::Ollama,
        "claude" => llm::Kind::Claude,
        _ => llm::Kind::Open,
    }
}
