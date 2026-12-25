"""Translation into English without any AI key: small translation models (Helsinki-NLP's OPUS-MT, converted to
ONNX by Xenova, about 110 MB per language) run on the computer itself, like the meaning match (app/meaning.py).

A translation model only translates: it can't add points or follow instructions in the text, so it is the
first choice for job postings. Each line is translated sentence by sentence; a sentence already in English is
kept as it is. The models are fetched once into the shared Hugging Face cache (never into the data folder, which
is synced) and freed after each run (`unload`), so the server's memory stays small.
"""
import gc
import json
import re

from .config import log

# One model per language where one exists; the multilingual model for the rest.
MODELS = {lang: f"Xenova/opus-mt-{lang}-en" for lang in ("de", "fr", "nl", "es", "it", "pl", "sv", "da", "fi")}
ANY = "Xenova/opus-mt-mul-en"
BATCH = 8           # sentences translated together
MAX_TOKENS = 256    # a sentence is cut at this length (a posting's sentences are far shorter)

_loaded: dict[str, "Model"] = {}


class Model:
    def __init__(self, repo: str):
        import numpy as np
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer
        get = lambda f: hf_hub_download(repo, f)
        opt = ort.SessionOptions()
        opt.intra_op_num_threads = 1
        self.np = np
        self.enc = ort.InferenceSession(get("onnx/encoder_model_quantized.onnx"), opt, providers=["CPUExecutionProvider"])
        self.dec = ort.InferenceSession(get("onnx/decoder_model_merged_quantized.onnx"), opt, providers=["CPUExecutionProvider"])
        spec = json.load(open(get("tokenizer.json"), encoding="utf-8"))
        spec["normalizer"] = None  # an empty "Precompiled" step, which the tokenizers library refuses
        self.tok = Tokenizer.from_str(json.dumps(spec))
        cfg = json.load(open(get("config.json"), encoding="utf-8"))
        self.start, self.eos, self.pad = cfg["decoder_start_token_id"], cfg["eos_token_id"], cfg["pad_token_id"]
        self.layers, self.heads = cfg["decoder_layers"], cfg["decoder_attention_heads"]
        self.head_dim = cfg["d_model"] // self.heads
        self.outputs = [o.name for o in self.dec.get_outputs()]

    def translate(self, sentences: list[str]) -> list[str]:
        """Greedy decoding with the decoder's cache: the most likely English word, one at a time."""
        np = self.np
        ids_list = [self.tok.encode(s).ids[:MAX_TOKENS] for s in sentences]
        b, width = len(ids_list), max(map(len, ids_list))
        ids = np.full((b, width), self.pad, dtype=np.int64)
        mask = np.zeros((b, width), dtype=np.int64)
        for i, row in enumerate(ids_list):
            ids[i, :len(row)], mask[i, :len(row)] = row, 1
        hidden = self.enc.run(None, {"input_ids": ids, "attention_mask": mask})[0]
        past = {f"past_key_values.{n}.{part}.{kv}": np.zeros((b, self.heads, 0, self.head_dim), dtype=np.float32)
                for n in range(self.layers) for part in ("decoder", "encoder") for kv in ("key", "value")}
        current = np.full((b, 1), self.start, dtype=np.int64)
        out, done = [[] for _ in range(b)], np.zeros(b, dtype=bool)
        for step in range(int(width * 1.5) + 10):
            res = dict(zip(self.outputs, self.dec.run(None, {
                "encoder_attention_mask": mask, "input_ids": current, "encoder_hidden_states": hidden,
                "use_cache_branch": np.array([step > 0]), **past})))
            logits = res["logits"][:, -1, :]
            logits[:, self.pad] = -1e9
            nxt = logits.argmax(-1)
            for i in range(b):
                if not done[i]:
                    if nxt[i] == self.eos:
                        done[i] = True
                    else:
                        out[i].append(int(nxt[i]))
            if done.all():
                break
            for k in past:
                if step == 0 or ".decoder." in k:  # the encoder's part of the cache is fixed after the first step
                    past[k] = res[k.replace("past_key_values", "present")]
            current = nxt.reshape(b, 1).astype(np.int64)
        return [self.tok.decode(o, skip_special_tokens=True).strip() for o in out]


def available() -> bool:
    try:
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
        return True
    except ImportError:
        return False


def _model(lang: str) -> Model:
    repo = MODELS.get(lang, ANY)
    if repo not in _loaded:
        log.info("Loading the %s translation model (%s)", lang, repo)
        _loaded[repo] = Model(repo)
    return _loaded[repo]


def unload() -> None:
    _loaded.clear()
    gc.collect()


LEAD = re.compile(r"^(\s*(?:[-–•*·▪●◦]|\d+[.)])?\s*)(.*?)(\s*)$", re.S)  # a list mark stays as it is


def _english(sentence: str, lang: str) -> bool:
    """Already English: more English common words than the posting's own language."""
    from .translate import WORDS
    words = re.findall(r"[a-zà-öø-ÿ]+", sentence.lower())
    en, own = sum(w in WORDS["en"] for w in words), sum(w in WORDS.get(lang, ()) for w in words)
    return en >= 2 and en > own


def translate(text: str, lang: str) -> str:
    """`text` (in `lang`) in English, line by line and sentence by sentence; line breaks and list marks are kept."""
    pieces = []  # (lead, sentence, trail) per sentence, with "\n" entries between lines
    for line in (text or "").split("\n"):
        if pieces:
            pieces.append(None)
        for part in re.split(r"(?<=[.!?:;])\s+(?=\S)", line):
            m = LEAD.match(part)
            pieces.append((m.group(1), m.group(2), m.group(3)))
    todo = [p[1] for p in pieces if p and re.search(r"[^\W\d_]", p[1]) and not _english(p[1], lang)]
    model, done = _model(lang), {}
    for i in range(0, len(todo), BATCH):
        batch = [s for s in dict.fromkeys(todo[i:i + BATCH]) if s not in done]
        if batch:
            done.update(zip(batch, model.translate(batch)))
    out, line = [], []
    for p in pieces:
        if p is None:
            out.append(" ".join(line))
            line = []
        else:
            line.append(f"{p[0]}{done.get(p[1], p[1])}{p[2]}".strip() if p[1] else p[0].strip())
    out.append(" ".join(line))
    return "\n".join(out)
