//! Finding a setting by a word: its text and synonyms.
//!
//! Every word typed must match. A lone letter matches only the first letter of a
//! word (or it would be in every row); longer words match anywhere. When that
//! finds nothing, the words of a wish are let go: "how do I move the tabs to the
//! bottom" is "tabs bottom".

use std::cmp::Reverse;
use unicode_normalization::char::is_combining_mark;

const WISH: &str = "a an and are as at be by can change disable do does enable find for from get give go hide how i in is it its keep \
    make me move my of off on or put remove see seek set setting settings show stop switch that the this to turn \
    use want what where which with you your";

pub fn text_of(parts: &[&str]) -> String {
    let parts: Vec<_> = parts.iter().filter(|p| !p.is_empty()).copied().collect();
    parts.join(" ").to_lowercase()
}

/// The words of a text, without what stands between them.
fn words(text: &str) -> impl Iterator<Item = &str> {
    let part = |c: char| c == '_' || c.is_alphanumeric() && !is_combining_mark(c);
    text.split(move |c| !part(c)).filter(|w| !w.is_empty())
}

/// Whether a row's text (from text_of) has every word of the query.
pub fn matches(text: &str, query: &str) -> bool {
    let query = query.to_lowercase();
    let has = |w: &str| {
        let mut letters = w.chars();
        match (letters.next(), letters.next()) {
            (Some(one), None) => words(text).any(|s| s.starts_with(one)),
            _ => text.contains(w),
        }
    };
    query.split_whitespace().next().is_some() && query.split_whitespace().all(has)
}

/// The words that say which setting it is about.
pub fn core(query: &str) -> Vec<String> {
    let query = query.to_lowercase();
    words(&query).filter(|w| !WISH.split_whitespace().any(|x| x == *w)).map(String::from).collect()
}

/// Which of `texts` the query means, by their places.
pub fn find(texts: &[String], query: &str) -> Vec<usize> {
    let having = |q: &str| -> Vec<usize> { (0..texts.len()).filter(|i| matches(&texts[*i], q)).collect() };
    let found = having(query);
    if found.is_empty() { having(&core(query).join(" ")) } else { found }
}

/// For the address field, where most of what is typed is for the web: every word
/// that counts must begin one of the setting's own.
pub fn named(names: &[(String, String)], query: &str, most: usize) -> Vec<usize> {
    let asked = core(query);
    if asked.iter().map(|w| w.chars().count()).max().unwrap_or(0) < 3 {
        return vec![];
    }
    let mut out = vec![];
    for (i, (title, name)) in names.iter().enumerate() {
        let own: Vec<_> = words(name).collect();
        if asked.iter().all(|w| own.iter().any(|o| o.starts_with(w.as_str()))) {
            let title = title.to_lowercase();
            let first = asked.iter().filter(|w| title.split_whitespace().any(|o| o.starts_with(w.as_str()))).count();
            out.push((Reverse(first), i));
        }
    }
    out.sort();
    out.into_iter().take(most).map(|(_, i)| i).collect()
}
