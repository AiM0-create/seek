//! What each tab's page holds in memory. WebKit doesn't say which process is
//! whose, so each page is asked, and a small helper in its process answers
//! (page-helper). Without the helper nobody answers.

use gtk::glib::{self, clone};
use std::rc::Rc;
use std::time::Duration;
use webkit::prelude::*;

use crate::held::Held;
use crate::tab::Tab;

const NAME: &str = "seek-memory";
const WAIT: Duration = Duration::from_millis(1500); // a page that hangs doesn't answer

/// (tab, its process, MB) of those that are awake and answered. Two with the same
/// process share it, and the MB.
pub async fn ask(tabs: Vec<Rc<Tab>>) -> Vec<(Rc<Tab>, u64, f64)> {
    let got = Rc::new(Held::<Vec<(Rc<Tab>, u64, f64)>>::default());
    let asked: Vec<_> = tabs.into_iter().filter_map(|tab| tab.view().map(|v| (tab, v))).map(|(tab, view)| {
        glib::spawn_future_local(clone!(#[strong] got, async move {
            let said = view.send_message_to_page_future(&webkit::UserMessage::new(NAME, None)).await;
            let said = said.ok().and_then(|m| m.parameters()).and_then(|p| p.get::<(u64, u64)>());
            if let Some((process, kb)) = said.filter(|s| s.1 > 0) {
                got.update(|all| all.push((tab, process, kb as f64 / 1024.0)));
            }
        }))
    }).collect();
    let _ = glib::future_with_timeout(WAIT, async {
        for one in asked {
            let _ = one.await;
        }
    }).await;
    got.get()
}

pub fn there() -> bool {
    crate::shield::beside("page-helper/target/release/libseek_page.so").is_some()
}

pub fn text(mb: f64) -> String {
    if mb >= 1000.0 { format!("{:.1} GB", mb / 1024.0) } else { format!("{mb:.0} MB") }
}
