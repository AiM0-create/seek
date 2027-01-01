// The translator's process (`seek --translate`): Mozilla's engine in a bare JavaScript
// context, with no page and no network. What it gets is a list of texts, marked up
// with <b data-i="1"> where a page's links and bold words are; they come back in
// their places.
var performance = { now: () => Date.now() };
var console = { log() {}, warn() {}, error() {} };
var engine, service, state = "";
const models = [];

function begin(wasm) {
  engine = loadBergamot({
    INITIAL_MEMORY: 41943040,
    wasmBinary: wasm.buffer,
    print() {},
    printErr() {},
    onRuntimeInitialized() { state = "ready"; },
    onAbort() { state = "failed"; },
  });
}

function aligned(bytes, to) {
  const memory = new engine.AlignedMemory(bytes.length, to);
  memory.getByteArrayView().set(bytes);
  return memory;
}

function learn(from, to, whole, files) {
  const words = new engine.AlignedMemoryList();
  for (const kind of ["vocab", "srcvocab", "trgvocab"]) if (files[kind]) words.push_back(aligned(files[kind], 64));
  const how = {
    "beam-size": "1", normalize: "1.0", "word-penalty": "0", "max-length-break": "128", "mini-batch-words": "1024", workspace: "128",
    "max-length-factor": "2.0", "skip-cost": "true", "cpu-threads": "0", quiet: "true", "quiet-translation": "true",
    "gemm-precision": whole ? "int8shiftAll" : "int8shiftAlphaAll", alignment: "soft",
  };
  const text = "\n" + Object.entries(how).map(([k, v]) => `            ${k}: ${v}\n`).join("") + "            ";
  models.push(new engine.TranslationModel(from, to, text, aligned(files.model, 256), files.lex ? aligned(files.lex, 64) : null, words, null));
}

function translate(texts) {
  service ||= new engine.BlockingService({ cacheSize: 0 });
  const asked = new engine.VectorString(), options = new engine.VectorResponseOptions();
  for (const text of JSON.parse(texts)) {
    asked.push_back(text);
    options.push_back({ qualityScores: false, alignment: true, html: true });
  }
  const said = models.length > 1 ? service.translateViaPivoting(models[0], models[1], asked, options) : service.translate(models[0], asked, options);
  const out = [];
  for (let i = 0; i < said.size(); i++) out.push(said.get(i).getTranslatedText());
  said.delete();
  asked.delete();
  options.delete();
  return JSON.stringify(out);
}
