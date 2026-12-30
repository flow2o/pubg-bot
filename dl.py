"""Video va audio yuklash dvigateli: YouTube, Instagram, TikTok (faqat ochiq linklar).

- Manbadagi eng yuqori sifat; video qayta kodlanmaydi (audio+video faqat birlashtiriladi).
- Yuklash bloklovchi, UI qatlami uni asyncio.to_thread orqali chaqiradi.
- Har ish alohida vaqtinchalik papkada; chaqiruvchi cleanup() qiladi.
"""
import glob
import json
import logging
import os
import secrets
import shutil
import subprocess
import tempfile
import time

from dl_meta import (Quality, classify, detect_url, normalize_url, parse_qualities, pick_auto,  # noqa: F401
                     platform_name, redact, title_and_text, TRANSIENT)
from dl_queue import Cooldown, TTLCache

log = logging.getLogger("dl")


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        log.warning("%s noto'g'ri qiymat, standart %s ishlatiladi", name, default)
        return default


ENABLED = os.getenv("DL_ENABLED", "1") != "0"
MAX_MB = min(_int("DL_MAX_MB", 50), 50)            # bulutdagi Bot API chegarasi
MAX_BYTES = MAX_MB * 1024 * 1024
BIG_MAX_MB = min(_int("DL_BIG_MAX_MB", 2000), 2000)  # Premium bo'lmagan akkaunt chegarasi
BIG_MAX_BYTES = BIG_MAX_MB * 1024 * 1024
FRAGMENTS = max(1, min(_int("DL_FRAGMENT_WORKERS", 4), 16))
TIMEOUT = _int("DL_DOWNLOAD_TIMEOUT", 600)
MIN_FREE_MB = _int("DL_MIN_FREE_MB", 200)
TMP_ROOT = os.getenv("DL_TMP_DIR") or os.path.join(tempfile.gettempdir(), "pubg_dl")
KEY_TTL = 24 * 3600
RETRIES = 2
MIN_GAP = 1.0  # bitta platformaga metadata so'rovlari oralig'i (soniya)

meta_cache = TTLCache(_int("DL_METADATA_CACHE_TTL", 3600), 200)
cooldown = Cooldown()
_last_request: dict[str, float] = {}
_sleep = time.sleep


class DlError(Exception):
    """Foydalanuvchiga ko'rsatiladigan, tushunarli xato."""

    def __init__(self, message: str, code: str = "unknown") -> None:
        super().__init__(message)
        self.code = code


class TooBig(DlError):
    def __init__(self, message: str) -> None:
        super().__init__(message, "too_big")


class Cancelled(DlError):
    def __init__(self, message: str = "Bekor qilindi.") -> None:
        super().__init__(message, "cancelled")


class Progress:
    """Yuklash holati. Yuklovchi oqimi yozadi, UI o'qiydi. cancel() ishni to'xtatadi."""

    def __init__(self) -> None:
        self.stage = "start"  # queue | start | download | merge | upload
        self.pct = 0.0
        self.speed = 0.0
        self.done = 0
        self.total = 0
        self.cancelled = False
        self.cap = 0
        self.deadline = 0.0
        self.abort: DlError | None = None
        self._files: dict[str, int] = {}
        self._up: tuple[float, int] | None = None

    def cancel(self) -> None:
        self.cancelled = True

    def check(self) -> None:
        if self.cancelled:
            self.abort = Cancelled()
        elif self.deadline and time.monotonic() > self.deadline:
            self.abort = DlError("Yuklash juda uzoq davom etdi va to'xtatildi.", "timeout")
        elif self.cap and sum(self._files.values()) > self.cap:
            self.abort = TooBig(f"Fayl {self.cap // 1048576} MB dan katta.")
        if self.abort:
            raise self.abort

    def ydl_hook(self, d: dict) -> None:
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            self.stage = "download"
            self.done, self.total = done, int(total)
            self.pct = min(done * 100.0 / total, 100.0) if total else 0.0
            self.speed = float(d.get("speed") or 0.0)
            self._files[d.get("filename") or ""] = done
        elif status == "finished":
            self.stage = "merge"
        self.check()

    def upload_cb(self, sent: int, total: int) -> None:
        now = time.monotonic()
        if self.stage != "upload" or self._up is None:
            self.stage, self._up = "upload", (now, sent)
        elapsed = now - self._up[0]
        self.speed = (sent - self._up[1]) / elapsed if elapsed > 0.5 else 0.0
        self.done, self.total = sent, total
        self.pct = (sent * 100.0 / total) if total else 0.0
        if self.cancelled:
            raise Cancelled()


# ---------- qisqa kalitlar: callback_data ga URL sig'maydi ----------
_KEYS: dict[str, tuple[str, float]] = {}


def remember(url: str) -> str:
    now = time.time()
    for k in [k for k, (_, t) in _KEYS.items() if now - t > KEY_TTL]:
        _KEYS.pop(k, None)
    for k, (u, _) in _KEYS.items():
        if u == url:
            _KEYS[k] = (url, now)
            return k
    key = secrets.token_urlsafe(8)
    _KEYS[key] = (url, now)
    return key


def recall(key: str) -> str | None:
    item = _KEYS.get(key)
    if not item:
        return None
    if time.time() - item[1] > KEY_TTL:
        _KEYS.pop(key, None)
        return None
    return item[0]


# ---------- vaqtinchalik fayllar ----------
def _new_tmp(prefix: str) -> str:
    os.makedirs(TMP_ROOT, mode=0o700, exist_ok=True)
    return tempfile.mkdtemp(prefix=prefix, dir=TMP_ROOT)


def cleanup(tmp: str | None) -> None:
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)


def sweep_tmp() -> int:
    """Bot qulab tushganda qolgan papkalarni ishga tushishda tozalaydi."""
    old = glob.glob(os.path.join(TMP_ROOT, "dl*"))
    for p in old:
        shutil.rmtree(p, ignore_errors=True)
    return len(old)


def free_bytes() -> int:
    os.makedirs(TMP_ROOT, mode=0o700, exist_ok=True)
    return shutil.disk_usage(TMP_ROOT).free


def health() -> list[str]:
    warns = []
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            warns.append(f"{tool} topilmadi: yuqori sifat va MP3 ishlamaydi.")
    try:
        import yt_dlp  # noqa: F401
    except ImportError:
        warns.append("yt-dlp o'rnatilmagan.")
    if not (shutil.which("deno") or shutil.which("node")):
        warns.append("JS runtime (deno) yo'q: YouTube sifatlarining bir qismi ko'rinmasligi mumkin.")
    return warns


# ---------- yt-dlp ----------
class _QuietLogger:
    def debug(self, msg):
        pass

    def warning(self, msg):
        log.info("yt-dlp: %s", redact(str(msg)))

    def error(self, msg):
        log.warning("yt-dlp: %s", redact(str(msg)))


def _ydl_opts(out_dir: str, fmt: str, audio: bool = False, progress: Progress | None = None) -> dict:
    opts = {
        "outtmpl": os.path.join(out_dir, "%(id).80s.%(ext)s"),
        "format": fmt,
        "noplaylist": True,
        "playlist_items": "1",        # Instagram karuseli: faqat birinchi video
        "quiet": True,
        "no_warnings": True,
        "logger": _QuietLogger(),
        "socket_timeout": 30,
        "retries": 3,
        "fragment_retries": 3,
        "concurrent_fragment_downloads": FRAGMENTS,
        "merge_output_format": "mp4/mkv",
        # "generic" extractor o'chiq: begona/ichki manzilga so'rov ketmaydi (SSRF)
        "allowed_extractors": [r"youtube.*", r"instagram.*", r"tiktok.*", r"vm\.tiktok"],
    }
    if shutil.which("node") and not shutil.which("deno"):
        opts["js_runtimes"] = {"node": {}}
    if progress is not None:
        opts["progress_hooks"] = [progress.ydl_hook]
    if audio:
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]
    return opts


def _run_ydl(url: str, opts: dict, download: bool = True) -> dict:
    """yt-dlp chaqiruvi (testlarda almashtiriladi)."""
    import yt_dlp  # lazy: boshqa modullar yt-dlp siz ham ishlasin

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=download)
    info = info or {}
    if info.get("entries") is not None:
        entries = [e for e in info["entries"] if e]
        if not entries:
            raise RuntimeError("no video")
        info = {**entries[0], "description": entries[0].get("description") or info.get("description")}
    return info


def _call(url: str, opts: dict, download: bool, progress: Progress | None = None) -> dict:
    """Cooldown, qayta urinish va xatolarni tasniflash bilan yt-dlp chaqiruvi."""
    platform = platform_name(url)
    wait = cooldown.left(platform)
    if wait:
        raise DlError(f"{platform} vaqtincha cheklov qo'ygan. {wait} soniyadan keyin urining.", "rate")
    gap = MIN_GAP - (time.monotonic() - _last_request.get(platform, -1e9))
    if gap > 0:
        _sleep(gap)
    for attempt in range(RETRIES + 1):
        _last_request[platform] = time.monotonic()
        try:
            info = _run_ydl(url, opts, download)
            if progress and progress.abort:
                raise progress.abort
            cooldown.ok(platform)
            return info
        except DlError:
            raise
        except Exception as e:
            if progress and progress.abort:     # yt-dlp bizning to'xtatishni o'rab yuborgan
                raise progress.abort from e
            code, text = classify(e)
            log.warning("%s yuklash xatosi [%s]: %s", platform, code, redact(str(e)))
            if code == "rate":
                cooldown.hit(platform)
            if code in TRANSIENT and attempt < RETRIES:
                _sleep(2 ** (attempt + 1))
                if progress:
                    progress.check()
                continue
            raise DlError(text, code) from e


def probe(url: str) -> dict:
    """Metadata (yuklamasdan), cache bilan."""
    key = normalize_url(url)
    info = meta_cache.get(key)
    if info is None:
        info = _call(url, _ydl_opts(TMP_ROOT, "bv*+ba/b"), download=False)
        if info.get("is_live"):
            raise DlError("Jonli efirni yuklab bo'lmaydi. Tugagach yuboring.", "unsupported")
        meta_cache.put(key, info)
    return info


def _find(tmp: str, exts: tuple[str, ...]) -> str | None:
    for ext in exts:
        found = [p for p in glob.glob(os.path.join(tmp, f"*{ext}"))]
        if found:
            return max(found, key=os.path.getsize)
    return None


def fetch_video(url: str, quality: Quality, progress: Progress | None, cap: int) -> tuple[str, dict, str]:
    """Aniq tanlangan sifatni yuklaydi: (yo'l, info, tmp). Jimgina pastroq sifatga tushmaydi."""
    # birlashtirishda qismlar + natija bir vaqtda diskda turadi
    need = 2 * (quality.size or 0) + MIN_FREE_MB * 1048576
    if free_bytes() < need:
        raise DlError("Serverda bu fayl uchun joy yetarli emas.", "disk")
    tmp = _new_tmp("dl_")
    try:
        p = progress or Progress()
        p.cap, p.deadline, p.abort, p._files = int(cap * 1.02), time.monotonic() + TIMEOUT, None, {}
        info = _call(url, _ydl_opts(tmp, quality.fmt, progress=p), True, p)
        path = _find(tmp, (".mp4", ".mkv", ".webm", ".mov"))
        if not path:
            raise DlError("Video fayli hosil bo'lmadi.", "invalid")
        if os.path.getsize(path) > cap:
            raise TooBig(f"{quality.label} fayli {os.path.getsize(path) // 1048576} MB, "
                         f"chegara {cap // 1048576} MB.")
        return path, info, tmp
    except BaseException:
        cleanup(tmp)
        raise


def download_video(url: str, progress: Progress | None = None, limit: int | None = None) -> tuple[str, str, str]:
    """Sig'adigan eng yuqori sifat: (yo'l, sarlavha, tmp)."""
    cap = MAX_BYTES if limit is None else limit
    info = probe(url)
    qualities = parse_qualities(info)
    last: DlError | None = None
    for q in qualities:
        if q.size and q.size > cap:
            continue
        try:
            path, done, tmp = fetch_video(url, q, progress, cap)
            return path, (done.get("title") or info.get("title") or "").strip(), tmp
        except TooBig as e:
            last = e
    raise last or TooBig(f"Videoning hamma sifati {cap // 1048576} MB dan katta.")


def download_audio(url: str, progress: Progress | None = None) -> tuple[str, str, str]:
    """Videoning AUDIO TREKI MP3 (192 kbps). Bu platformadagi alohida «original musiqa» emas."""
    tmp = _new_tmp("dla_")
    try:
        p = progress or Progress()
        p.cap, p.deadline, p.abort, p._files = BIG_MAX_BYTES, time.monotonic() + TIMEOUT, None, {}
        info = _call(url, _ydl_opts(tmp, "ba/b", audio=True, progress=p), True, p)
        path = _find(tmp, (".mp3",))
        if not path:
            raise DlError("Bu videoda audio trek topilmadi yoki MP3 ga aylanmadi.", "audio_missing")
        if os.path.getsize(path) > MAX_BYTES:
            raise TooBig(f"Audio fayli {MAX_MB} MB dan katta.")
        return path, (info.get("title") or "").strip(), tmp
    except BaseException:
        cleanup(tmp)
        raise


def media_info(path: str) -> dict:
    """ffprobe: {width, height, duration} (Telegramda video cho'zilib qolmasligi uchun)."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height:stream_side_data=rotation:format=duration", "-of", "json", path],
            capture_output=True, text=True, timeout=30, check=True).stdout
        data = json.loads(out)
        s = data["streams"][0]
        w, h = int(s["width"]), int(s["height"])
        if any(abs(int(d.get("rotation", 0))) in (90, 270) for d in s.get("side_data_list", [])):
            w, h = h, w
        return {"width": w, "height": h, "duration": int(float(data["format"].get("duration", 0)))}
    except Exception as e:
        log.info("ffprobe ishlamadi: %s", e)
        return {}


def original_music(info: dict) -> tuple[str, str] | None:
    """Platforma metadata bergan bo'lsa (trek, ijrochi). O'ylab topilmaydi."""
    track = (info.get("track") or "").strip()
    artists = info.get("artists")
    artist = ", ".join(artists) if isinstance(artists, list) else (info.get("artist") or "")
    return (track, artist.strip()) if track else None
