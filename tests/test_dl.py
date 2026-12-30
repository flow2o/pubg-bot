"""Downloader sof mantig'i va dvigateli. yt-dlp va platformalar chaqirilmaydi (mock)."""
import asyncio
import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager

import dl
import dl_meta
import dl_queue


@contextmanager
def patch(obj, **values):
    old = {k: getattr(obj, k) for k in values}
    for k, v in values.items():
        setattr(obj, k, v)
    try:
        yield
    finally:
        for k, v in old.items():
            setattr(obj, k, v)


def raises(exc, fn, *a, **k):
    try:
        fn(*a, **k)
    except exc as e:
        return e
    raise AssertionError(f"{exc.__name__} kutilgan edi")


def reset():
    dl.meta_cache._d.clear()
    dl.cooldown._d.clear()
    dl._last_request.clear()


INFO = {"title": "Klip", "description": "Matn #pubg", "duration": 100, "formats": [
    {"format_id": "a", "vcodec": "none", "acodec": "mp4a", "ext": "m4a", "abr": 128, "filesize": 1_000},
    {"format_id": "v4k", "vcodec": "vp9", "acodec": "none", "width": 3840, "height": 2160, "filesize": 90_000},
    {"format_id": "v1080vp9", "vcodec": "vp9", "acodec": "none", "width": 1920, "height": 1080, "filesize": 40_000},
    {"format_id": "v1080", "vcodec": "avc1.64", "acodec": "none", "width": 1920, "height": 1080, "filesize": 50_000},
    {"format_id": "v720", "vcodec": "avc1.4d", "acodec": "none", "width": 1280, "height": 720, "filesize": 20_000},
    {"format_id": "sb", "vcodec": "none", "acodec": "none", "ext": "mhtml"},
]}


def test_urls():
    good = ["https://www.youtube.com/watch?v=dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ?t=10",
            "https://youtube.com/shorts/abcDEF123_-", "https://www.instagram.com/reel/Cx1y2z3/?igsh=abc",
            "https://www.instagram.com/some.user/reel/Cx1y2z3/", "https://www.instagram.com/p/Cx1y2z3/",
            "https://www.tiktok.com/@user.name/video/7312345678901234567", "https://vm.tiktok.com/ZMabc123/",
            "https://www.tiktok.com/t/ZT8abc/"]
    for url in good:
        assert dl.detect_url(f"qara: {url}") == url, url
    bad = [None, "", "salom", "https://example.com/v.mp4", "https://www.youtube.com/channel/UCx",
           "http://localhost/watch?v=abcdefg", "https://youtube.com.evil.com/watch?v=abcdefg",
           "https://youtube.com@127.0.0.1/watch?v=abcdefg", "https://youtu.be:8080/abc",
           "https://evil.com/?u=youtu.be/abc", "https://127.0.0.1/shorts/abc"]
    for text in bad:
        assert dl.detect_url(text) is None, text
    assert dl.normalize_url("https://youtu.be/abc123?t=1") == dl.normalize_url("https://www.youtube.com/watch?v=abc123&x=1")


def test_qualities_from_real_formats_only():
    q = dl_meta.parse_qualities(INFO)
    assert [x.label for x in q] == ["4K", "1080p", "720p"]
    assert q[1].fmt == "v1080+a"                     # h264 ustun
    assert q[1].size == 51_000
    assert [x.res for x in dl_meta.parse_qualities({"formats": INFO["formats"][:1] + INFO["formats"][4:5]})] == [720]


def test_vertical_and_cinematic_resolution():
    assert dl_meta.resolution_of(1080, 1920) == 1080
    assert dl_meta.resolution_of(1920, 800) == 1080
    assert dl_meta.resolution_of(None, None) == 0
    unknown = dl_meta.parse_qualities({"formats": [{"format_id": "0", "ext": "mp4"}]})
    assert unknown[0].res == 0 and unknown[0].fmt == "bv*+ba/b"


def test_pick_auto_reports_skipped():
    q = dl_meta.parse_qualities(INFO)
    best, skipped = dl_meta.pick_auto(q, 10**9)
    assert best.res == 2160 and skipped is None
    best, skipped = dl_meta.pick_auto(q, 60_000)
    assert best.res == 1080 and skipped.res == 2160
    assert dl_meta.pick_auto(q, 10)[0] is None


def test_caption_keeps_original_and_fits():
    cap, cut = dl_meta.build_caption("A <b> & B", "Post matni #real")
    assert not cut and "A &lt;b&gt; &amp; B" in cap and "#real" in cap and cap.startswith(dl_meta.MARK)
    cap, cut = dl_meta.build_caption("T" * 400, "😀" * 2000)
    plain = cap.replace("<b>", "").replace("</b>", "")
    assert cut and len(plain.encode("utf-16-le")) // 2 <= 1024
    assert dl_meta.build_caption("", "") == ("", False)


def test_platform_titles():
    ig = dl_meta.title_and_text({"title": "Video by someone", "description": "asl matn"}, "https://instagram.com/reel/x")
    assert ig == ("", "asl matn")
    tt = dl_meta.title_and_text({"title": "qisqa…", "description": "to'liq"}, "https://vm.tiktok.com/x")
    assert tt == ("", "to'liq")
    assert dl_meta.split_text("a" * 8000) == ["a" * 3500, "a" * 3500, "a" * 1000]


def test_error_mapping():
    cases = {"ERROR: Private video": "private", "Sign in to confirm you're not a bot": "login",
             "HTTP Error 429: Too Many Requests": "rate", "HTTP Error 403: Forbidden": "forbidden",
             "This video has been removed": "deleted", "Video unavailable": "unavailable",
             "Requested format is not available": "format", "Unsupported URL: https://x": "unsupported",
             "read operation timed out": "timeout", "[Errno 28] No space left on device": "disk",
             "ffmpeg not found": "ffmpeg", "[youtube] ab429cd: something odd": "unknown"}
    for msg, code in cases.items():
        assert dl_meta.classify(RuntimeError(msg))[0] == code, msg
    assert "secret" not in dl_meta.redact("123456789:" + "A" * 35 + " https://x/y?sig=secret")


def writer(size, title="Klip", ext="mp4", calls=None):
    def fake(url, opts, download=True):
        if calls is not None:
            calls.append((opts["format"], download))
        if not download:
            return dict(INFO)
        name = "a.mp3" if opts.get("postprocessors") else f"v.{ext}"
        with open(os.path.join(os.path.dirname(opts["outtmpl"]), name), "wb") as f:
            f.truncate(size)
        return {"title": title}
    return fake


def test_download_video_picks_highest_that_fits():
    reset()
    calls = []
    with patch(dl, _run_ydl=writer(500, calls=calls), MIN_GAP=0, MIN_FREE_MB=0):
        path, title, tmp = dl.download_video("https://youtu.be/abc", limit=60_000)
        assert title == "Klip" and calls[-1][0] == "v1080+a" and os.path.exists(path)
        dl.cleanup(tmp)
        assert not os.path.exists(tmp)
        dl.download_video("https://youtu.be/abc", limit=60_000)[2]
        assert [c[1] for c in calls].count(False) == 1       # metadata cache
    dl.sweep_tmp()


def test_oversize_file_raises_and_cleans():
    reset()
    dl.sweep_tmp()
    with patch(dl, _run_ydl=writer(5000), MIN_GAP=0, MIN_FREE_MB=0):
        raises(dl.TooBig, dl.fetch_video, "https://youtu.be/abc", dl.Quality(720, "x", None), None, 1000)
    assert dl.sweep_tmp() == 0


def test_hook_stops_on_cap_cancel_and_deadline():
    p = dl.Progress()
    p.cap = 100
    hook = {"status": "downloading", "downloaded_bytes": 60, "filename": "v"}
    p.ydl_hook(hook)
    raises(dl.TooBig, p.ydl_hook, {**hook, "filename": "a"})
    p = dl.Progress()
    p.cancel()
    raises(dl.Cancelled, p.ydl_hook, hook)
    p = dl.Progress()
    p.deadline = 1
    assert raises(dl.DlError, p.check).code == "timeout"


def test_retry_transient_and_cooldown_on_429():
    reset()
    n = []

    def flaky(url, opts, download=True):
        n.append(1)
        if len(n) < 3:
            raise RuntimeError("timed out")
        return {"formats": []}

    with patch(dl, _run_ydl=flaky, _sleep=lambda s: None):
        dl.probe("https://youtu.be/aaa")
    assert len(n) == 3

    def limited(url, opts, download=True):
        n.append(1)
        raise RuntimeError("HTTP Error 429")

    n.clear()
    with patch(dl, _run_ydl=limited, _sleep=lambda s: None):
        assert raises(dl.DlError, dl.probe, "https://youtu.be/bbb").code == "rate"
        raises(dl.DlError, dl.probe, "https://youtu.be/ccc")
    assert len(n) == 1                                       # cooldown paytida so'rov yo'q
    reset()


def test_audio_and_no_live():
    reset()
    with patch(dl, _run_ydl=writer(2048), MIN_GAP=0):
        path, title, tmp = dl.download_audio("https://youtu.be/abc")
        assert path.endswith(".mp3") and title == "Klip"
        dl.cleanup(tmp)
    with patch(dl, _run_ydl=lambda *a: {"is_live": True}, MIN_GAP=0):
        raises(dl.DlError, dl.probe, "https://youtu.be/live1")
    assert dl.original_music({"track": "Song", "artists": ["A", "B"]}) == ("Song", "A, B")
    assert dl.original_music({"title": "x"}) is None


def test_keys():
    key = dl.remember("https://youtu.be/k1")
    assert dl.remember("https://youtu.be/k1") == key and len(f"dl:q:{key}:2160") <= 64
    url, ts = dl._KEYS[key]
    dl._KEYS[key] = (url, ts - dl.KEY_TTL - 1)
    assert dl.recall(key) is None and dl.recall("yoq") is None


def test_media_info_real_ffmpeg():
    if not shutil.which("ffmpeg"):
        return
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "v.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=360x640:d=2", "-pix_fmt",
                        "yuv420p", out], check=True)
        assert dl.media_info(out) == {"width": 360, "height": 640, "duration": 2}


async def test_queue_limits_and_cache_locks():
    q = dl_queue.JobQueue(2, 1)
    await q.acquire("a", 1)
    try:
        await q.acquire("b", 1)
        raise AssertionError("per-user limit")
    except dl_queue.QueueFull:
        pass
    await q.acquire("c", 2)
    seen = []

    async def pos(p):
        seen.append(p)

    waiting = asyncio.create_task(q.acquire("d", 3, pos))
    await asyncio.sleep(0.05)
    assert seen == [1] and not waiting.done()
    await q.release("a", 1)
    await asyncio.wait_for(waiting, 2)

    def stop():
        raise dl.Cancelled()

    try:
        await q.acquire("e", 4, pos, stop)
        raise AssertionError("cancel")
    except dl.Cancelled:
        pass
    assert q.waiting == [] and 4 not in q._users

    locks, order = dl_queue.KeyLocks(), []

    async def job(i):
        async with locks("k"):
            order.append(("in", i))
            await asyncio.sleep(0.01)
            order.append(("out", i))

    await asyncio.gather(job(1), job(2))
    assert [o[0] for o in order] == ["in", "out", "in", "out"] and not locks._d
    c = dl_queue.TTLCache(60, 2)
    for k in "abc":
        c.put(k, k)
    assert c.get("a") is None and c.get("c") == "c"
    r = dl_queue.UserRate(2)
    assert [r.allow(1), r.allow(1), r.allow(1)] == [True, True, False]
