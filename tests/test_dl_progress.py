"""dl.Progress: yuklash va yuborish holati, foiz hisobi."""
import dl


def test_ydl_hook_downloading_percent_and_speed():
    p = dl.Progress()
    p.ydl_hook({"status": "downloading", "downloaded_bytes": 250, "total_bytes": 1000, "speed": 2048.0})
    assert p.stage == "download"
    assert p.pct == 25.0
    assert p.speed == 2048.0


def test_ydl_hook_uses_estimate_when_total_unknown():
    p = dl.Progress()
    p.ydl_hook({"status": "downloading", "downloaded_bytes": 50, "total_bytes_estimate": 200})
    assert p.pct == 25.0


def test_ydl_hook_zero_total_is_safe():
    p = dl.Progress()
    p.ydl_hook({"status": "downloading", "downloaded_bytes": 10})
    assert p.pct == 0.0


def test_ydl_hook_finished_means_merge():
    p = dl.Progress()
    p.ydl_hook({"status": "finished"})
    assert p.stage == "merge"


def test_upload_callback_percent():
    p = dl.Progress()
    p.upload_cb(500, 2000)
    assert p.stage == "upload"
    assert p.pct == 25.0
    p.upload_cb(0, 0)  # nol hajm xato bermasligi kerak
    assert p.pct == 0.0


def test_ydl_opts_carries_hook_and_fragments(tmp_path):
    p = dl.Progress()
    opts = dl._ydl_opts(str(tmp_path), "b/best", progress=p)
    assert opts["progress_hooks"] == [p.ydl_hook]
    assert opts["concurrent_fragment_downloads"] == 4


def test_download_video_honours_custom_limit(monkeypatch, tmp_path):
    import os

    def _fake(url, opts):
        path = os.path.join(os.path.dirname(opts["outtmpl"]), "v.mp4")
        with open(path, "wb") as f:
            f.truncate(3000)
        return {"title": "t"}

    monkeypatch.setattr(dl, "_run_ydl", _fake)
    # 3000 bayt: 1000 limitda rad etiladi, 10000 limitda qabul qilinadi
    monkeypatch.setattr(dl, "VIDEO_FORMATS", ("b/best",))
    try:
        dl.download_video("https://youtu.be/abc", limit=1000)
        raise AssertionError("TooBig kutilgan edi")
    except dl.TooBig:
        pass
    path, _, tmp = dl.download_video("https://youtu.be/abc", limit=10000)
    try:
        assert os.path.getsize(path) == 3000
    finally:
        dl.cleanup(tmp)
