//! Asked by tests/rust_parity.py: one JSON question a line, one JSON answer.

use seek_core::{
    address, archive, downloads, folders, groups, history, loadqueue, memory, names, session, settings_index, sitecard, storage, url,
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
            other => return Err(format!("unknown question {other}").into()),
        };
        writeln!(out, "{answer}")?;
        out.flush()?;
    }
    Ok(())
}
