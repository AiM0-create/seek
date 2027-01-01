//! Translating pages: which language a page is in, and which of Mozilla's files
//! turn it into another.

use serde_json::Value;

pub const INDEX: &str = "https://firefox.settings.services.mozilla.com/v1/buckets/main/collections/translations-models-v2/records";
pub const FILES: &str = "https://firefox-settings-attachments.cdn.mozilla.net/";
/// The engine (Bergamot, MPL 2.0) goes with seek/bergamot.js: both are its version 3.0.
pub const ENGINE: &str = "main-workspace/translations-wasm/05082c31-aee8-4249-9e01-c1865afd7520.wasm";
pub const ENGINE_SUM: &str = "a3a89d9ad0a4ed8f27bf3e403701b23f5709816f6376438503f2fa5b0182c2dc";
pub const ENGINE_BYTES: u64 = 4_960_506;

/// (code, name, words its texts are full of, where the letters don't tell it)
pub const LANGUAGES: &[(&str, &str, &str)] = &[
    ("af", "Afrikaans", "die en van het nie is vir dat met wat ook was hulle"),
    ("ar", "Arabic", ""),
    ("az", "Azerbaijani", "və bir bu üçün ilə də olan edir onun olaraq"),
    ("be", "Belarusian", ""),
    ("bg", "Bulgarian", ""),
    ("bn", "Bengali", ""),
    ("bs", "Bosnian", ""),
    ("ca", "Catalan", "el la els les i de que per amb una és dels als més aquest"),
    ("cs", "Czech", "se na je že jsou pro ale jako který být podle také nebo"),
    ("da", "Danish", "og i at det er en den til af på som med ikke der blev"),
    ("de", "German", "der die und das ist nicht mit ein eine für von auf den dem sich auch"),
    ("el", "Greek", ""),
    ("en", "English", "the and of to in is that for with was are this from you not"),
    ("es", "Spanish", "el la los las de que y en un una por con para del más como"),
    ("et", "Estonian", "ja on ei et see oli ka kui mis oma aga või selle"),
    ("eu", "Basque", "eta da ez bat du dira zen ere izan dute baina"),
    ("fa", "Persian", ""),
    ("fi", "Finnish", "ja on ei että se oli myös hän ovat kuin mutta joka"),
    ("fr", "French", "le la les des et est une dans pour que qui pas sur du au avec"),
    ("gl", "Galician", "o a os as de que e en un unha por con para do da non máis"),
    ("gu", "Gujarati", ""),
    ("he", "Hebrew", ""),
    ("hi", "Hindi", ""),
    ("hr", "Croatian", "i je u se na da su za od koji nije kao što bi"),
    ("hu", "Hungarian", "a az és hogy nem egy is volt meg ez csak már mint"),
    ("id", "Indonesian", "yang dan di dengan untuk dari ini itu pada tidak dalam adalah akan"),
    ("is", "Icelandic", "og að er sem við til það ekki var með fyrir um"),
    ("it", "Italian", "il di che la è per un una non con del della sono nel gli"),
    ("ja", "Japanese", ""),
    ("kn", "Kannada", ""),
    ("ko", "Korean", ""),
    ("lt", "Lithuanian", "ir yra kad su bet tai kaip iš buvo ne dėl taip"),
    ("lv", "Latvian", "un ir ar ka par no uz kas tas bija arī lai"),
    ("ml", "Malayalam", ""),
    ("mr", "Marathi", ""),
    ("ms", "Malay", "yang dan di dengan untuk dari ini itu pada tidak dalam ialah boleh"),
    ("nb", "Norwegian", "og i at det er en den til av på som med ikke har ble"),
    ("nl", "Dutch", "de het een en van is dat op te zijn met voor niet aan ook"),
    ("nn", "Norwegian Nynorsk", "og i at det er ein den til av på som med ikkje har vart"),
    ("pl", "Polish", "i w na z się jest że do nie to jak przez oraz dla"),
    ("pt", "Portuguese", "o a os as de que e em um uma para com não por do da mais"),
    ("ro", "Romanian", "și în de la cu a fost pe care este un o nu din pentru"),
    ("ru", "Russian", ""),
    ("sk", "Slovak", "sa na je že sú pre ale ako ktorý byť podľa aj alebo"),
    ("sl", "Slovenian", "in je se na za da so z ki v ne tudi pa kot"),
    ("sq", "Albanian", "dhe të në një për me është që nga nuk së i"),
    ("sr", "Serbian", ""),
    ("sv", "Swedish", "och i att det är en den till av på som med inte har för"),
    ("ta", "Tamil", ""),
    ("te", "Telugu", ""),
    ("th", "Thai", ""),
    ("tl", "Tagalog", "ang ng sa na mga at ay ito si para hindi kung"),
    ("tr", "Turkish", "ve bir bu için ile da de olarak çok olan daha gibi"),
    ("ug", "Uyghur", ""),
    ("uk", "Ukrainian", ""),
    ("ur", "Urdu", ""),
    ("vi", "Vietnamese", "và của là có được cho không một trong người với các"),
    ("zh-Hans", "Chinese", ""),
    ("zh-Hant", "Traditional Chinese", ""),
];

pub fn name(code: &str) -> &str {
    LANGUAGES.iter().find(|l| l.0 == code).map_or(code, |l| l.1)
}

/// A language as a page or the system writes it ("pt-BR", "hi_IN"), as it is here.
pub fn known(tag: &str) -> Option<&'static str> {
    let tag = tag.trim().replace('_', "-").to_lowercase();
    let base = match tag.split(['-', '.', '@']).next()? {
        "zh" if ["hant", "tw", "hk", "mo"].iter().any(|t| tag.contains(t)) => "zh-Hant",
        "zh" => "zh-Hans",
        "no" => "nb",
        "iw" => "he",
        "fil" => "tl",
        "in" => "id",
        b => b,
    };
    LANGUAGES.iter().map(|l| l.0).find(|c| *c == base)
}

pub fn right_to_left(code: &str) -> bool {
    ["ar", "fa", "he", "ug", "ur"].contains(&code)
}

const FEWEST: usize = 40; // letters it takes to tell

/// The language of some of a page's text. What the page says of itself settles what
/// the words leave open, and no more: many a page says "en" and isn't.
pub fn language_of(text: &str, said: &str) -> Option<&'static str> {
    let said = known(said);
    let letters: Vec<char> = text.chars().filter(|c| c.is_alphabetic()).collect();
    if letters.len() < FEWEST {
        return said;
    }
    let among = |from: u32, to: u32| letters.iter().filter(|c| (from..=to).contains(&(**c as u32))).count();
    let has = |all: &str| letters.iter().filter(|c| all.contains(**c)).count();
    let most = letters.len() / 3;
    let one_of = |all: &[&'static str], guess: &'static str| Some(said.filter(|s| all.contains(s)).unwrap_or(guess));
    if among(0x3040, 0x30ff) > letters.len() / 20 {
        return Some("ja");
    }
    if among(0x4e00, 0x9fff) > most {
        let old = has("這個們國來時後會說對發學過還進開關東車");
        let new = has("这个们国来时后会说对发学过还进开关东车");
        return if old == new { one_of(&["zh-Hans", "zh-Hant"], "zh-Hans") } else { Some(if old > new { "zh-Hant" } else { "zh-Hans" }) };
    }
    for (from, to, code) in [
        (0xac00, 0xd7a3, "ko"), (0x370, 0x3ff, "el"), (0x590, 0x5ff, "he"), (0xe00, 0xe7f, "th"), (0x980, 0x9ff, "bn"), (0xa80, 0xaff, "gu"),
        (0xb80, 0xbff, "ta"), (0xc00, 0xc7f, "te"), (0xc80, 0xcff, "kn"), (0xd00, 0xd7f, "ml"),
    ] {
        if among(from, to) > most {
            return Some(code);
        }
    }
    let words: Vec<String> = text.split(|c: char| !(c.is_alphabetic() || ('\u{900}'..='\u{97f}').contains(&c))).filter(|w| !w.is_empty()).map(str::to_lowercase).collect();
    let count = |list: &str| words.iter().filter(|w| list.split(' ').any(|l| l == *w)).count();
    if among(0x900, 0x97f) > most {
        let (hi, mr) = (count("है के में की से और का को हैं"), count("आहे आणि च्या या आहेत होते तो ही"));
        return if hi == mr { one_of(&["hi", "mr"], "hi") } else { Some(if mr > hi { "mr" } else { "hi" }) };
    }
    if among(0x600, 0x6ff) > most {
        if has("ۇۆۈېە") > letters.len() / 30 {
            return Some("ug");
        }
        if has("ٹڈڑےں") > letters.len() / 60 {
            return Some("ur");
        }
        return Some(if has("پچژگیک") > letters.len() / 30 { "fa" } else { "ar" });
    }
    if among(0x400, 0x4ff) > most {
        return match (has("ў"), has("іїєґ"), has("ђјљњћџ"), has("ыэё"), has("ъ")) {
            (w, ..) if w > 0 => Some("be"),
            (_, i, ..) if i > letters.len() / 60 => Some("uk"),
            (_, _, j, ..) if j > letters.len() / 80 => Some("sr"),
            (_, _, _, y, _) if y > letters.len() / 200 => Some("ru"),
            (.., hard) if hard > letters.len() / 150 => Some("bg"),
            _ => one_of(&["ru", "bg", "uk", "be", "sr"], "ru"),
        };
    }
    let mut found: Vec<(usize, &'static str)> = LANGUAGES.iter().filter(|l| !l.2.is_empty()).map(|l| (count(l.2), l.0)).collect();
    found.sort_by_key(|f| std::cmp::Reverse(f.0));
    let (best, code) = found[0];
    let own = said.and_then(|s| found.iter().find(|f| f.1 == s)).map_or(0, |f| f.0);
    if best * 20 < words.len() || own * 5 >= best * 4 {
        return said; // too little to go by, or it is what the page says
    }
    (best * 4 > found[1].0 * 5).then_some(code).or(said)
}

/// One file of a model, and what it must be.
#[derive(Clone, Debug, PartialEq)]
pub struct File {
    /// model, lex, vocab, srcvocab or trgvocab
    pub kind: String,
    pub name: String,
    pub url: String,
    pub bytes: u64,
    pub sum: String,
    pub open_bytes: usize,
    pub open_sum: String,
}

/// The pairs that lead from one language to the other: all go by way of English.
pub fn route(from: &str, to: &str) -> Vec<(String, String)> {
    let pair = |a: &str, b: &str| (a.to_string(), b.to_string());
    match (from, to) {
        (a, b) if a == b => vec![],
        (_, "en") | ("en", _) => vec![pair(from, to)],
        _ => vec![pair(from, "en"), pair("en", to)],
    }
}

/// The files of a pair: the newest finished version, else the newest there is.
pub fn files(index: &Value, from: &str, to: &str) -> Vec<File> {
    let text = |r: &Value, key: &str| r[key].as_str().unwrap_or("").to_string();
    let of_pair = |r: &&Value| r["sourceLanguage"] == from && r["targetLanguage"] == to && r["attachment"]["location"].is_string();
    let all: Vec<&Value> = index["data"].as_array().into_iter().flatten().filter(of_pair).collect();
    let rank = |r: &Value| {
        let version = text(r, "version");
        let done = version.chars().all(|c| c.is_ascii_digit() || c == '.');
        let numbers: Vec<u32> = version.split('.').map(|n| n.chars().take_while(char::is_ascii_digit).collect::<String>().parse().unwrap_or(0)).collect();
        (done, numbers)
    };
    let Some(best) = all.iter().max_by_key(|r| rank(r)) else { return vec![] };
    let (version, made) = (text(best, "version"), text(best, "architecture"));
    let of_it = all.iter().filter(|r| text(r, "version") == version && text(r, "architecture") == made);
    let files: Vec<File> = of_it.map(|r| File {
        kind: text(r, "fileType"),
        name: text(r, "name"),
        url: format!("{FILES}{}", text(&r["attachment"], "location")),
        bytes: r["attachment"]["size"].as_u64().unwrap_or(0),
        sum: text(&r["attachment"], "hash"),
        open_bytes: r["decompressedSize"].as_u64().unwrap_or(0) as usize,
        open_sum: text(r, "decompressedHash"),
    }).collect();
    let has = |kind: &str| files.iter().any(|f| f.kind == kind);
    let whole = has("model") && (has("vocab") || has("srcvocab") && has("trgvocab"));
    let safe = files.iter().all(|f| ["model", "lex", "vocab", "srcvocab", "trgvocab"].contains(&f.kind.as_str()) && !f.sum.is_empty() && !f.open_sum.is_empty());
    if whole && safe { files } else { vec![] }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn tells_languages() {
        for (text, said, is) in [
            ("Le cheval est un grand mammifère herbivore et les hommes l'élèvent dans des écuries pour la course.", "en", Some("fr")),
            ("The horse is a large mammal and people have ridden it for thousands of years.", "fr", Some("en")),
            ("ताजमहल भारत के आगरा शहर में यमुना नदी के दक्षिण तट पर एक सफेद संगमरमर का मकबरा है।", "", Some("hi")),
            ("ताजमहाल हा भारतातील आग्रा शहरात यमुना नदीच्या काठावर आहे आणि तो प्रसिद्ध आहे", "", Some("mr")),
            ("Москва — столица России, крупнейший по численности населения город страны и её субъект", "", Some("ru")),
            ("Київ — столиця та найбільше місто України, розташоване на річці Дніпро", "", Some("uk")),
            ("東京は日本の首都であり、世界最大の都市圏の一つです。人口は約千四百万人で、多くの観光客が訪れる。", "", Some("ja")),
            ("北京是中华人民共和国的首都，这个城市有很多历史，时间很长，发展也很快，人们来这里学习，还有很多外国人来旅游和工作。", "", Some("zh-Hans")),
            ("Home", "de-AT", Some("de")),
            ("Home", "", None),
            ("Der Hund ist nicht mit der Katze auf dem Dach, und das ist für die Nachbarn auch eine Freude.", "", Some("de")),
            ("O gato não está em casa, mas a porta do jardim está aberta para que ele entre com mais calma.", "pt-BR", Some("pt")),
            ("El gobierno anunció que la reforma de las pensiones se votará en el verano, por más que los sindicatos se opongan.", "es", Some("es")),
        ] {
            assert_eq!(language_of(text, said), is, "{text}");
        }
        assert_eq!((known("zh-TW"), known("no"), known("pt_BR.UTF-8"), known("xx")), (Some("zh-Hant"), Some("nb"), Some("pt"), None));
    }

    #[test]
    fn finds_files() {
        let one = |kind: &str, version: &str| json!({"sourceLanguage": "fr", "targetLanguage": "en", "fileType": kind, "version": version, "architecture": "tiny",
            "name": kind, "decompressedSize": 9, "decompressedHash": "b", "attachment": {"location": format!("{kind}-{version}"), "size": 5, "hash": "a"}});
        let index = json!({"data": [one("model", "3.0"), one("vocab", "3.0"), one("lex", "3.0"), one("model", "3.1"), one("vocab", "3.1"), one("model", "4.0a1"), one("vocab", "4.0a1")]});
        let got = files(&index, "fr", "en");
        assert_eq!(got.iter().map(|f| f.url.trim_start_matches(FILES)).collect::<Vec<_>>(), ["model-3.1", "vocab-3.1"]);
        assert!(files(&index, "en", "fr").is_empty());
        assert_eq!(route("fr", "hi").len(), 2);
    }
}
