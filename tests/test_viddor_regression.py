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
import shutil
import struct
import subprocess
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


class TestFmp4TimescaleRescaleAndRepair(unittest.TestCase):
    @staticmethod
    def _box(btype: bytes, payload: bytes) -> bytes:
        return struct.pack(">I4s", 8 + len(payload), btype) + payload

    def _make_init(self, v_ts: int, a_ts: int) -> bytes:
        def _trak(track_id: int, timescale: int) -> bytes:
            # tkhd v0: ver(1)+flags(3)+ctime(4)+mtime(4)+track_id(4)+reserved(4)+dur(4)+pad(60)
            tkhd = self._box(
                b"tkhd",
                struct.pack(">IIIIII", 0, 0, 0, track_id, 0, 0) + (b"\x00" * 60),
            )
            # mdhd v0: ver(1)+flags(3)+ctime(4)+mtime(4)+timescale(4)+dur(4)+pad(4)
            mdhd = self._box(
                b"mdhd",
                struct.pack(">IIIIII", 0, 0, 0, timescale, 0, 0),
            )
            return self._box(b"trak", tkhd + self._box(b"mdia", mdhd))

        ftyp = self._box(b"ftyp", b"isom" + struct.pack(">I", 1) + b"isomiso5")
        moov = self._box(b"moov", _trak(1, v_ts) + _trak(2, a_ts))
        return ftyp + moov

    def _make_moof(self, v_tfdt: int, v_durs: List[int], v_ctos: List[int], a_tfdt: int, a_durs: List[int]) -> bytes:
        def _traf_video() -> bytes:
            tfhd = self._box(b"tfhd", struct.pack(">II", 0, 1))
            tfdt = self._box(b"tfdt", struct.pack(">IQ", 1 << 24, v_tfdt))
            # trun v1 flags: data-offset(0x1) + duration(0x100) + cto(0x800) = 0x901
            trun_hdr = struct.pack(">III", (1 << 24) | 0x000901, len(v_durs), 512)
            entries = b"".join(struct.pack(">Ii", d, c) for d, c in zip(v_durs, v_ctos))
            return self._box(b"traf", tfhd + tfdt + self._box(b"trun", trun_hdr + entries))

        def _traf_audio() -> bytes:
            tfhd = self._box(b"tfhd", struct.pack(">II", 0, 2))
            tfdt = self._box(b"tfdt", struct.pack(">IQ", 1 << 24, a_tfdt))
            trun_hdr = struct.pack(">III", 0x000101, len(a_durs), 1024)
            entries = b"".join(struct.pack(">I", d) for d in a_durs)
            return self._box(b"traf", tfhd + tfdt + self._box(b"trun", trun_hdr + entries))

        mfhd = self._box(b"mfhd", struct.pack(">II", 0, 1))
        return self._box(b"moof", mfhd + _traf_video() + _traf_audio())

    def test_extract_and_rescale_fmp4_moof_timescale(self):
        from backend.app import ytdlp_runner as runner

        init_orig = self._make_init(24000, 48000)
        scales = runner._extract_fmp4_track_timescales(init_orig)
        self.assertEqual(scales, {1: 24000, 2: 48000})

        moof_90k = self._make_moof(
            757664392, [3754, 3754, 3753, 3754], [7508, 0, -3754, 3754],
            757673328, [1920, 1920],
        )
        rescaled = runner._rescale_fmp4_moof_timescale(
            moof_90k, {1: (24000, 90000), 2: (48000, 90000)}
        )
        self.assertEqual(len(rescaled), len(moof_90k))

        parsed = {}
        for bt, _, _, s, e in runner._iter_mp4_boxes_raw(rescaled, 0, len(rescaled)):
            if bt != b"moof":
                continue
            for t2, _, _, s2, e2 in runner._iter_mp4_boxes_raw(rescaled, s, e):
                if t2 != b"traf":
                    continue
                tid = 0
                bd = None
                durs = []
                ctos = []
                for t3, _, _, s3, e3 in runner._iter_mp4_boxes_raw(rescaled, s2, e2):
                    if t3 == b"tfhd":
                        tid = struct.unpack_from(">I", rescaled, s3 + 4)[0]
                    elif t3 == b"tfdt":
                        bd = struct.unpack_from(">Q", rescaled, s3 + 4)[0]
                    elif t3 == b"trun":
                        ver = rescaled[s3]
                        flags = int.from_bytes(rescaled[s3 + 1:s3 + 4], "big")
                        scnt = struct.unpack_from(">I", rescaled, s3 + 4)[0]
                        off = s3 + 12  # data_offset included
                        for _ in range(scnt):
                            durs.append(struct.unpack_from(">I", rescaled, off)[0])
                            off += 4
                            if flags & 0x800:
                                ctos.append(struct.unpack_from(">i" if ver == 1 else ">I", rescaled, off)[0])
                                off += 4
                parsed[tid] = (bd, durs, ctos)

        self.assertEqual(parsed[1][0], round(757664392 * 24000 / 90000))
        self.assertEqual(parsed[1][1], [1001, 1001, 1001, 1001])
        self.assertEqual(parsed[1][2], [2002, 0, -1001, 1001])
        self.assertEqual(parsed[2][0], round(757673328 * 48000 / 90000))
        self.assertEqual(parsed[2][1], [1024, 1024])

    def test_safe_append_fragment_drops_dup_init_and_rescales_moof(self):
        from backend.app import ytdlp_runner as runner

        with tempfile.TemporaryDirectory() as td:
            part_path = Path(td) / "movie.mp4.part"
            ytdl_path = Path(td) / "movie.mp4.ytdl"
            init_24k = self._make_init(24000, 48000)
            init_90k = self._make_init(90000, 90000)
            moof_90k = self._make_moof(
                757664392, [3754, 3754, 3753, 3754], [0, 0, 0, 0],
                757673328, [1920, 1920],
            )
            part_path.write_bytes(init_24k)
            ytdl_path.write_text(
                json.dumps({"downloader": {"current_fragment": {"index": 1404}}}),
                encoding="utf-8",
            )

            written: List[bytes] = []

            class _FakeStream:
                def write(self, b):
                    written.append(bytes(b))

                def flush(self):
                    pass

            class _FakeFD:
                params = {"keep_fragments": True}

                def __init__(self):
                    self.ctx = {
                        "tmpfilename": str(part_path),
                        "dest_stream": _FakeStream(),
                        "fragment_index": 1404,
                        "fragment_filename_sanitized": "frag",
                    }

            def _fake_orig(self_fd, ctx, data):
                ctx["dest_stream"].write(data)
                ctx.pop("fragment_filename_sanitized", None)

            fd = _FakeFD()
            with patch.object(runner, "_orig_append_fragment", _fake_orig):
                fd.ctx["fragment_index"] = 1
                fd.ctx["fragment_filename_sanitized"] = "init"
                runner._safe_append_fragment(fd, fd.ctx, init_90k)

                # Duplicate moov must be dropped as empty bytes
                self.assertEqual(written[0], b"")
                self.assertEqual(fd.ctx["fragment_index"], 1404)

                fd.ctx["fragment_index"] = 1404
                fd.ctx["fragment_filename_sanitized"] = "seg1404"
                runner._safe_append_fragment(fd, fd.ctx, moof_90k)

            self.assertNotIn(b"moov", written[1])
            # Confirm video tfdt inside appended moof was rescaled from 90kHz -> 24kHz
            self.assertIn(struct.pack(">Q", round(757664392 * 24000 / 90000)), written[1])

    def test_detect_and_repair_mp4_timescale_jump(self):
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.skipTest("ffmpeg/ffprobe not available in PATH")

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            src = td_path / "clean_24s.mp4"
            broken = td_path / "broken_jump.mp4"

            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-f", "lavfi", "-i", "testsrc=duration=24:size=160x90:rate=24000/1001",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=24",
                    "-c:v", "libx264", "-g", "24", "-bf", "0", "-video_track_timescale", "24000",
                    "-c:a", "aac", "-ar", "48000", "-movflags", "+faststart",
                    str(src),
                ],
                check=True,
            )

            # Artificially scale timestamps at t=12s by 90000/24000 (video) and 90000/48000 (audio)
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error", "-i", str(src), "-c", "copy",
                    "-bsf:v", "setts=dts='if(gte(DTS,288000),round(DTS*15/4),DTS)':pts='if(gte(DTS,288000),round(PTS*15/4),PTS)':duration='if(gte(DTS,288000),round(DURATION*15/4),DURATION)'",
                    "-bsf:a", "setts=dts='if(gte(DTS,576000),round(DTS*15/8),DTS)':pts='if(gte(DTS,576000),round(PTS*15/8),PTS)':duration='if(gte(DTS,576000),round(DURATION*15/8),DURATION)'",
                    "-movflags", "+faststart",
                    str(broken),
                ],
                check=True,
            )

            self.assertTrue(downloader_mod.inspect_mp4_integrity(broken)["has_gaps"])
            jumps = downloader_mod._detect_mp4_timescale_jump(broken)
            self.assertIn("vide", jumps)
            self.assertIn("soun", jumps)
            self.assertEqual((jumps["vide"]["orig_ts"], jumps["vide"]["new_ts"]), (24000, 90000))
            self.assertEqual((jumps["soun"]["orig_ts"], jumps["soun"]["new_ts"]), (48000, 90000))

            self.assertTrue(downloader_mod.repair_mp4_timescale_jump(broken))
            self.assertFalse(downloader_mod.inspect_mp4_integrity(broken)["has_gaps"])

            dur_out = subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(broken)],
                text=True,
            ).strip()
            self.assertAlmostEqual(float(dur_out), 24.0, delta=0.5)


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
        self.assertIn("player-sub-fix-drift-btn", html)
        self.assertIn("applyTwoPointDriftFix", html)
        cdn_refs = re.findall(r'<(?:script|link)\b[^>]+(?:src|href)=["\']https://cdn\.[^"\']+["\']', html, re.I)
        self.assertEqual(cdn_refs, [], f"Unexpected external CDN tags: {cdn_refs}")

    def test_userscript_markers(self):
        js = (REPO_ROOT / "frontend" / "viddor-sniffer.user.js").read_text(encoding="utf-8")
        self.assertIn("@version", js)
        self.assertIn("isSubtitleContentText", js)
        self.assertIn("extractSubtitlesFromJsonCatalog", js)
        self.assertNotIn("@connect      *", js)
        self.assertIn("viddor-stream-select", js)
        self.assertIn("viddor-clear-btn", js)
        self.assertIn("seenResourceUrls", js)


class TestAuditFixes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.downloads_dir = Path(self.tmp.name) / "downloads"
        self.movies_dir = self.downloads_dir / "Movies"
        self.movies_dir.mkdir(parents=True, exist_ok=True)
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

    def test_legitimate_part_and_temp_movies_are_never_hidden_or_deleted(self):
        dune_p2 = self.movies_dir / "Dune.Part.Two.mp4"
        dune_p2_sub = self.movies_dir / "Dune.Part.Two.English.vtt"
        tempest = self.movies_dir / "The.Tempest.mp4"
        real_part = self.movies_dir / "Broken.mp4.part"
        real_tsfix = self.movies_dir / "Repair_tsfix.mp4"
        real_temp = self.movies_dir / "Clip.temp.mp4"
        for p in (dune_p2, tempest, real_part, real_tsfix, real_temp):
            p.write_bytes(b"0" * 512)
        dune_p2_sub.write_text("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHi\n", encoding="utf-8")

        files = [f.name for f in storage_mod.list_downloaded_files(bypass_cache=True)]
        self.assertIn("Dune.Part.Two.mp4", files)
        self.assertIn("The.Tempest.mp4", files)
        self.assertNotIn("Broken.mp4.part", files)
        self.assertNotIn("Repair_tsfix.mp4", files)
        self.assertNotIn("Clip.temp.mp4", files)

        res = storage_mod.cleanup_trash_files()
        self.assertTrue(dune_p2.exists())
        self.assertTrue(dune_p2_sub.exists())
        self.assertTrue(tempest.exists())
        self.assertFalse(real_part.exists())
        self.assertFalse(real_tsfix.exists())
        self.assertFalse(real_temp.exists())
        self.assertGreaterEqual(res["deleted_count"], 3)

    def test_longest_stem_companion_ownership_on_delete_and_move(self):
        dune = self.movies_dir / "Dune.mp4"
        dune_sub = self.movies_dir / "Dune.English.vtt"
        dune21 = self.movies_dir / "Dune.2021.mp4"
        dune21_sub = self.movies_dir / "Dune.2021.English.vtt"
        dune21_img = self.movies_dir / "Dune.2021.jpg"
        for p in (dune, dune_sub, dune21, dune21_sub, dune21_img):
            p.write_bytes(b"X" * 128)

        # Moving Dune.mp4 must NOT steal Dune.2021.* companions
        self.assertTrue(storage_mod.move_downloaded_file("Movies/Dune.mp4", "Archive"))
        self.assertTrue((self.downloads_dir / "Archive" / "Dune.mp4").exists())
        self.assertTrue((self.downloads_dir / "Archive" / "Dune.English.vtt").exists())
        self.assertTrue(dune21.exists())
        self.assertTrue(dune21_sub.exists())
        self.assertTrue(dune21_img.exists())

        # Move back and test delete isolation
        self.assertTrue(storage_mod.move_downloaded_file("Archive/Dune.mp4", "Movies"))
        self.assertTrue(storage_mod.delete_downloaded_file("Movies/Dune.mp4"))
        self.assertFalse(dune.exists())
        self.assertFalse(dune_sub.exists())
        self.assertTrue(dune21.exists())
        self.assertTrue(dune21_sub.exists())
        self.assertTrue(dune21_img.exists())

    def test_same_origin_api_guard_and_ssrf_filter(self):
        # Cross-origin browser request blocked
        code, _, _ = _asgi_request(
            main_mod.app, "GET", "/api/files",
            headers={"Host": "localhost:8080", "Origin": "https://evil-ad-site.example"},
        )
        self.assertEqual(code, 403)

        # Same-origin browser request allowed
        code, _, _ = _asgi_request(
            main_mod.app, "GET", "/api/health",
            headers={"Host": "localhost:8080", "Origin": "http://localhost:8080"},
        )
        self.assertEqual(code, 200)

        # Requests with no Origin header (GM_xmlhttpRequest / CLI) allowed
        code, _, _ = _asgi_request(main_mod.app, "GET", "/api/health")
        self.assertEqual(code, 200)

        # SSRF filtering
        self.assertFalse(downloader_mod.is_valid_media_target("http://localhost:8080/api/files"))
        self.assertFalse(downloader_mod.is_valid_media_target("http://127.0.0.1:8080/api/health"))
        self.assertFalse(downloader_mod.is_valid_media_target("http://169.254.169.254/latest/meta-data/"))
        self.assertFalse(downloader_mod.is_valid_media_target("http://192.168.1.50/secret.mp4"))
        self.assertTrue(downloader_mod.is_valid_media_target("https://example.com/movie.m3u8"))
        self.assertTrue(downloader_mod.is_valid_media_target("magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"))

    def test_cookies_reject_malformed_lines(self):
        bad_text = "not a cookie line\njust garbage\n"
        self.assertFalse(cookies_mod._has_cookie_entries(bad_text))
        mixed = (
            "bad line without tabs\n"
            ".example.com\tTRUE\t/\tTRUE\t1893456000\tsid\tabc123\n"
        )
        merged = cookies_mod.merge_netscape_cookies("", mixed)
        self.assertIn("sid\tabc123", merged)
        self.assertNotIn("bad line", merged)

    def test_hls_slicer_preserves_rotating_key_and_map(self):
        playlist = "\n".join([
            "#EXTM3U",
            "#EXT-X-VERSION:6",
            '#EXT-X-MAP:URI="init0.mp4"',
            '#EXT-X-KEY:METHOD=AES-128,URI="key0.bin"',
            "#EXTINF:6.0,",
            "seg0.m4s",
            '#EXT-X-KEY:METHOD=AES-128,URI="key1.bin"',
            "#EXTINF:6.0,",
            "seg1.m4s",
            "#EXTINF:6.0,",
            "seg2.m4s",
            "#EXT-X-ENDLIST",
        ])
        out = downloader_mod._slice_media_playlist_text(
            playlist, "https://cdn.example.com/v/index.m3u8", start_sec=12.0, end_sec=18.0
        )
        self.assertIsNotNone(out)
        self.assertIn('URI="https://cdn.example.com/v/init0.mp4"', out)
        self.assertIn('URI="https://cdn.example.com/v/key1.bin"', out)
        self.assertIn("https://cdn.example.com/v/seg2.m4s", out)
        self.assertNotIn("seg0.m4s", out)
        self.assertNotIn("seg1.m4s", out)

    def test_custom_title_dotfile_and_ipv6_userscript_host(self):
        req = DownloadRequest(urls=["https://example.com/v.mp4"], custom_title="...hidden..")
        job = JobInfo(id="t1", url="https://example.com/v.mp4", title="t", created_at="2026-12-28 00:00:00")
        with patch.object(downloader_mod, "DOWNLOAD_DIR", self.downloads_dir):
            cmd = downloader_mod.DownloadManager()._build_command(job, req)
        out_tmpl = cmd[cmd.index("-o") + 1]
        self.assertTrue(Path(out_tmpl).name.startswith("hidden."))

        code, _, body = _asgi_request(
            main_mod.app, "GET", "/viddor-sniffer.user.js", headers={"Host": "[::1]:8080"}
        )
        self.assertEqual(code, 200)
        text = body.decode("utf-8")
        self.assertNotIn("@connect      [\n", text)

    def test_frontend_deeplink_and_player_cleanup_fixes(self):
        app_js = (REPO_ROOT / "frontend" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("safeDecode(targetUrl)", app_js)
        self.assertNotIn("safeDecode(refUrl)", app_js)
        self.assertIn("params.getAll('sub')", app_js)

        lib_js = (REPO_ROOT / "frontend" / "js" / "library.js").read_text(encoding="utf-8")
        self.assertIn("matchedFile.modified || matchedFile.modified_at", lib_js)
        self.assertIn("video.onloadstart = null;", lib_js)
        self.assertIn("_subAttachTimer", lib_js)

        queue_js = (REPO_ROOT / "frontend" / "js" / "queue.js").read_text(encoding="utf-8")
        self.assertRegex(queue_js, r"(?m)^let lastCompletedCount = -1;")

    def test_audio_only_badge_and_english_sub_langs(self):
        app_js = (REPO_ROOT / "frontend" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn("Audio Only", app_js)
        self.assertIn("isAudioOnly", app_js)

        req = DownloadRequest(urls=["https://www.youtube.com/watch?v=dQw4w9WgXcQ"], embed_subtitles=True)
        job = JobInfo(id="yt1", url=req.urls[0], title="YT", created_at="2026-12-29 12:00:00")
        with patch.object(downloader_mod, "DOWNLOAD_DIR", self.downloads_dir):
            cmd = downloader_mod.DownloadManager()._build_command(job, req)
        self.assertIn("--sub-langs", cmd)
        self.assertEqual(cmd[cmd.index("--sub-langs") + 1], "en.*,en-orig,-live_chat")

    def test_expired_token_detection_and_refresh_link_endpoint(self):
        # Goldenkite ?s=s1.<ts> style and generic ?exp=<ts> style
        expired_url = "https://cdn.example.com/vd/abc/index.m3u8?s=s1.1700000000.4.sig&x=0"
        self.assertEqual(downloader_mod._get_url_token_expiry(expired_url), 1700000000)
        self.assertEqual(
            downloader_mod._get_url_token_expiry("https://cdn.example.com/v.m3u8?exp=1700000123"),
            1700000123,
        )
        self.assertIsNone(downloader_mod._get_url_token_expiry("https://cdn.example.com/v.m3u8"))

        err_msg = downloader_mod.extract_clean_error_message(
            ["ERROR: Unable to download webpage: HTTP Error 403: Forbidden"],
            exit_code=1,
            target_url=expired_url,
        )
        self.assertIn("Stream Link Expired", err_msg)
        self.assertIn("Refresh Link", err_msg)

        # Test POST /api/queue/{job_id}/refresh-link preserving custom_title & category
        mgr = downloader_mod.DownloadManager()
        req = DownloadRequest(
            urls=[expired_url],
            custom_title="Outside the Wire",
            category="CIneby",
            custom_referer="https://vidfast.vc/movie/775996",
        )
        job = JobInfo(
            id="ref12345",
            url=expired_url,
            title="Outside the Wire.mp4",
            status="failed",
            progress=95.7,
            created_at="2026-12-29 19:59:09",
            request_params=req.model_dump(),
        )
        setattr(job, "_request", req)
        mgr.jobs[job.id] = job
        with patch.object(main_mod, "manager", mgr), \
             patch.object(downloader_mod, "QUEUE_FILE", Path(self.tmp.name) / "queue.json"):
            # Reject invalid/SSRF URL
            code, _, _ = _asgi_request(
                main_mod.app, "POST", "/api/queue/ref12345/refresh-link",
                json_body={"url": "http://127.0.0.1:8080/secret.m3u8"},
            )
            self.assertEqual(code, 400)

            # Reject unknown job
            code, _, _ = _asgi_request(
                main_mod.app, "POST", "/api/queue/nope0000/refresh-link",
                json_body={"url": "https://cdn.example.com/fresh.m3u8"},
            )
            self.assertEqual(code, 404)

            # Valid refresh preserves title, category, referer, and progress
            fresh_url = "https://cdn.example.com/vd/abc/index.m3u8?s=s1.1900000000.4.newsig&x=0"
            code, _, body = _asgi_request(
                main_mod.app, "POST", "/api/queue/ref12345/refresh-link",
                json_body={"url": fresh_url},
            )
            self.assertEqual(code, 200)
            updated = json.loads(body)["job"]
            self.assertEqual(updated["url"], fresh_url)
            self.assertEqual(updated["status"], "queued")
            self.assertEqual(updated["progress"], 95.7)
            self.assertEqual(updated["request_params"]["custom_title"], "Outside the Wire")
            self.assertEqual(updated["request_params"]["category"], "CIneby")
            self.assertEqual(updated["request_params"]["custom_referer"], "https://vidfast.vc/movie/775996")

    def test_settings_speed_limit_and_basic_auth(self):
        from backend.app import settings as settings_mod

        cfg_file = Path(self.tmp.name) / "config.json"
        with patch.object(settings_mod, "CONFIG_FILE", cfg_file), \
             patch.object(settings_mod, "_CACHED_SETTINGS", None):
            # Reject invalid speed limit
            with self.assertRaises(ValueError):
                settings_mod.AppSettings(speed_limit="fast")

            # Save valid settings and verify endpoint + --limit-rate in command
            code, _, body = _asgi_request(
                main_mod.app, "POST", "/api/settings",
                json_body={"max_concurrent": 4, "speed_limit": "5m", "default_quality": "1080", "default_category": "Movies", "autoplay_next": False},
            )
            self.assertEqual(code, 200)
            saved = json.loads(body)["settings"]
            self.assertEqual(saved["speed_limit"], "5M")
            self.assertEqual(saved["max_concurrent"], 4)
            self.assertFalse(saved["autoplay_next"])

            code, _, body = _asgi_request(main_mod.app, "GET", "/api/settings")
            self.assertEqual(code, 200)
            self.assertIn("ytdlp_version", json.loads(body))

            req = DownloadRequest(urls=["https://example.com/v.mp4"])
            job = JobInfo(id="sl1", url=req.urls[0], title="SL", created_at="2026-12-30 12:00:00")
            with patch.object(downloader_mod, "DOWNLOAD_DIR", self.downloads_dir):
                cmd = downloader_mod.DownloadManager()._build_command(job, req)
            self.assertIn("--limit-rate", cmd)
            self.assertEqual(cmd[cmd.index("--limit-rate") + 1], "5M")

        # VIDDOR_AUTH Basic Auth gate
        auth_tok = base64.b64encode(b"admin:secret123").decode("ascii")
        with patch.object(main_mod, "VIDDOR_AUTH", "admin:secret123"):
            code, _, _ = _asgi_request(main_mod.app, "GET", "/api/health")
            self.assertEqual(code, 200)
            code, hdrs, _ = _asgi_request(main_mod.app, "GET", "/api/files")
            self.assertEqual(code, 401)
            self.assertIn("www-authenticate", hdrs)
            code, _, _ = _asgi_request(main_mod.app, "GET", "/api/files", headers={"Authorization": f"Basic {auth_tok}"})
            self.assertEqual(code, 200)

    def test_rename_file_and_delete_single_queue_job(self):
        orig = self.movies_dir / "master.mp4"
        orig_sub = self.movies_dir / "master.English.vtt"
        orig_img = self.movies_dir / "master.jpg"
        sib = self.movies_dir / "master.2025.mp4"
        sib_sub = self.movies_dir / "master.2025.English.vtt"
        for p in (orig, orig_sub, orig_img, sib, sib_sub):
            p.write_bytes(b"Z" * 128)

        # Rename master.mp4 -> Arrival (preserves .mp4 and leaves master.2025.* untouched)
        code, _, body = _asgi_request(
            main_mod.app, "POST", "/api/files/rename",
            json_body={"relative_path": "Movies/master.mp4", "new_name": "Arrival"},
        )
        self.assertEqual(code, 200)
        res = json.loads(body)
        self.assertEqual(res["name"], "Arrival.mp4")
        self.assertEqual(res["renamed_companions"], 2)
        self.assertTrue((self.movies_dir / "Arrival.mp4").exists())
        self.assertTrue((self.movies_dir / "Arrival.English.vtt").exists())
        self.assertTrue((self.movies_dir / "Arrival.jpg").exists())
        self.assertTrue(sib.exists())
        self.assertTrue(sib_sub.exists())

        # Conflict -> 409
        code, _, _ = _asgi_request(
            main_mod.app, "POST", "/api/files/rename",
            json_body={"relative_path": "Movies/Arrival.mp4", "new_name": "master.2025.mp4"},
        )
        self.assertEqual(code, 409)

        # Delete single queue job
        mgr = downloader_mod.DownloadManager()
        mgr.jobs["done1"] = JobInfo(id="done1", url="https://example.com/1.mp4", title="Done", status="failed", created_at="2026-12-30 12:00:00")
        mgr.jobs["act1"] = JobInfo(id="act1", url="https://example.com/2.mp4", title="Active", status="downloading", created_at="2026-12-30 12:00:00")
        with patch.object(main_mod, "manager", mgr), \
             patch.object(downloader_mod, "QUEUE_FILE", Path(self.tmp.name) / "queue.json"):
            code, _, _ = _asgi_request(main_mod.app, "DELETE", "/api/queue/act1")
            self.assertEqual(code, 409)
            code, _, _ = _asgi_request(main_mod.app, "DELETE", "/api/queue/done1")
            self.assertEqual(code, 200)
            self.assertNotIn("done1", mgr.jobs)

    def test_online_subtitle_ssrf_and_new_frontend_markers(self):
        code, _, _ = _asgi_request(
            main_mod.app, "POST", "/api/files/subtitle/download",
            json_body={"path": "Movies/nope.mp4", "url": "http://127.0.0.1:8080/evil.srt"},
        )
        self.assertEqual(code, 400)

        html = (REPO_ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        for marker in ("settings-modal", "rename-file-modal", "library-bulk-bar", "player-sub-view-search"):
            self.assertIn(marker, html)

        lib_js = (REPO_ROOT / "frontend" / "js" / "library.js").read_text(encoding="utf-8")
        for marker in ("PLAYBACK_POS_KEY", "bulkDeleteSelected", "promptRenameFile", "searchOnlineSubtitlesForPlayer", "_playNextVideoInLibrary"):
            self.assertIn(marker, lib_js)

        us_js = (REPO_ROOT / "frontend" / "viddor-sniffer.user.js").read_text(encoding="utf-8")
        self.assertIn("viddor-refresh-job-box", us_js)


if __name__ == "__main__":
    unittest.main()
