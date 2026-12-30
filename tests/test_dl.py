"""dl.py: link aniqlash, kalitlar, hajm chegarasi, xatolar. yt-dlp haqiqiy chaqirilmaydi."""
import os

import pytest

import dl


@pytest.mark.parametrize("text,expected", [
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
    ("salom https://youtu.be/dQw4w9WgXcQ?t=10 qara", "https://youtu.be/dQw4w9WgXcQ?t=10"),
    ("https://www.youtube.com/shorts/abcDEF123_-", "https://www.youtube.com/shorts/abcDEF123_-"),
    ("https://www.instagram.com/reel/Cx1y2z3/?igsh=abc", "https://www.instagram.com/reel/Cx1y2z3/?igsh=abc"),
    ("https://www.instagram.com/p/Cx1y2z3/.", "https://www.instagram.com/p/Cx1y2z3/"),
    ("https://www.tiktok.com/@user.name/video/7312345678901234567", "https://www.tiktok.com/@user.name/video/7312345678901234567"),
    ("https://vm.tiktok.com/ZMabc123/", "https://vm.tiktok.com/ZMabc123/"),
])
def test_detect_url_supported(text, expected):
    assert dl.detect_url(text) == expected


@pytest.mark.parametrize("text", [None, "", "salom dunyo", "https://example.com/video.mp4",
                                  "https://www.youtube.com/channel/UCxyz"])
def test_detect_url_unsupported(text):
    assert dl.detect_url(text) is None


def test_platform_name():
    assert dl.platform_name("https://youtu.be/x") == "YouTube"
    assert dl.platform_name("https://www.instagram.com/reel/x/") == "Instagram"
    assert dl.platform_name("https://vm.tiktok.com/x/") == "TikTok"


def test_remember_and_recall_roundtrip():
    key = dl.remember("https://youtu.be/dQw4w9WgXcQ")
    assert len(key) <= 20  # callback_data 64 baytdan oshmasligi kerak
    assert dl.recall(key) == "https://youtu.be/dQw4w9WgXcQ"
    assert dl.recall("yoq-kalit") is None


def test_recall_expires(monkeypatch):
    key = dl.remember("https://youtu.be/abc")
    url, ts = dl._KEYS[key]
    dl._KEYS[key] = (url, ts - dl.KEY_TTL - 1)
    assert dl.recall(key) is None


def _fake_factory(sizes_by_call, calls):
    """Har chaqiruvda outtmpl papkasiga berilgan hajmli fayl yozadi."""
    def _fake(url, opts):
        calls.append(opts["format"])
        out_dir = os.path.dirname(opts["outtmpl"])
        size = sizes_by_call[len(calls) - 1]
        if size is None:
            raise RuntimeError("Video unavailable")
        if opts.get("postprocessors"):
            path = os.path.join(out_dir, "track.mp3")
        else:
            path = os.path.join(out_dir, "vid.mp4")
        with open(path, "wb") as f:
            f.truncate(size)
        return {"title": "Test video"}
    return _fake


def test_download_video_fits_720(monkeypatch):
    calls = []
    monkeypatch.setattr(dl, "_run_ydl", _fake_factory([1024], calls))
    path, title, tmp = dl.download_video("https://youtu.be/abc")
    try:
        assert os.path.exists(path)
        assert title == "Test video"
        assert len(calls) == 1 and "720" in calls[0]
    finally:
        dl.cleanup(tmp)
    assert not os.path.exists(tmp)


def test_download_video_falls_back_to_480_when_too_big(monkeypatch):
    calls = []
    monkeypatch.setattr(dl, "MAX_BYTES", 1000)
    monkeypatch.setattr(dl, "_run_ydl", _fake_factory([5000, 500], calls))
    path, _, tmp = dl.download_video("https://youtu.be/abc")
    try:
        assert len(calls) == 2
        assert "480" in calls[1]
        assert os.path.getsize(path) == 500
    finally:
        dl.cleanup(tmp)


def test_download_video_too_big_everywhere(monkeypatch):
    calls = []
    monkeypatch.setattr(dl, "MAX_BYTES", 1000)
    monkeypatch.setattr(dl, "_run_ydl", _fake_factory([5000, 4000], calls))
    with pytest.raises(dl.TooBig):
        dl.download_video("https://youtu.be/abc")


def test_download_video_ytdlp_error_is_friendly(monkeypatch):
    calls = []
    monkeypatch.setattr(dl, "_run_ydl", _fake_factory([None], calls))
    with pytest.raises(dl.DlError) as ei:
        dl.download_video("https://youtu.be/abc")
    assert "Yuklab bo'lmadi" in str(ei.value)


def test_download_audio_returns_mp3(monkeypatch):
    calls = []
    monkeypatch.setattr(dl, "_run_ydl", _fake_factory([2048], calls))
    path, title, tmp = dl.download_audio("https://youtu.be/abc")
    try:
        assert path.endswith(".mp3")
        assert title == "Test video"
    finally:
        dl.cleanup(tmp)


def test_download_audio_needs_ffmpeg_message(monkeypatch):
    def _boom(url, opts):
        raise RuntimeError("ffmpeg not found")
    monkeypatch.setattr(dl, "_run_ydl", _boom)
    with pytest.raises(dl.DlError) as ei:
        dl.download_audio("https://youtu.be/abc")
    assert "ffmpeg" in str(ei.value)


def test_cleanup_is_safe_on_none():
    dl.cleanup(None)  # xato bermasligi kerak
