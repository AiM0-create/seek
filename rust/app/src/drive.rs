//! The tests' way in (cargo feature "drive", never in what people run): a socket in
//! the throwaway profile that says what is on screen and presses what it is told to.
//! One JSON question a line, one JSON answer a line; tests/rust_drive.py asks.

use adw::prelude::*;
use gtk::{gdk, glib, graphene, gsk};
use seek_core::bookmarks::Node;
use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::UnixListener;
use std::rc::Rc;
use std::sync::mpsc::{channel, Sender};
use webkit::prelude::WebViewExt;

use crate::app::App;
use crate::tab::Tab;
use crate::window::Window;

thread_local!(static APP: std::cell::OnceCell<Rc<App>> = const { std::cell::OnceCell::new() });

type Watched = (String, Box<dyn Fn() -> bool>);
thread_local!(static WATCHED: std::cell::RefCell<Vec<Watched>> = const { std::cell::RefCell::new(Vec::new()) });

pub fn start(app: &Rc<App>) {
    APP.with(|a| drop(a.set(app.clone())));
    let path = app.folders.data.join("drive.sock");
    let _ = std::fs::remove_file(&path);
    let Ok(door) = UnixListener::bind(&path) else { return };
    std::thread::spawn(move || for line in door.incoming().flatten() {
        std::thread::spawn(move || {
            let Ok(mut out) = line.try_clone() else { return };
            for ask in BufReader::new(line).lines().map_while(Result::ok) {
                let (say, said) = channel();
                glib::MainContext::default().invoke(move || {
                    let ask = serde_json::from_str(&ask).unwrap_or_default();
                    APP.with(|a| if let Some(app) = a.get() { answer(app, &ask, say) });
                });
                let said: Value = said.recv().unwrap_or_else(|_| json!({"error": "no answer"}));
                if writeln!(out, "{said}").is_err() {
                    return;
                }
            }
        });
    });
}

fn answer(app: &Rc<App>, ask: &Value, say: Sender<Value>) {
    let ask = ask.clone();
    let own = ask.clone();
    let text = move |k: &str| own[k].as_str().unwrap_or("").to_string();
    let w = app.windows.get().get(ask["win"].as_u64().unwrap_or(0) as usize).cloned();
    let tab = ask["tab"].as_u64().and_then(|id| app.find(id));
    let widget = ask["id"].as_str().and_then(found);
    let mut out = json!({"ok": true});
    match (ask["do"].as_str().unwrap_or(""), w, tab, widget) {
        ("state", ..) => out = state(app),
        ("tree", Some(w), _, of) => {
            let float = app.floating.get().filter(|_| ask["floating"] == true).map(|f| f.win.upcast());
            let top: gtk::Widget = float.unwrap_or_else(|| w.win.clone().upcast());
            let mut all = vec![];
            tell(of.as_ref().unwrap_or(&top), &top, None, &mut all);
            out = json!(all);
        }
        ("press", _, _, Some(x)) => press(&x, ask["n"].as_i64().unwrap_or(1) as i32, ask["button"].as_u64().unwrap_or(1) as u32),
        ("menu", _, _, Some(x)) => if let Some(m) = x.downcast_ref::<gtk::MenuButton>() { m.popup() },
        ("text", _, _, Some(x)) => set_text(&x, &text("value")),
        ("enter", _, _, Some(x)) => match x.downcast_ref::<gtk::Text>() {
            Some(t) => t.emit_activate(),
            None => drop(x.activate()),
        },
        ("pick", _, _, Some(x)) => if let Some(d) = x.downcast_ref::<gtk::DropDown>() { d.set_selected(ask["value"].as_u64().unwrap_or(0) as u32) },
        ("focus", _, _, Some(x)) => out = json!(x.grab_focus()),
        ("answer", Some(w), ..) => match w.win.visible_dialog().and_downcast::<adw::AlertDialog>() {
            Some(d) => {
                d.emit_by_name_with_details::<()>("response", glib::Quark::from_str(text("value")), &[&text("value")]);
                d.force_close();
            }
            None => out = json!({"error": "no dialog"}),
        },
        ("undialog", Some(w), ..) => if let Some(d) = w.win.visible_dialog() { d.force_close() },
        ("key", Some(w), ..) => {
            let mods = gdk::ModifierType::from_bits_truncate(ask["mods"].as_u64().unwrap_or(0) as u32);
            // As it goes: the window's first, then those of the field, while it is up.
            out = json!(gdk::Key::from_name(text("key")).is_some_and(|k| {
                crate::keys::pressed(&w, k, mods) || w.field.root.is_visible() && w.field.key(k, mods).is_stop()
            }));
        }
        ("open", Some(w), ..) => out = json!(w.open_tab(&text("url"), ask["select"] != false).id),
        ("page", Some(w), ..) => w.open_page(&text("name")),
        ("select", _, Some((w, t)), _) => w.select(&t),
        ("close", _, Some((w, t)), _) => w.close_tab(&t),
        ("load", _, Some((w, t)), _) => w.load(&t, &text("url")),
        ("reload", _, Some((_, t)), _) => if let Some(v) = t.view() { v.reload() },
        ("window", ..) => drop(app.new_window(ask["private"] == true)),
        ("shut", Some(w), ..) => w.win.close(),
        ("set", ..) => {
            app.set(&text("key"), ask["value"].clone());
            if text("key") == "models" {
                app.models().watchers.tell("models");
            }
        }
        ("act", _, Some((w, t)), _) => w.tab_action(&t, &text("name")),
        ("group", _, Some((w, t)), _) => match (t.group.get(), text("name").as_str()) {
            (Some(g), act) => w.group_action(&g, act),
            _ => out = json!({"error": "it has no group"}),
        },
        ("gather", _, Some((w, t)), _) => {
            let g = crate::group::Group::new(&text("name"), ask["colour"].as_i64().unwrap_or(0), t.pinned.get());
            w.put_in(&t, &g);
            for id in ask["more"].as_array().into_iter().flatten().filter_map(Value::as_u64) {
                if let Some((_, more)) = app.find(id) { w.put_in(&more, &g); }
            }
        }
        ("move", _, Some((w, t)), _) => {
            let group = if ask["loose"] == true { None } else { t.group.get() };
            w.move_tab(&t, ask["to"].as_u64().unwrap_or(0) as usize, group);
        }
        ("sleep", _, Some((w, t)), _) => {
            glib::spawn_future_local(async move {
                w.sleep(t, ask["early"] == true).await;
                let _ = say.send(json!({"ok": true}));
            });
            return;
        }
        ("scroll", _, _, Some(x)) => if let Some(x) = x.downcast_ref::<gtk::ScrolledWindow>() { x.vadjustment().set_value(ask["to"].as_f64().unwrap_or(0.0)) },
        ("step", _, Some((w, t)), _) => w.step(&t, ask["back"] == true),
        ("over", _, _, Some(x)) => for c in x.observe_controllers().iter::<glib::Object>().flatten().filter_map(|c| c.downcast::<gtk::EventControllerMotion>().ok()) {
            if ask["on"] == true { c.emit_by_name::<()>("enter", &[&10.0f64, &10.0f64]) } else { c.emit_by_name::<()>("leave", &[]) }
        },
        ("dragging", Some(w), t, _) => w.column.dragging.set(t.map(|(_, t)| t.id)),
        ("drop", _, _, Some(x)) => {
            // What GTK tells the thing under the pointer as a drag goes over it, and ends.
            let (at_x, at_y) = (ask["x"].as_f64().unwrap_or(5.0), ask["y"].as_f64().unwrap_or(5.0));
            let what = match app.find(ask["what"].as_u64().unwrap_or(u64::MAX)) {
                Some((_, t)) if ask["group"] == true => t.group.get().map_or(String::new(), |g| format!("group:{}", g.id)),
                Some((_, t)) => t.id.to_string(),
                None => text("what"),
            };
            let targets = x.observe_controllers().iter::<glib::Object>().flatten().filter_map(|c| c.downcast::<gtk::DropTarget>().ok()).collect::<Vec<_>>();
            if let Some(target) = targets.first() {
                if ask["over"] == true {
                    drop(target.emit_by_name_with_values("motion", &[at_x.to_value(), at_y.to_value()]));
                    out = json!(app.windows.get().iter().any(|w| w.drop_hint.is_visible()));
                } else {
                    out = json!(target.emit_by_name::<bool>("drop", &[&glib::BoxedValue(what.to_value()), &at_x, &at_y]));
                }
            } else {
                out = json!({"error": "nothing can be dropped there"});
            }
        }
        ("letgo", Some(w), ..) => w.extras.switcher.take(),
        ("menuof", Some(w), t, _) => {
            fn labels(menu: &gtk::gio::MenuModel, all: &mut Vec<String>) {
                for i in 0..menu.n_items() {
                    all.extend(menu.item_attribute_value(i, "label", None).and_then(|v| v.get::<String>()));
                    for link in ["section", "submenu"] {
                        if let Some(m) = menu.item_link(i, link) { labels(&m, all); }
                    }
                }
            }
            let mut all = vec![];
            if let Some((_, t)) = t { labels(w.column.tab_menu(&t).upcast_ref(), &mut all); }
            out = json!(all);
        }
        ("swipe", Some(w), ..) => {
            let pads = w.column.root.observe_controllers().iter::<glib::Object>().flatten().filter_map(|c| c.downcast::<gtk::EventControllerScroll>().ok()).collect::<Vec<_>>();
            pads.iter().for_each(|p| p.emit_by_name::<()>("scroll-begin", &[]));
            let said = ask["by"].as_array().into_iter().flatten().map(|d| w.column.swipe(d[0].as_f64().unwrap_or(0.0), d[1].as_f64().unwrap_or(0.0))).collect::<Vec<_>>();
            pads.iter().for_each(|p| p.emit_by_name::<()>("scroll-end", &[]));
            out = json!(said);
        }
        ("aged", _, Some((_, t)), _) => t.last_active.set(seek_core::history::now() - ask["hours"].as_f64().unwrap_or(0.0) * 3600.0),
        ("closeold", ..) => {
            let app = app.clone();
            glib::spawn_future_local(async move {
                app.close_old().await;
                let _ = say.send(json!({"ok": true}));
            });
            return;
        }
        ("round", ..) => app.look_round(),
        ("short", ..) => app.short_of_memory(ask["critical"] == true),
        ("memory", ..) => out = json!({"seek": seek_core::memory::pss_mb(), "pages": seek_core::memory::pages_mb()}),
        ("bookmarkall", Some(w), ..) => w.bookmark_all(),
        ("bysite", Some(w), on, _) => if on.is_none() { w.group_by_site() },
        ("apart", Some(w), ..) => w.ungroup_all(),
        ("openfrom", _, Some((w, t)), _) => out = json!(w.open_from(&text("url"), &t, false).id),
        ("lazy", Some(w), ..) => {
            out = json!(w.add(&json!({"url": text("url"), "title": text("title"), "pinned": false}), None).id);
            w.refresh_rows(true);
        }
        ("play", _, Some((w, t)), _) => w.play_pause(&t),
        ("join", _, Some((w, t)), _) => if let Some((_, b)) = app.find(ask["with"].as_u64().unwrap_or(u64::MAX)) { out = json!(w.join(&t, &b, 0.5, true)); },
        ("split", _, Some((w, t)), _) => w.separate(&t, true),
        ("tear", _, Some((w, t)), _) => w.tear_off(&t),
        ("pagefull", Some(w), t, _) => w.page_fullscreen(t.map(|(_, t)| t).as_ref()),
        ("space", Some(w), ..) => w.go_space(&text("name"), None),
        ("addspace", ..) => out = json!(app.change_spaces(|all| all.add(&text("name"), "camera-photo", 2, ask["profile"].as_str())).id),
        ("dropspace", ..) => app.delete_space(&text("name")),
        ("tospace", _, Some((w, t)), _) => w.move_to_space(&t, &text("name")),
        ("after", _, Some((w, t)), _) => out = json!(w.open_after(&text("url"), Some(&t), ask["select"] == true).id),
        ("showtab", _, Some((w, t)), _) => w.show_tab(&t),
        ("save", ..) => app.save(),
        ("folder", ..) => app.profile().marks().change(|all| {
            let f = all.add(Node::folder(&text("name"), vec![]), None);
            for m in ask["items"].as_array().into_iter().flatten() {
                all.add(Node::page(m[0].as_str().unwrap_or(""), m[1].as_str().unwrap_or("")), Some(&f));
            }
        }),
        ("visit", ..) => for _ in 0..ask["n"].as_i64().unwrap_or(1) { app.profile().history().borrow_mut().visit(&text("url"), &text("title"), ask["typed"] == true); },
        ("peek", _, Some((w, t)), _) => w.peek_at(&text("url"), &t),
        ("beside", _, Some((w, t)), _) => w.open_beside(&text("url"), &t),
        ("float", _, Some((_, t)), _) => app.toggle_float(Some(&t)),
        ("blocking", Some(w), ..) => w.set_blocking(&text("host"), ask["on"] == true),
        ("card", _, Some((w, t)), _) => w.open_site_card(&t, w.column.anchor_for(&t)),
        ("translate", _, Some((_, t)), _) => app.toggle_translation(&t),
        ("translators", ..) => out = json!(app.translator.pids()),
        ("heap", ..) => {
            let m = || { let m = unsafe { libc::mallinfo2() }; json!({"used": m.uordblks >> 10, "free": m.fordblks >> 10, "arena": m.arena >> 10, "mapped": m.hblkhd >> 10}) };
            let before = m();
            if ask["trim"] == true { unsafe { libc::malloc_trim(0); } }
            out = json!([before, m()]);
        }
        ("little", ..) => app.little_window(&text("url")).win.present(),
        ("scheme", ..) => adw::StyleManager::default().set_color_scheme(match text("value").as_str() {
            "light" => adw::ColorScheme::ForceLight,
            "dark" => adw::ColorScheme::ForceDark,
            _ => adw::ColorScheme::Default,
        }),
        ("full", Some(w), ..) => if ask["on"] == true { w.win.fullscreen() } else { w.win.unfullscreen() },
        ("size", Some(w), ..) => w.win.set_default_size(ask["w"].as_i64().unwrap_or(1280) as i32, ask["h"].as_i64().unwrap_or(820) as i32),
        ("watch", w, t, _) => WATCHED.with_borrow_mut(|all| match t {
            Some((_, t)) => {
                all.push((format!("tab {}", t.url.get()), Box::new({ let t = Rc::downgrade(&t); move || t.strong_count() > 0 })));
                if let Some(v) = t.view() {
                    all.push((format!("view {}", t.url.get()), Box::new({ let v = v.downgrade(); move || v.upgrade().is_some() })));
                }
            }
            None => if let Some(w) = w {
                all.push(("window".into(), Box::new({ let w = Rc::downgrade(&w); move || w.strong_count() > 0 })));
                all.push(("its widget".into(), Box::new({ let w = w.win.downgrade(); move || w.upgrade().is_some() })));
            },
        }),
        ("watched", ..) => out = json!(WATCHED.with_borrow(|all| all.iter().filter(|(_, there)| there()).map(|(n, _)| n.clone()).collect::<Vec<_>>())),
        ("clip", ..) => {
            glib::spawn_future_local(async move {
                let text = match gdk::Display::default() { Some(d) => d.clipboard().read_text_future().await.ok().flatten(), None => None };
                let _ = say.send(json!({"text": text.map(String::from)}));
            });
            return;
        }
        ("sync", ..) => crate::sync_page::choose_for_test(std::path::Path::new(&text("path"))),
        ("syncing", ..) => {
            let s = app.sync();
            out = json!({"on": s.place().is_some(), "busy": s.at_work(), "last": s.last.get(), "status": s.status.get()});
        }
        ("syncnow", ..) => app.sync().soon(1),
        ("phrase", ..) => out = json!(app.sync().phrase.get()),
        ("accounts", ..) => {
            let store = app.passwords();
            drop(glib::spawn_future_local(async move {
                let mut all = vec![];
                for r in store.store.list(false).await {
                    all.push(json!([r.host, r.user, store.store.secret(&r).await]));
                }
                let _ = say.send(json!(all));
            }));
            return;
        }
        ("keep", ..) => {
            let store = app.passwords();
            glib::spawn_future_local(async move {
                let ok = store.store.save(&text("host"), &text("user"), "https", &text("password"), false).await;
                let _ = say.send(json!(ok));
            });
            return;
        }
        ("mock", _, Some((_, t)), _) => if let Some(set) = t.view().and_then(|v| WebViewExt::settings(&v)) {
            set.set_enable_mock_capture_devices(true); // a made-up camera and microphone, never the real ones
        },
        ("helper", ..) => out = json!(app.engine.content.calling.helper_pid()),
        ("present", Some(w), ..) => w.win.present(),
        ("csv", Some(w), ..) => crate::passwords_page::bring(&w, &text("value")),
        ("grab", _, Some((_, t)), _) => if let Some(v) = t.view() { out = json!(v.grab_focus()) },
        ("restart", ..) => app.ask_restart(&text("title")),
        ("clean", Some(w), ..) => w.copy_clean(Some(&text("url"))),
        ("news", Some(w), ..) => crate::news::show(&w.win),
        ("link", Some(w), ..) => w.show_link(ask["url"].as_str()),
        ("letgomark", Some(w), ..) => crate::marks::let_go(&w, &text("what")),
        ("offer", Some(w), ..) => w.toast_with(&text("text"), vec![("Open", Box::new(|| ())), ("Show in Folder", Box::new(|| ()))]),
        ("say", Some(w), ..) => w.toast(&text("text")),
        ("marks", ..) => out = json!(app.profile().marks().all.borrow().record()),
        ("markshift", ..) => {
            let (id, into, before) = (text("what"), ask["into"].as_str().map(String::from), ask["before"].as_str().map(String::from));
            out = json!(app.profile().marks().change(|all| all.shift(&id, into.as_deref(), before.as_deref())));
        }
        ("boards", ..) => out = seek_core::boards::record(&app.boards().all.borrow().list),
        ("popdown", _, _, Some(x)) => if let Some(m) = x.downcast_ref::<gtk::MenuButton>() { m.popdown() },
        ("newboard", ..) => out = json!(app.boards().change(|all| all.add_board(&text("name")))),
        ("boardfile", _, Some((_, t)), _) => {
            // As a file dropped on the page.
            let file = gtk::gio::File::for_path(text("path"));
            fn target(x: &gtk::Widget) -> Option<gtk::DropTarget> {
                let own = x.observe_controllers().iter::<glib::Object>().flatten().find_map(|c| c.downcast::<gtk::DropTarget>().ok());
                own.or_else(|| std::iter::successors(x.first_child(), |c| c.next_sibling()).find_map(|c| target(&c)))
            }
            match target(t.page.upcast_ref()) {
                Some(d) => out = json!(d.emit_by_name::<bool>("drop", &[&glib::BoxedValue(gdk::FileList::from_array(&[file]).to_value()), &5.0f64, &5.0f64])),
                None => out = json!({"error": "nothing can be dropped there"}),
            }
        }
        ("dusk", _, Some((w, t)), _) => w.toggle_dusk(Some(&t)),
        ("board", _, Some((w, t)), _) => w.save_to_board(Some(&t), &text("picture"), &text("link")),
        ("item", ..) => out = json!(app.boards().put(&text("board"), seek_core::boards::Item { kind: text("kind"), url: text("url"), title: text("title"), ..Default::default() }).map(|x| x.0)),
        ("itemurl", ..) => app.boards().change(|all| all.edit(&text("item"), |i| i.url = text("url"))),
        ("itemout", ..) => app.boards().change(|all| all.take_out(&text("item"))),
        ("itemto", ..) => app.boards().change(|all| all.shift(&text("item"), &text("board"), None)),
        ("mark", ..) => out = json!(app.profile().marks().change(|all| { all.add(Node::page(&text("title"), &text("url")), None) })),
        ("unmark", ..) => app.profile().marks().change(|all| {
            let id = all.find(&text("url")).map(|n| n.id.clone());
            if let Some(id) = id { all.remove(&id); }
        }),
        ("forget", ..) => app.profile().history().borrow_mut().delete(&[text("url")], true),
        ("collected", Some(w), ..) => out = json!(w.extras.collect.get().map(|c| c.written(&text("as")))),
        ("version", ..) => out = json!(crate::update::version()),
        ("quit", ..) => app.quit(),
        ("js", _, Some((_, t)), _) => {
            let Some(v) = t.view() else { return drop(say.send(json!({"error": "asleep"}))) };
            let world = ask["world"].as_str();
            let done = move |r: Result<webkit::javascriptcore::Value, glib::Error>| {
                let said = match r {
                    Ok(v) => v.to_json(0).and_then(|j| serde_json::from_str(&j).ok()).unwrap_or_default(),
                    Err(e) => json!({"error": e.message()}),
                };
                let _ = say.send(json!({"value": said}));
            };
            let none = None::<&gtk::gio::Cancellable>;
            if ask["body"] == true {
                v.call_async_javascript_function(&text("code"), None, world, None, none, done);
            } else {
                v.evaluate_javascript(&text("code"), world, None, none, done);
            }
            return;
        }
        ("snap", Some(w), _, of) => out = json!(snap(of.as_ref().unwrap_or(w.win.upcast_ref()), &text("path"))),
        (what, ..) => out = json!({"error": format!("can't {what}: {ask}")}),
    }
    let _ = say.send(out);
}

fn state(app: &Rc<App>) -> Value {
    let one = |w: &Rc<Window>, t: &Rc<Tab>| {
        let v = t.view();
        json!({
            "id": t.id, "url": t.url.get(), "title": t.title.get(), "pinned": t.pinned.get(), "asleep": v.is_none() && t.native.get().is_none(),
            "native": t.native.get().is_some(), "depth": t.native.get().map(|p| p.depth()), "loading": v.as_ref().is_some_and(|v| v.is_loading()), "front": w.is_front(t),
            "reading": t.reading.get(), "group": t.group.get().map(|g| json!({"id": g.id, "name": g.name.get(), "colour": g.colour.get(),
            "pinned": g.pinned, "collapsed": g.collapsed.get()})), "paired": t.pair.get().is_some(), "sounding": t.sounding.get(),
            "floating": t.floating.get(), "failed": t.failed.get(), "zoom": v.as_ref().map(|v| v.zoom_level()), "home": t.home.get(),
            "favicon": t.favicon.get().is_some(), "picture": t.picture.get().is_some(), "row": w.column.anchor_for(t).map(|r| id(&r)), "back": v.as_ref().is_some_and(|v| v.can_go_back()),
            "forward": v.as_ref().is_some_and(|v| v.can_go_forward()), "shared": !t.kin.get().is_empty(), "film": t.film.get(), "tongue": t.tongue.get(), "turned": t.turned.get().map(|t| match t.phase { crate::translate::Phase::Coming(_) => "coming", crate::translate::Phase::Working => "working", crate::translate::Phase::Done => "done" }), "quiet": t.quiet.get(), "halted": t.halted.get(), "darkened": t.shade.darkened.get(), "itself": t.shade.itself.get(), "awake": w.keeps_awake(t), "sending": t.going.get().borrow().len(), "hushed": t.hushed.get(), "with": t.pair.get().map(|p| p.tabs().iter().map(|t| t.id).collect::<Vec<_>>()),
            "ratio": t.pair.get().map(|p| p.ratio()), "seen": t.page.is_mapped(), "box": t.page.compute_bounds(&w.card).map(|b| json!([b.x(), b.y(), b.width(), b.height()])),
        })
    };
    let windows: Vec<_> = app.windows.get().iter().map(|w| json!({
        "tabs": w.tabs.get().iter().map(|t| one(w, t)).collect::<Vec<_>>(), "active": w.active().map(|t| t.id), "folded": w.folded.get(), "out": w.folding.out.get(), "pitch": w.column.pitch(),
        "field": w.field.root.is_visible(), "find": w.find.root.is_visible(), "card": w.site_card.is_open(), "little": w.little,
        "private": w.profile.get().private, "space": w.space.get(), "peek": w.extras.peek.tab().map(|t| one(w, &t)),
        "size": [w.win.width(), w.win.height()], "closed": w.closed.borrow().len(), "dialog": w.win.visible_dialog().is_some(),
        "on_screen": w.win.is_mapped(), "covered": w.cover.root.is_visible(), "shift": w.win.surface_transform(), "full": w.win.is_fullscreen(), "root": id(w.win.upcast_ref()), "toast": id(w.toast.upcast_ref()), "page_card": id(w.card.upcast_ref()),
        "profile": w.profile.get().key.clone(),
        "parked": w.parked.get().iter().map(|(k, (tabs, _))| (k.clone(), json!(tabs.iter().map(|t| one(w, t)).collect::<Vec<_>>()))).collect::<serde_json::Map<_, _>>(),
    })).collect();
    json!({"windows": windows, "working": app.at_it.get(), "spaces": app.spaces.borrow().list.iter().map(|s| json!([s.id, s.name])).collect::<Vec<_>>(), "settings": app.settings.borrow().values.clone(), "shield": app.shield.status(),
           "floats": gtk::Window::list_toplevels().len(), "pid": std::process::id()})
}

fn id(x: &gtk::Widget) -> String {
    format!("{:x}", x.as_ptr() as usize)
}

fn found(which: &str) -> Option<gtk::Widget> {
    fn look(x: gtk::Widget, which: &str) -> Option<gtk::Widget> {
        if id(&x) == which {
            return Some(x);
        }
        let mut next = x.first_child();
        while let Some(c) = next {
            next = c.next_sibling();
            if let Some(found) = look(c, which) {
                return Some(found);
            }
        }
        None
    }
    gtk::Window::list_toplevels().into_iter().find_map(|top| look(top, which))
}

fn words(x: &gtk::Widget) -> Option<String> {
    if let Some(l) = x.downcast_ref::<gtk::Label>() {
        return Some(l.text().into());
    }
    if let Some(v) = x.downcast_ref::<gtk::TextView>() {
        let b = v.buffer();
        return Some(b.text(&b.start_iter(), &b.end_iter(), false).into());
    }
    if let Some(b) = x.downcast_ref::<gtk::Button>() {
        return b.label().map(Into::into);
    }
    x.dynamic_cast_ref::<gtk::Editable>().map(|e| e.text().into())
}

fn tell(x: &gtk::Widget, top: &gtk::Widget, up: Option<usize>, all: &mut Vec<Value>) {
    let place = x.compute_bounds(top).map(|b| json!([b.x(), b.y(), b.width(), b.height()]));
    let on = x.downcast_ref::<gtk::Switch>().map(|s| s.is_active()).or(x.downcast_ref::<gtk::CheckButton>().map(|c| c.is_active()))
        .or(x.downcast_ref::<gtk::ToggleButton>().map(|c| c.is_active()));
    let options = x.downcast_ref::<gtk::DropDown>().map(|d| {
        let all = d.model().into_iter().flat_map(|m| m.iter::<glib::Object>().flatten().collect::<Vec<_>>());
        json!({"at": d.selected(), "all": all.filter_map(|o| o.downcast::<gtk::StringObject>().ok()).map(|s| s.string().to_string()).collect::<Vec<_>>()})
    });
    let icon = x.downcast_ref::<gtk::Image>().and_then(|i| i.icon_name()).or(x.downcast_ref::<gtk::Button>().and_then(|b| b.icon_name()));
    let me = all.len();
    all.push(json!({
        "id": id(x), "type": x.type_().name(), "css": x.css_classes().iter().map(|c| c.to_string()).collect::<Vec<_>>(), "text": words(x),
        "tip": x.tooltip_text().map(String::from), "shown": x.is_mapped(), "live": x.is_sensitive(), "box": place, "on": on, "up": up,
        "options": options, "icon": icon.map(String::from), "focus": x.has_focus(), "chosen": x.state_flags().contains(gtk::StateFlags::SELECTED), "down": x.state_flags().contains(gtk::StateFlags::ACTIVE), "hover": x.state_flags().contains(gtk::StateFlags::PRELIGHT), "painted": x.downcast_ref::<crate::board_looks::Shape>().map(|s| s.paintable().is_some()), "opacity": x.opacity(), "name": x.widget_name().to_string(),
    }));
    let mut next = x.first_child();
    while let Some(c) = next {
        next = c.next_sibling();
        tell(&c, top, Some(me), all);
    }
}

fn press(x: &gtk::Widget, n: i32, button: u32) {
    if let Some(s) = x.downcast_ref::<gtk::Switch>() {
        return s.set_active(!s.is_active());
    }
    if let Some(m) = x.downcast_ref::<gtk::MenuButton>() {
        return m.popup();
    }
    if let Some(c) = x.downcast_ref::<gtk::CheckButton>() {
        return c.set_active(!c.is_active());
    }
    if let Some(b) = x.downcast_ref::<gtk::Button>().filter(|_| button == 1) {
        return b.emit_clicked();
    }
    // What a click's own gesture would be told: the one for that button.
    let clicks = x.observe_controllers().iter::<glib::Object>().flatten().filter_map(|c| c.downcast::<gtk::GestureClick>().ok()).collect::<Vec<_>>();
    let (at_x, at_y) = (x.width() as f64 / 2.0, x.height() as f64 / 2.0);
    for c in clicks.iter().filter(|c| c.button() == button || c.button() == 0) {
        c.emit_by_name::<()>("pressed", &[&n, &at_x, &at_y]);
        c.emit_by_name::<()>("released", &[&n, &at_x, &at_y]);
    }
}

fn set_text(x: &gtk::Widget, text: &str) {
    if let Some(v) = x.downcast_ref::<gtk::TextView>() {
        v.buffer().set_text(text);
    } else if let Some(e) = x.dynamic_cast_ref::<gtk::Editable>() {
        e.set_text(text);
        e.set_position(-1);
    }
}

/// As GTK draws it now, in a file.
fn snap(x: &gtk::Widget, path: &str) -> bool {
    let (paint, snap) = (gtk::WidgetPaintable::new(Some(x)), gtk::Snapshot::new());
    paint.snapshot(&snap, x.width() as f64, x.height() as f64);
    let Some(node) = snap.to_node() else { return false };
    let draw = gsk::CairoRenderer::new();
    if draw.realize(None::<&gdk::Surface>).is_err() {
        return false;
    }
    let whole = graphene::Rect::new(0.0, 0.0, x.width() as f32, x.height() as f32);
    let kept = draw.render_texture(&node, Some(&whole)).save_to_png(path).is_ok();
    draw.unrealize();
    kept
}
