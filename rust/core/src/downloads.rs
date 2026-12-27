//! What is remembered of downloads (downloads.json).

use serde_json::{json, Value};

pub const KEEP: usize = 50;

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum State {
    Underway,
    Done,
    Failed,
    Stopped,
}

impl State {
    pub fn name(self) -> &'static str {
        match self {
            Self::Underway => "underway",
            Self::Done => "done",
            Self::Failed => "failed",
            Self::Stopped => "stopped",
        }
    }
}

#[derive(Clone, Debug)]
pub struct Item {
    pub url: String,
    pub name: String,
    pub path: String,
    pub state: State,
    pub size: f64,
    pub when: f64,
    /// Whose sign-ins it was fetched with.
    pub profile: String,
    /// The page's it was started from: files often come from elsewhere.
    pub site: String,
}

impl Item {
    pub fn record(&self) -> Value {
        let whole = |n: f64| if n.fract() == 0.0 && n.abs() < 9e15 { json!(n as i64) } else { json!(n) };
        json!({"url": self.url, "name": self.name, "path": self.path, "state": self.state.name(), "size": whole(self.size),
               "when": whole(self.when), "profile": self.profile, "site": self.site})
    }
}

/// Read back without trusting the file.
pub fn parse(stored: Option<&Value>) -> Vec<Item> {
    let item = |r: &Value| {
        let text = |key: &str| r[key].as_str().map(String::from);
        Some(Item {
            url: text("url")?,
            name: text("name")?,
            path: text("path")?,
            state: match r["state"].as_str() {
                Some("done") => State::Done,
                Some("failed") => State::Failed,
                _ => State::Stopped, // under way when Seek went: it went with it
            },
            size: r["size"].as_f64().unwrap_or(0.0),
            when: r["when"].as_f64().filter(|w| *w != 0.0).unwrap_or(1.0),
            profile: text("profile").unwrap_or_default(),
            site: text("site").unwrap_or_default(),
        })
    };
    stored.and_then(Value::as_array).into_iter().flatten().filter_map(item).take(KEEP).collect()
}

pub fn size_text(n: f64) -> String {
    let mut n = n;
    for unit in ["bytes", "KB", "MB", "GB"] {
        if n < 1000.0 || unit == "GB" {
            let whole = unit == "bytes" || unit == "KB" || n >= 100.0;
            return if whole { format!("{n:.0} {unit}") } else { format!("{n:.1} {unit}") };
        }
        n /= 1000.0;
    }
    String::new()
}
