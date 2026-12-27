"""
Automated regression test suite for Viddor.

Uses only Python's standard library (`unittest`) plus Viddor's existing runtime
dependencies (`fastapi`, `starlette`, `pydantic`), so no extra test packages
(pytest/httpx) are required in Docker or CI.
"""

import asyncio
import base64
import json
import re
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from unittest.mock import patch
from urllib.parse import quote

from backend.app import cookies as cookies_mod
from backend.app import downloader as downloader_mod
from backend.app import main as main_mod
from backend.app import storage as storage_mod
from backend.app.models import DownloadRequest, JobInfo

_FILE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = _FILE_ROOT if (_FILE_ROOT / "frontend").exists() else Path("/app")


def _asgi_request(
    app,
    method: str,
    path: str,
    headers: Optional[Dict[str, str]] = None,
    json_body: Optional[dict] = None,
    raw_body: Optional[bytes] = None,
) -> Tuple[int, Dict[str, str], bytes]:
    """Minimal in-process ASGI HTTP caller requiring no httpx/requests."""
    if "?" in path:
        raw_path, raw_query = path.split("?", 1)
    else:
        raw_path, raw_query = path, ""

    req_headers: List[Tuple[bytes, bytes]] = []
    body_bytes = b""
    if raw_body is not None:
        body_bytes = raw_body
        if not any(k.lower() == "content-length" for k in (headers or {})):
            req_headers.append((b"content-length", str(len(body_bytes)).encode("ascii")))
    elif json_body is not None:
        body_bytes = json.dumps(json_body).encode("utf-8")
        req_headers.append((b"content-type", b"application/json"))
        req_headers.append((b"content-length", str(len(body_bytes)).encode("ascii")))

    for k, v in (headers or {}).items():
        req_headers.append((k.lower().encode("latin-1"), str(v).encode("latin-1")))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": raw_path,
        "raw_path": raw_path.encode("latin-1"),
        "query_string": raw_query.encode("latin-1"),
        "headers": req_headers,
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 12345),
    }

    async def _run():
        sent_body = False
        response_done = asyncio.Event()
        status_code = 500
        resp_headers: Dict[str, str] = {}
        chunks: List[bytes] = []

        async def receive():
            nonlocal sent_body
            if not sent_body:
                sent_body = True
                return {"type": "http.request", "body": body_bytes, "more_body": False}
            # Wait until response completes instead of firing an immediate disconnect
            await response_done.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                for hk, hv in message.get("headers", []):
                    resp_headers[hk.decode("latin-1").lower()] = hv.decode("latin-1")
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))
                if not message.get("more_body", False):
                    response_done.set()

        await app(scope, receive, send)
        return status_code, resp_headers, b"".join(chunks)

    return asyncio.run(_run())


class _FakeHTTPResponse:
    """Minimal context-manager mock for urllib.request.urlopen responses."""

    def __init__(self, text: str):
        self._data = text.encode("utf-8")

    def read(self, n: int = -1) -> bytes:
        return self._data if n < 0 else self._data[:n]

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TestQueuePersistence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)
        self.queue_file = self.tmp_dir / "queue.json"
        self.backup_file = self.tmp_dir / "queue.json.bak"

    def tearDown(self):
        self.tmp.cleanup()

    def _make_job(self, job_id: str, status: str = "downloading") -> JobInfo:
        return JobInfo(
            id=job_id,
            url=f"https://example.com/{job_id}.m3u8",
            title=f"Sample {job_id}",
            status=status,
            progress=42.5,
            created_at="2026-12-27 12:00:00",
            request_params={"urls": [f"https://example.com/{job_id}.m3u8"]},
        )

    def test_save_creates_queue_and_promotes_backup(self):
        with patch.object(downloader_mod, "QUEUE_FILE", self.queue_file):
            mgr = downloader_mod.DownloadManager()
            mgr.jobs["job1"] = self._make_job("job1")
            mgr._save_queue()
            self.assertTrue(self.queue_file.exists())
            saved = json.loads(self.queue_file.read_text(encoding="utf-8"))
            self.assertEqual([j["id"] for j in saved], ["job1"])
            self.assertFalse(self.queue_file.with_name("queue.json.tmp").exists())

            mgr.jobs["job2"] = self._make_job("job2", status="queued")
            mgr._save_queue()
            self.assertTrue(self.backup_file.exists())
            bak_data = json.loads(self.backup_file.read_text(encoding="utf-8"))
            self.assertEqual([j["id"] for j in bak_data], ["job1"])

    def test_nul_corrupted_queue_recovers_from_backup(self):
        with patch.object(downloader_mod, "QUEUE_FILE", self.queue_file):
            mgr = downloader_mod.DownloadManager()
            mgr.jobs["job1"] = self._make_job("job1", status="downloading")
            mgr._save_queue()
            mgr.jobs["job2"] = self._make_job("job2", status="queued")
            mgr._save_queue()

            # Simulate sudden power loss leaving queue.json filled with NUL bytes
            self.queue_file.write_bytes(b"\x00" * 5656)

            recovered_mgr = downloader_mod.DownloadManager()
            recovered_mgr._load_queue()

            self.assertIn("job1", recovered_mgr.jobs)
            self.assertEqual(recovered_mgr.jobs["job1"].status, "paused")
            self.assertEqual(recovered_mgr.jobs["job1"].eta, "Paused (Recovered)")
            self.assertTrue(
                any("queue.json.bak" in n for n in recovered_mgr._startup_notices),
                f"Expected backup recovery notice, got: {recovered_mgr._startup_notices}",
            )
            # Verify primary queue.json was repaired on disk
            repaired = json.loads(self.queue_file.read_text(encoding="utf-8"))
            self.assertEqual(len(repaired), 1)
            self.assertEqual(repaired[0]["status"], "paused")

    def test_save_does_not_overwrite_valid_backup_when_primary_nul_corrupted(self):
        with patch.object(downloader_mod, "QUEUE_FILE", self.queue_file):
            valid_backup = json.dumps([self._make_job("orig1").model_dump()], indent=2)
            self.backup_file.write_text(valid_backup, encoding="utf-8")
            self.queue_file.write_bytes(b"\x00" * 5656)

            mgr = downloader_mod.DownloadManager()
            mgr.jobs["new1"] = self._make_job("new1")
            mgr._save_queue()

            bak_after = json.loads(self.backup_file.read_text(encoding="utf-8"))
            self.assertEqual([j["id"] for j in bak_after], ["orig1"])


class TestCookieVault(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cookies_file = Path(self.tmp.name) / "cookies.txt"

    def tearDown(self):
        self.tmp.cleanup()

    def test_atomic_write_and_multidomain_merge(self):
        yt_cookie = (
            "# Netscape HTTP Cookie File\n"
            ".youtube.com\tTRUE\t/\tTRUE\t1893456000\tSID\tyt_sid_value\n"
        )
        lms_cookie = (
            "# Netscape HTTP Cookie File\n"
            "#HttpOnly_.learn.atfchallenge.org\tTRUE\t/\tTRUE\t1893456000\tsession\tlms_sess\n"
        )
        with patch.object(cookies_mod, "COOKIES_FILE", self.cookies_file):
            status1 = cookies_mod.save_cookies_text(yt_cookie, merge=True)
            self.assertTrue(status1.present)
            self.assertTrue(status1.youtube_ready)
            self.assertEqual(status1.domains_count, 1)
            self.assertFalse(self.cookies_file.with_suffix(".tmp").exists())

            status2 = cookies_mod.save_cookies_text(lms_cookie, merge=True)
            self.assertTrue(status2.present)
            self.assertTrue(status2.youtube_ready)
            self.assertEqual(status2.domains_count, 2)
            content = self.cookies_file.read_text(encoding="utf-8")
            self.assertIn("yt_sid_value", content)
            self.assertIn("lms_sess", content)

    def test_empty_or_comment_only_raises_value_error(self):
        with patch.object(cookies_mod, "COOKIES_FILE", self.cookies_file):
            with self.assertRaises(ValueError):
                cookies_mod.save_cookies_text("", merge=True)
            with self.assertRaises(ValueError):
                cookies_mod.save_cookies_text("# only comments\n\n# nothing else\n", merge=True)
            self.assertFalse(self.cookies_file.exists())


class TestHlsClipSlicer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)
        self.queue_file = self.tmp_dir / "data" / "queue.json"
        self.cookies_file = self.tmp_dir / "data" / "cookies.txt"
        self.downloads_dir = self.tmp_dir / "downloads"
        self.downloads_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse_ts_to_seconds(self):
        self.assertEqual(downloader_mod._parse_ts_to_seconds("01:56:20"), 6980.0)
        self.assertEqual(downloader_mod._parse_ts_to_seconds("05:30"), 330.0)
        self.assertEqual(downloader_mod._parse_ts_to_seconds("42.5"), 42.5)
        self.assertIsNone(downloader_mod._parse_ts_to_seconds(""))
        self.assertIsNone(downloader_mod._parse_ts_to_seconds("invalid"))
        self.assertIsNone(downloader_mod._parse_ts_to_seconds("1:2:3:4"))

    def test_slices_master_and_disguised_media_playlist(self):
        master_url = "https://cdn.example.com/hls/master.m3u8"
        master_m3u8 = "\n".join([
            "#EXTM3U",
            "#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=854x480",
            "480p/index.m3u8",
            "#EXT-X-STREAM-INF:BANDWIDTH=1500000,RESOLUTION=1280x720",
            "720p/index.m3u8",
            "#EXT-X-STREAM-INF:BANDWIDTH=3000000,RESOLUTION=1920x1080",
            "1080p/index.m3u8",
        ])
        media_1080 = "\n".join([
            "#EXTM3U",
            "#EXT-X-VERSION:6",
            "#EXT-X-TARGETDURATION:6",
            '#EXT-X-MAP:URI="init.xml"',
            '#EXT-X-KEY:METHOD=AES-128,URI="key.bin"',
            "#EXTINF:6.0,",
            "seg1.xml",
            "#EXTINF:6.0,",
            "seg2.jpg",
            "#EXTINF:6.0,",
            "seg3.css",
            "#EXTINF:6.0,",
            "seg4.pdf",
            "#EXTINF:6.0,",
            "seg5.woff2",
            "#EXT-X-ENDLIST",
        ])
        requested_urls: List[str] = []

        def fake_urlopen(req, timeout=15, context=None):
            u = req.full_url if hasattr(req, "full_url") else str(req)
            requested_urls.append(u)
            if u == master_url:
                return _FakeHTTPResponse(master_m3u8)
            if u == "https://cdn.example.com/hls/1080p/index.m3u8":
                return _FakeHTTPResponse(media_1080)
            raise AssertionError(f"Unexpected URL fetched: {u}")

        with patch.object(downloader_mod, "QUEUE_FILE", self.queue_file), \
             patch.object(downloader_mod.urllib.request, "urlopen", side_effect=fake_urlopen):
            out = downloader_mod._slice_hls_playlist_for_clip(
                "clip123", master_url, 12.0, 24.0, "1080", "https://ref.example.com/"
            )

        self.assertIsNotNone(out)
        self.assertTrue(out.exists())
        text = out.read_text(encoding="utf-8")
        self.assertIn('URI="https://cdn.example.com/hls/1080p/init.xml"', text)
        self.assertIn('URI="https://cdn.example.com/hls/1080p/key.bin"', text)
        self.assertNotIn("seg1.xml", text)
        self.assertNotIn("seg2.jpg", text)
        self.assertIn("https://cdn.example.com/hls/1080p/seg3.css", text)
        self.assertIn("https://cdn.example.com/hls/1080p/seg4.pdf", text)
        self.assertNotIn("seg5.woff2", text)
        self.assertTrue(text.rstrip().endswith("#EXT-X-ENDLIST"))

    def test_build_command_default_start_not_clip_mode(self):
        url = "https://cdn.example.com/hls/master.m3u8"
        req = DownloadRequest(urls=[url], start_time="00:00:00", end_time="", turbo_mode=False)
        job = JobInfo(id="j1", url=url, title="Test", created_at="2026-12-27 12:00:00")
        with patch.object(downloader_mod, "QUEUE_FILE", self.queue_file), \
             patch.object(downloader_mod, "COOKIES_FILE", self.cookies_file), \
             patch.object(downloader_mod, "DOWNLOAD_DIR", self.downloads_dir):
            cmd = downloader_mod.DownloadManager()._build_command(job, req)
        self.assertIn("--hls-use-mpegts", cmd)
        self.assertNotIn("--enable-file-urls", cmd)
        self.assertNotIn("--download-sections", cmd)
        self.assertEqual(cmd[-1], url)

    def test_build_command_hls_clip_uses_sliced_file_url(self):
        url = "https://cdn.example.com/hls/master.m3u8"
        sliced_path = self.tmp_dir / "data" / "clips" / "j2.m3u8"
        sliced_path.parent.mkdir(parents=True, exist_ok=True)
        sliced_path.write_text("#EXTM3U\n", encoding="utf-8")

        req = DownloadRequest(urls=[url], start_time="01:56:20", end_time="", quality="720")
        job = JobInfo(id="j2", url=url, title="Clip", created_at="2026-12-27 12:00:00")
        with patch.object(downloader_mod, "QUEUE_FILE", self.queue_file), \
             patch.object(downloader_mod, "COOKIES_FILE", self.cookies_file), \
             patch.object(downloader_mod, "DOWNLOAD_DIR", self.downloads_dir), \
             patch.object(downloader_mod, "_slice_hls_playlist_for_clip", return_value=sliced_path):
            cmd = downloader_mod.DownloadManager()._build_command(job, req)

        self.assertNotIn("--hls-use-mpegts", cmd)
        self.assertIn("--enable-file-urls", cmd)
        self.assertIn("--hls-prefer-native", cmd)
        self.assertNotIn("--download-sections", cmd)
        self.assertTrue(cmd[-1].startswith("file://"))

    def test_build_command_hls_clip_fallback_when_slicer_returns_none(self):
        url = "https://cdn.example.com/hls/master.m3u8"
        req = DownloadRequest(urls=[url], start_time="01:56:20", end_time="", quality="720")
        job = JobInfo(id="j3", url=url, title="FallbackClip", created_at="2026-12-27 12:00:00")
        with patch.object(downloader_mod, "QUEUE_FILE", self.queue_file), \
             patch.object(downloader_mod, "COOKIES_FILE", self.cookies_file), \
             patch.object(downloader_mod, "DOWNLOAD_DIR", self.downloads_dir), \
             patch.object(downloader_mod, "_slice_hls_playlist_for_clip", return_value=None):
            cmd = downloader_mod.DownloadManager()._build_command(job, req)

        self.assertNotIn("--hls-use-mpegts", cmd)
        self.assertIn("--download-sections", cmd)
        idx = cmd.index("--download-sections")
        self.assertEqual(cmd[idx + 1], "*01:56:20-inf")
        self.assertIn(
            "ffmpeg_i:-allowed_extensions ALL -allowed_segment_extensions ALL -extension_picky 0",
            cmd,
        )
        self.assertEqual(cmd[-1], url)


class TestSubtitleSync(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sub_path = Path(self.tmp.name) / "movie.vtt"

    def tearDown(self):
        self.tmp.cleanup()

    def test_shift_preserves_formatting_tags(self):
        self.sub_path.write_text(
            "WEBVTT\n\n"
            "00:00:52.312 --> 00:00:54.512\n"
            "<i>My planet Arrakis is so beautiful</i>\n",
            encoding="utf-8",
        )
        res = storage_mod.shift_webvtt_subtitles(self.sub_path, offset_seconds=4.0)
        self.assertEqual(res["shifted_cues"], 1)
        out = self.sub_path.read_text(encoding="utf-8")
        self.assertIn("00:00:56.312 --> 00:00:58.512", out)
        self.assertIn("<i>My planet Arrakis is so beautiful</i>", out)

    def test_negative_shift_clamps_to_zero(self):
        self.sub_path.write_text(
            "WEBVTT\n\n"
            "00:00:02.000 --> 00:00:05.000\n"
            "Early line\n",
            encoding="utf-8",
        )
        storage_mod.shift_webvtt_subtitles(self.sub_path, offset_seconds=-10.0)
        out = self.sub_path.read_text(encoding="utf-8")
        self.assertIn("00:00:00.000 -->", out)

    def test_fps_scaling_with_anchor_pins_first_cue(self):
        self.sub_path.write_text(
            "WEBVTT\n\n"
            "00:00:56.912 --> 00:00:59.000\n"
            "First line\n\n"
            "00:05:41.151 --> 00:05:43.000\n"
            "to cut through metal.\n",
            encoding="utf-8",
        )
        pal_to_film = 25.0 / (24000.0 / 1001.0)
        res = storage_mod.shift_webvtt_subtitles(
            self.sub_path,
            offset_seconds=0.0,
            speed_factor=pal_to_film,
            anchor_seconds=56.912,
        )
        self.assertEqual(res["shifted_cues"], 2)
        out = self.sub_path.read_text(encoding="utf-8")
        self.assertIn("00:00:56.912 -->", out)
        self.assertIn("00:05:53.290 -->", out)

    def test_empty_or_invalid_vtt_raises_value_error(self):
        self.sub_path.write_text("WEBVTT\n\nnot a valid cue\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            storage_mod.shift_webvtt_subtitles(self.sub_path, offset_seconds=1.0)
        self.sub_path.write_text("", encoding="utf-8")
        with self.assertRaises(ValueError):
            storage_mod.shift_webvtt_subtitles(self.sub_path, offset_seconds=1.0)


class TestApiEndpoints(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.downloads_dir = Path(self.tmp.name) / "downloads"
        self.cat_dir = self.downloads_dir / "TestCat"
        self.cat_dir.mkdir(parents=True, exist_ok=True)
        self.sample_mp4 = self.cat_dir / "sample.mp4"
        self.sample_bytes = bytes((i % 251) for i in range(4096))
        self.sample_mp4.write_bytes(self.sample_bytes)

        self.p_main = patch.object(main_mod, "DOWNLOAD_DIR", self.downloads_dir)
        self.p_stor = patch.object(storage_mod, "DOWNLOAD_DIR", self.downloads_dir)
        self.p_main.start()
        self.p_stor.start()
        storage_mod.invalidate_files_cache()

    def tearDown(self):
        self.p_main.stop()
        self.p_stor.stop()
        storage_mod.invalidate_files_cache()
        self.tmp.cleanup()

    def test_health_endpoint(self):
        code, _, body = _asgi_request(main_mod.app, "GET", "/api/health")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), {"status": "ok"})

    def test_inspect_decodes_base64_worker_hls_variants(self):
        payload = {
            "v": [
                {"u": "https://origin.example.com/2160.m3u8", "q": "2160p"},
                {"u": "https://origin.example.com/1080.m3u8", "q": "1080p"},
                {"u": "https://origin.example.com/720.m3u8", "q": "720p"},
                {"u": "https://origin.example.com/480.m3u8", "q": "480p"},
            ]
        }
        b64 = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
        worker_url = f"https://worker.example.workers.dev/hls/{b64}/master.m3u8"

        fake_info = {"id": "master", "title": "master", "formats": []}
        with patch.object(main_mod, "_inspect_sync", return_value=fake_info):
            code, _, body = _asgi_request(
                main_mod.app,
                "POST",
                "/api/inspect",
                json_body={"url": worker_url},
            )
        self.assertEqual(code, 200)
        data = json.loads(body)
        resolutions = [f["resolution"] for f in data["formats"]]
        self.assertEqual(resolutions, ["2160p", "1080p", "720p", "480p"])

    def test_stream_ranges_headers_and_head(self):
        path = "/api/files/stream/TestCat/sample.mp4"

        # Open-ended range returns full 4096 bytes with no-cache & ETag
        code, hdrs, body = _asgi_request(main_mod.app, "GET", path, headers={"Range": "bytes=0-"})
        self.assertEqual(code, 206)
        self.assertEqual(hdrs.get("content-range"), "bytes 0-4095/4096")
        self.assertEqual(hdrs.get("cache-control"), "private, no-cache")
        self.assertIn("etag", hdrs)
        self.assertEqual(len(body), 4096)
        self.assertEqual(body, self.sample_bytes)

        # Bounded range
        code, _, body = _asgi_request(main_mod.app, "GET", path, headers={"Range": "bytes=0-63"})
        self.assertEqual(code, 206)
        self.assertEqual(len(body), 64)
        self.assertEqual(body, self.sample_bytes[:64])

        # Unsatisfiable range
        code, _, _ = _asgi_request(main_mod.app, "GET", path, headers={"Range": "bytes=99999-"})
        self.assertEqual(code, 416)

        # HEAD request
        code, hdrs, body = _asgi_request(main_mod.app, "HEAD", path)
        self.assertEqual(code, 200)
        self.assertEqual(hdrs.get("accept-ranges"), "bytes")
        self.assertEqual(body, b"")

    def test_stream_part_file_uses_no_store(self):
        part_file = self.cat_dir / "live.mp4.part"
        part_file.write_bytes(b"X" * 1024)
        code, hdrs, body = _asgi_request(
            main_mod.app,
            "GET",
            "/api/files/stream/TestCat/live.mp4",
            headers={"Range": "bytes=0-127"},
        )
        self.assertEqual(code, 206)
        self.assertEqual(hdrs.get("cache-control"), "no-store")
        self.assertEqual(len(body), 128)

    def test_stream_returns_503_on_transient_oserror(self):
        orig_exists = Path.exists

        def flaky_exists(self_path):
            if "sample.mp4" in str(self_path):
                raise OSError(5, "Input/output error")
            return orig_exists(self_path)

        with patch.object(Path, "exists", flaky_exists):
            code, _, _ = _asgi_request(main_mod.app, "GET", "/api/files/stream/TestCat/sample.mp4")
        self.assertEqual(code, 503)

    def test_subtitle_get_and_shift_endpoints(self):
        # No subtitle initially
        with patch.object(main_mod, "find_existing_web_subtitles", return_value=None):
            code, _, body = _asgi_request(
                main_mod.app, "GET", f"/api/files/subtitle?path={quote('TestCat/sample.mp4')}"
            )
        self.assertEqual(code, 200)
        self.assertIsNone(json.loads(body)["subtitle_url"])

        sub_file = self.cat_dir / "sample.vtt"
        sub_file.write_text(
            "WEBVTT\n\n"
            "00:00:10.000 --> 00:00:12.000\n"
            "Line one\n\n"
            "00:01:10.000 --> 00:01:12.000\n"
            "Line two\n",
            encoding="utf-8",
        )

        code, _, body = _asgi_request(
            main_mod.app, "GET", f"/api/files/subtitle?path={quote('TestCat/sample.mp4')}"
        )
        self.assertEqual(code, 200)
        sub_url = json.loads(body)["subtitle_url"]
        self.assertIsNotNone(sub_url)
        self.assertIn("?v=", sub_url)

        # Validation failures -> 400
        q_path = quote("TestCat/sample.mp4")
        for qs in [
            f"path={q_path}&offset_seconds=0&speed_factor=1",
            f"path={q_path}&offset_seconds=999",
            f"path={q_path}&speed_factor=2.0",
        ]:
            code, _, _ = _asgi_request(main_mod.app, "POST", f"/api/files/subtitle/shift?{qs}")
            self.assertEqual(code, 400, f"Expected 400 for query {qs}")

        # Valid shift + FPS scale
        code, _, body = _asgi_request(
            main_mod.app,
            "POST",
            f"/api/files/subtitle/shift?path={q_path}&offset_seconds=2.5&speed_factor=1.04270833&anchor_seconds=10.0",
        )
        self.assertEqual(code, 200)
        res = json.loads(body)
        self.assertTrue(res["success"])
        self.assertEqual(res["shifted_cues"], 2)
        self.assertIn("?v=", res["subtitle_url"])
        updated_text = sub_file.read_text(encoding="utf-8")
        self.assertIn("00:00:12.500 -->", updated_text)


class TestSubtitleUploadAndTracks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.downloads_dir = Path(self.tmp.name) / "downloads"
        self.cat_dir = self.downloads_dir / "Movies"
        self.cat_dir.mkdir(parents=True, exist_ok=True)
        self.movie = self.cat_dir / "Dune.mp4"
        self.movie.write_bytes(b"\x00" * 1024)
        self.rel_movie = "Movies/Dune.mp4"

        self.p_main = patch.object(main_mod, "DOWNLOAD_DIR", self.downloads_dir)
        self.p_stor = patch.object(storage_mod, "DOWNLOAD_DIR", self.downloads_dir)
        self.p_main.start()
        self.p_stor.start()
        storage_mod.invalidate_files_cache()

    def tearDown(self):
        self.p_main.stop()
        self.p_stor.stop()
        storage_mod.invalidate_files_cache()
        self.tmp.cleanup()

    def _build_multipart(self, fields: Dict[str, str], file_field: str, filename: str, content: bytes):
        boundary = "----ViddorTestBoundary7MA4YWxkTrZu0gW"
        parts: List[bytes] = []
        for k, v in fields.items():
            parts.append(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{k}"\r\n\r\n'
                f"{v}\r\n".encode("utf-8")
            )
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n".encode("utf-8")
            + content
            + f"\r\n--{boundary}--\r\n".encode("utf-8")
        )
        body = b"".join(parts)
        headers = {"content-type": f"multipart/form-data; boundary={boundary}"}
        return headers, body

    def test_upload_srt_utf16_invalid_multitrack_shift_and_delete(self):
        # 1. Upload UTF-8 .srt (auto-converted to WebVTT)
        srt_en = (
            "1\r\n"
            "0:01:02,300 --> 0:01:04,500\r\n"
            "<i>Hello Arrakis</i>\r\n\r\n"
            "2\r\n"
            "0:01:10,000 --> 0:01:12,000\r\n"
            "Second line\r\n"
        ).encode("utf-8")
        hdrs, body = self._build_multipart(
            {"path": self.rel_movie}, "file", "Dune.2021.English.srt", srt_en
        )
        code, _, resp = _asgi_request(main_mod.app, "POST", "/api/files/subtitle/upload", headers=hdrs, raw_body=body)
        self.assertEqual(code, 200, resp.decode("utf-8", errors="ignore"))
        en_data = json.loads(resp)
        self.assertTrue(en_data["success"])
        en_file = en_data["track"]["filename"]
        self.assertTrue(en_file.endswith(".vtt"))
        en_text = (self.cat_dir / en_file).read_text(encoding="utf-8")
        self.assertTrue(en_text.startswith("WEBVTT"))
        self.assertIn("00:01:02.300 --> 00:01:04.500", en_text)

        # 2. Upload UTF-16 BOM subtitle with custom label "Arabic"
        srt_ar = (
            "1\n"
            "00:00:10,000 --> 00:00:12,000\n"
            "مرحبا\n"
        ).encode("utf-16")
        hdrs, body = self._build_multipart(
            {"path": self.rel_movie, "label": "Arabic"}, "file", "ar_sub.srt", srt_ar
        )
        code, _, resp = _asgi_request(main_mod.app, "POST", "/api/files/subtitle/upload", headers=hdrs, raw_body=body)
        self.assertEqual(code, 200, resp.decode("utf-8", errors="ignore"))
        ar_data = json.loads(resp)
        ar_file = ar_data["track"]["filename"]
        self.assertEqual(ar_data["track"]["label"], "Arabic")
        ar_text_before = (self.cat_dir / ar_file).read_text(encoding="utf-8")
        self.assertIn("مرحبا", ar_text_before)

        # 3. Reject HTML disguise with 422
        hdrs, body = self._build_multipart(
            {"path": self.rel_movie}, "file", "bad.srt", b"<!DOCTYPE html><html><body>blocked</body></html>"
        )
        code, _, _ = _asgi_request(main_mod.app, "POST", "/api/files/subtitle/upload", headers=hdrs, raw_body=body)
        self.assertEqual(code, 422)

        # 4. GET /api/files/subtitle returns both tracks
        code, _, resp = _asgi_request(
            main_mod.app, "GET", f"/api/files/subtitle?path={quote(self.rel_movie)}"
        )
        self.assertEqual(code, 200)
        list_data = json.loads(resp)
        self.assertEqual(len(list_data["tracks"]), 2)
        names = [t["filename"] for t in list_data["tracks"]]
        self.assertIn(en_file, names)
        self.assertIn(ar_file, names)

        # 5. Shift ONLY the Arabic track and confirm English track is untouched
        code, _, resp = _asgi_request(
            main_mod.app,
            "POST",
            f"/api/files/subtitle/shift?path={quote(self.rel_movie)}&offset_seconds=3.0&subtitle_file={quote(ar_file)}",
        )
        self.assertEqual(code, 200)
        ar_text_after = (self.cat_dir / ar_file).read_text(encoding="utf-8")
        self.assertIn("00:00:13.000 --> 00:00:15.000", ar_text_after)
        self.assertEqual((self.cat_dir / en_file).read_text(encoding="utf-8"), en_text)

        # 6. Reject traversal on delete & delete valid track
        code, _, _ = _asgi_request(
            main_mod.app,
            "DELETE",
            f"/api/files/subtitle?path={quote(self.rel_movie)}&subtitle_file={quote('../secret.vtt')}",
        )
        self.assertEqual(code, 404)

        code, _, resp = _asgi_request(
            main_mod.app,
            "DELETE",
            f"/api/files/subtitle?path={quote(self.rel_movie)}&subtitle_file={quote(ar_file)}",
        )
        self.assertEqual(code, 200)
        del_data = json.loads(resp)
        self.assertEqual(len(del_data["tracks"]), 1)
        self.assertFalse((self.cat_dir / ar_file).exists())


class TestFrontendAssets(unittest.TestCase):
    def test_index_html_markers_and_zero_cdn(self):
        html = (REPO_ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        self.assertIn("Start Sub Here", html)
        self.assertIn("player-sub-speed-select", html)
        self.assertIn("sanitizeTimestampInput", html)
        self.assertIn("player-sub-popover", html)
        self.assertIn("player-sub-overlay", html)
        self.assertIn("player-sub-view-customize", html)
        self.assertIn("player-sub-view-upload", html)
        cdn_refs = re.findall(r'<(?:script|link)\b[^>]+(?:src|href)=["\']https://cdn\.[^"\']+["\']', html, re.I)
        self.assertEqual(cdn_refs, [], f"Unexpected external CDN tags: {cdn_refs}")

    def test_userscript_markers(self):
        js = (REPO_ROOT / "frontend" / "viddor-sniffer.user.js").read_text(encoding="utf-8")
        self.assertIn("@version", js)
        self.assertIn("isSubtitleContentText", js)
        self.assertIn("extractSubtitlesFromJsonCatalog", js)


if __name__ == "__main__":
    unittest.main()
