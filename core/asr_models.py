"""Speech-recognition models: what is on disk, what can be downloaded, one download at a time.

The speech package fetches a model on first use with no progress and no resume; a broken connection leaves a damaged
file and "model checksum failed" at the next transcription. Here the download runs as its own job, is
verified before it replaces anything, and the Settings screen shows what is installed."""
import hashlib
import os
import threading
import urllib.request

URL_DIR = "https://cdn.chatwm.opensmodel.sberdevices.ru/GigaAM"
MB = 1024 * 1024

# id, size of the weights (bytes, as published; the download shows the exact one), checksum of the weights, languages.
# "ru": Russian and English in one model, the default. "multi": 21 languages, Kazakh, Kyrgyz and Uzbek among them.
CATALOG = [
    {"id": "v4_rnnt", "label": "GigaAM v4", "size": 486_000_000, "md5": "af1027b4fa8b306c7aa1974e4b740fe0", "langs": "ru",
     "recommended": True},
    {"id": "multilingual_v2_rnnt", "label": "GigaAM Multilingual v2", "size": 1_570_000_000, "md5": "4c24acddcf2f81d512563067b40ca36d",
     "langs": "multi"},
]
BY_ID = {m["id"]: m for m in CATALOG}
FOR_LANG = {m["langs"]: m["id"] for m in CATALOG}
VAD_FILE, VAD_MD5 = "vad.ckpt", "de4f63d34555b07278c7e3022e2b4b7f"      # the voice detector every model needs (5 MB)
# Models of earlier versions: the app no longer runs them, Settings → Storage offers to delete their files.
OLD_MODELS = ("v3_e2e_rnnt", "v3_e2e_ctc", "v3_rnnt", "v3_ctc", "v2_rnnt", "v2_ctc", "v1_rnnt", "v1_ctc",
              "multilingual_ctc", "multilingual_large_ctc")


class AsrModelError(Exception):
    pass


def files_of(model_id, root):
    """Everything the model needs: the weights, the tokenizers of its two heads, the voice detector."""
    return [os.path.join(root, model_id + ".ckpt"), *(os.path.join(root, f"{model_id}_{head}_tokenizer.model")
                                                      for head in ("raw", "e2e")), vad_path(root)]


def vad_path(root):
    return os.path.join(root, VAD_FILE)


def installed(model_id, root):
    """A file gets its final name only after its checksum passed, so being there means being whole."""
    return all(os.path.exists(p) for p in files_of(model_id, root))


def md5_of(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 * MB), b""):
            h.update(chunk)
    return h.hexdigest()


class Downloader:
    """One model download at a time, with progress; the file lands under its final name only after the checksum passes."""

    def __init__(self, root, opener=urllib.request.urlopen):
        self.root = root
        self._opener = opener
        self._lock = threading.Lock()
        self._state = None           # {model, status: downloading|verifying|done|error|cancelled, done, total, error}
        self._stop = threading.Event()
        self._thread = None

    def status(self):
        with self._lock:
            return dict(self._state) if self._state else None

    def busy(self):
        s = self.status()
        return bool(s and s["status"] in ("downloading", "verifying"))

    def start(self, model_id):
        if model_id not in BY_ID:
            raise AsrModelError("unknown model")
        if self.busy():
            raise AsrModelError("another model is being downloaded")
        self._stop.clear()
        with self._lock:
            self._state = {"model": model_id, "status": "downloading", "done": 0, "total": BY_ID[model_id]["size"], "error": None}
        self._thread = threading.Thread(target=self._run, args=(model_id,), daemon=True)
        self._thread.start()
        return self.status()

    def cancel(self):
        self._stop.set()

    def _set(self, **changes):
        with self._lock:
            if self._state:
                self._state.update(changes)

    def _run(self, model_id):
        try:
            self.fetch_all(model_id)
            self._set(status="done")
        except _Cancelled:
            self._set(status="cancelled")
        except Exception as e:
            self._set(status="error", error=str(e))

    def fetch_all(self, model_id):
        """Download what is missing, here and now (the first-run setup calls it directly)."""
        os.makedirs(self.root, exist_ok=True)
        for path in files_of(model_id, self.root):
            if not os.path.exists(path):
                self._fetch(f"{URL_DIR}/{os.path.basename(path)}", path, model_id)

    def _fetch(self, url, path, model_id):
        part = path + ".part"
        name = os.path.basename(path)
        is_weights = name == model_id + ".ckpt"
        expected = BY_ID[model_id]["md5"] if is_weights else VAD_MD5 if name == VAD_FILE else None
        with self._opener(url, timeout=60) as source, open(part, "wb") as out:
            total = int(source.headers.get("Content-Length") or 0) if hasattr(source, "headers") else 0
            if is_weights and total:
                self._set(total=total)
            done = 0
            while True:
                if self._stop.is_set():
                    out.close()
                    os.remove(part)
                    raise _Cancelled()
                chunk = source.read(1 * MB)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if is_weights:
                    self._set(done=done)
        if expected:
            if is_weights:
                self._set(status="verifying")
            if md5_of(part) != expected:
                os.remove(part)
                raise AsrModelError("The downloaded file is damaged (checksum mismatch). Please try again.")
            self._set(status="downloading")
        os.replace(part, path)


class _Cancelled(Exception):
    pass


def list_models(root, downloader=None):
    """Every model of the catalogue with what is on disk."""
    st = downloader.status() if downloader else None
    out = []
    for m in CATALOG:
        weights = files_of(m["id"], root)[0]
        entry = {k: m[k] for k in ("id", "label", "size", "langs")}
        entry.update(recommended=bool(m.get("recommended")), installed=installed(m["id"], root),
                     size_on_disk=os.path.getsize(weights) if os.path.exists(weights) else 0)
        if st and st["model"] == m["id"] and st["status"] in ("downloading", "verifying"):
            entry["download"] = st
        out.append(entry)
    return out


def _remove(paths):
    removed = 0
    for p in paths:
        for path in (p, p + ".part"):
            if os.path.exists(path):
                os.remove(path)
                removed += 1
    return removed


def delete_model(model_id, root):
    """The model's own files; the voice detector stays, the other model needs it."""
    if model_id not in BY_ID:
        raise AsrModelError("unknown model")
    return _remove(files_of(model_id, root)[:-1])


def old_files(root):
    """Files of the models earlier versions used."""
    names = [m + suffix for m in OLD_MODELS for suffix in (".ckpt", "_tokenizer.model", ".ckpt.part")]
    return [p for p in (os.path.join(root, n) for n in names) if os.path.exists(p)]
