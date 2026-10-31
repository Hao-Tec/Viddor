import asyncio
import json
import os
import re
import shutil
import sys
import uuid
from datetime import datetime
from typing import Dict, List, Optional, Set
from .config import DOWNLOAD_DIR, COOKIES_FILE, MAX_CONCURRENT
from .models import DownloadRequest, JobInfo

# ANSI escape sequence stripper for clean logs
ANSI_ESCAPE = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')

# Regex patterns for parsing yt-dlp output
PROGRESS_PATTERN = re.compile(r'\[download\]\s+(\d+\.?\d*)%\s+of\s+(?:~?\s*)(\S+)\s+at\s+(\S+)\s+ETA\s+(\S+)')
DESTINATION_PATTERN = re.compile(r'\[download\] Destination:\s+(.+)')
ALREADY_DOWNLOADED_PATTERN = re.compile(r'\[download\]\s+(.+)\s+has already been downloaded')
MERGER_PATTERN = re.compile(r'\[Merger\] Merging formats into "(.+)"')

class DownloadManager:
    def __init__(self):
        self.jobs: Dict[str, JobInfo] = {}
        self.active_processes: Dict[str, asyncio.subprocess.Process] = {}
        self.queue: asyncio.Queue[str] = asyncio.Queue()
        self.terminal_subscribers: Set[asyncio.Queue] = set()
        self.status_subscribers: Set[asyncio.Queue] = set()
        self.recent_logs: List[str] = []
        self.max_recent_logs: int = 400
        self.worker_tasks: List[asyncio.Task] = []
        self._running = False

    async def start(self):
        if self._running:
            return
        self._running = True
        for i in range(MAX_CONCURRENT):
            task = asyncio.create_task(self._worker(f"worker-{i+1}"))
            self.worker_tasks.append(task)
        await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [System] Viddor core engine initialized. {MAX_CONCURRENT} workers ready.")

    async def stop(self):
        self._running = False
        for task in self.worker_tasks:
            task.cancel()
        for pid, proc in list(self.active_processes.items()):
            try:
                proc.terminate()
            except Exception:
                pass

    def subscribe_terminal(self) -> asyncio.Queue:
        q = asyncio.Queue()
        self.terminal_subscribers.add(q)
        return q

    def unsubscribe_terminal(self, q: asyncio.Queue):
        self.terminal_subscribers.discard(q)

    def clear_logs(self):
        self.recent_logs.clear()

    def subscribe_status(self) -> asyncio.Queue:
        q = asyncio.Queue()
        self.status_subscribers.add(q)
        return q

    def unsubscribe_status(self, q: asyncio.Queue):
        self.status_subscribers.discard(q)

    async def broadcast_log(self, text: str):
        clean_text = ANSI_ESCAPE.sub('', text).strip('\r\n')
        if not clean_text:
            return
        
        self.recent_logs.append(clean_text)
        if len(self.recent_logs) > self.max_recent_logs:
            self.recent_logs.pop(0)

        for q in list(self.terminal_subscribers):
            try:
                await q.put(clean_text)
            except Exception:
                pass

    async def broadcast_status(self):
        jobs_data = [job.model_dump() for job in self.jobs.values()]
        payload = json.dumps({"type": "queue_update", "jobs": jobs_data})
        for q in list(self.status_subscribers):
            try:
                await q.put(payload)
            except Exception:
                pass

    async def add_jobs(self, request: DownloadRequest) -> List[str]:
        job_ids = []
        for raw_url in request.urls:
            url = raw_url.strip()
            if not url or url.startswith("#"):
                continue
            job_id = str(uuid.uuid4())[:8]
            job = JobInfo(
                id=job_id,
                url=url,
                title=f"Queued: {url[:50]}...",
                status="queued",
                created_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            )
            # Store metadata on job object
            setattr(job, "_request", request)
            self.jobs[job_id] = job
            job_ids.append(job_id)
            await self.queue.put(job_id)
            await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Queue] Job #{job_id} queued: {url}")
        
        await self.broadcast_status()
        return job_ids

    async def cancel_job(self, job_id: str) -> bool:
        if job_id in self.active_processes:
            proc = self.active_processes[job_id]
            try:
                proc.terminate()
                await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Queue] Job #{job_id} process terminated.")
            except Exception:
                pass
            del self.active_processes[job_id]
        
        if job_id in self.jobs:
            self.jobs[job_id].status = "cancelled"
            await self.broadcast_status()
            return True
        return False

    async def retry_job(self, job_id: str) -> bool:
        if job_id in self.jobs:
            job = self.jobs[job_id]
            job.status = "queued"
            job.progress = 0.0
            job.speed = "0 KiB/s"
            job.eta = "--:--"
            job.error = None
            await self.queue.put(job_id)
            await self.broadcast_status()
            await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Queue] Job #{job_id} requeued.")
            return True
        return False

    async def clear_completed(self):
        to_del = [jid for jid, j in self.jobs.items() if j.status in ("completed", "failed", "cancelled")]
        for jid in to_del:
            del self.jobs[jid]
        await self.broadcast_status()

    def _build_command(self, job: JobInfo, req: DownloadRequest) -> List[str]:
        # Using yt-dlp executable or python -m yt_dlp
        cmd = [sys.executable, "-m", "yt_dlp", "--newline", "--no-colors"]

        # Output template
        output_tmpl = str(DOWNLOAD_DIR / "%(title)s [%(id)s].%(ext)s")
        cmd.extend(["-o", output_tmpl])

        # Playlist mode: only download whole playlist if explicitly checked
        if req.download_playlist:
            cmd.append("--yes-playlist")
        else:
            cmd.append("--no-playlist")

        # Fault tolerance: continue downloading other items if one has an error (e.g., private video or missing subtitle)
        cmd.extend(["--ignore-errors", "--no-abort-on-error"])

        # Custom Referer / Origin header (for anti-hotlinking CDN streams like OpenResty / Cloudflare)
        if req.custom_referer and req.custom_referer.strip():
            ref = req.custom_referer.strip()
            cmd.extend(["--referer", ref, "--add-header", f"Origin: {ref}"])

        # Cookie integration
        if req.cookies_enabled and COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 0:
            cmd.extend(["--cookies", str(COOKIES_FILE)])

        # Anti-detection & network resiliency options
        cmd.extend([
            "--user-agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
            "--socket-timeout", "30",
            "--retries", "10",
            "--fragment-retries", "10",
            "--concurrent-fragments", "4"
        ])

        # YouTube extractor client selection for bypassing bot checks
        if req.player_client and req.player_client != "default":
            cmd.extend(["--extractor-args", f"youtube:player_client={req.player_client}"])
        else:
            # Fallback chain to ensure robustness
            cmd.extend(["--extractor-args", "youtube:player_client=android,web"])

        # Container & Format validation
        quality = req.quality
        is_audio = quality.startswith("audio-")

        if is_audio:
            # Map or validate audio container format
            audio_fmt = "mp3" if quality == "audio-mp3" else "m4a"
            if req.format_container.lower() in ["mp3", "m4a", "wav", "flac", "opus"]:
                audio_fmt = req.format_container.lower()
            cmd.extend([
                "-x",
                "--audio-format", audio_fmt,
                "--audio-quality", "0" if audio_fmt != "mp3" else "320K"
            ])
        else:
            # Validate video container format
            video_fmt = req.format_container.lower() if req.format_container.lower() in ["mp4", "mkv", "webm"] else "mp4"
            if quality in ["2160", "1440", "1080", "720", "480"]:
                cmd.extend([
                    "-f", f"bestvideo[height<={quality}]+bestaudio/best[height<={quality}]/best",
                    "--merge-output-format", video_fmt
                ])
            else:
                # Best available video + audio
                cmd.extend([
                    "-f", "bestvideo+bestaudio/best",
                    "--merge-output-format", video_fmt
                ])

        # Thumbnails & Subtitles
        if req.embed_thumbnail:
            cmd.extend(["--write-thumbnail", "--convert-thumbnails", "jpg"])
        if req.embed_subtitles and not is_audio:
            # Download English subtitles only to prevent 429 rate limit spam
            cmd.extend(["--write-sub", "--write-auto-sub", "--sub-lang", "en.*,en", "--embed-subs", "--compat-options", "no-live-chat"])

        # URL
        cmd.append(job.url)
        return cmd

    async def _worker(self, worker_name: str):
        while self._running:
            try:
                job_id = await self.queue.get()
            except asyncio.CancelledError:
                break

            if job_id not in self.jobs:
                self.queue.task_done()
                continue

            job = self.jobs[job_id]
            if job.status == "cancelled":
                self.queue.task_done()
                continue

            req = getattr(job, "_request", DownloadRequest(urls=[job.url]))
            job.status = "downloading"
            await self.broadcast_status()
            await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [{worker_name}] Starting download for Job #{job_id}: {job.url}")

            cmd = self._build_command(job, req)
            
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT
                )
                self.active_processes[job_id] = proc

                last_broadcast_time = datetime.now().timestamp()

                while True:
                    line_bytes = await proc.stdout.readline()
                    if not line_bytes:
                        break
                    line = line_bytes.decode('utf-8', errors='replace').rstrip('\r\n')
                    
                    # Stream line directly to terminal
                    await self.broadcast_log(f"[{job_id}] {line}")

                    # Parse errors for user guidance
                    if "Unsupported URL" in line:
                        job.error = "Site loads player dynamically via JavaScript. Use direct .m3u8 stream link."
                        await self.broadcast_log(f"[{job_id}] Tip: This page loads its video player dynamically via JavaScript. To download it with Viddor, open the page in your browser, press F12 -> Network tab, filter for 'm3u8', and paste the stream URL.")
                    prog_match = PROGRESS_PATTERN.search(line)
                    if prog_match:
                        pct, total_str, spd, eta = prog_match.groups()
                        try:
                            job.progress = float(pct)
                            job.total_bytes_str = total_str
                            job.speed = spd
                            job.eta = eta
                        except ValueError:
                            pass

                    # Parse destination / filename
                    dest_match = DESTINATION_PATTERN.search(line)
                    if dest_match:
                        raw_dest = dest_match.group(1).strip()
                        job.filename = os.path.basename(raw_dest)
                        job.filepath = raw_dest
                        job.title = job.filename

                    already_match = ALREADY_DOWNLOADED_PATTERN.search(line)
                    if already_match:
                        raw_dest = already_match.group(1).strip()
                        job.filename = os.path.basename(raw_dest)
                        job.filepath = raw_dest
                        job.title = job.filename
                        job.progress = 100.0

                    merger_match = MERGER_PATTERN.search(line)
                    if merger_match:
                        job.status = "merging"
                        merged_dest = merger_match.group(1).strip()
                        job.filename = os.path.basename(merged_dest)
                        job.filepath = merged_dest

                    # Throttle status updates to UI to avoid flooding websockets
                    now = datetime.now().timestamp()
                    if now - last_broadcast_time > 0.4:
                        last_broadcast_time = now
                        await self.broadcast_status()

                await proc.wait()
                return_code = proc.returncode

                if job_id in self.active_processes:
                    del self.active_processes[job_id]

                if job.status == "cancelled":
                    await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] Cancelled by user.")
                elif return_code == 0:
                    job.status = "completed"
                    job.progress = 100.0
                    job.eta = "Done"
                    job.completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

                    # Automatically clean up intermediate subtitle and temporary part files
                    if job.filepath:
                        try:
                            fp = Path(job.filepath)
                            if fp.exists():
                                parent = fp.parent
                                prefix = fp.stem + "."
                                for item in parent.iterdir():
                                    if item.is_file() and item != fp and item.name.startswith(prefix):
                                        suffix_lower = item.suffix.lower()
                                        if suffix_lower in [".vtt", ".srt", ".part", ".ytdl", ".temp", ".tmp"] or ".vtt" in item.name.lower():
                                            try:
                                                item.unlink()
                                            except Exception:
                                                pass
                        except Exception:
                            pass

                    await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] Download finished successfully.")
                else:
                    job.status = "failed"
                    job.error = f"yt-dlp exited with code {return_code}"
                    await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] Download failed with exit code {return_code}")

            except Exception as e:
                job.status = "failed"
                job.error = str(e)
                await self.broadcast_log(f"[{datetime.now().strftime('%H:%M:%S')}] [Job #{job_id}] Exception: {str(e)}")
            finally:
                if job_id in self.active_processes:
                    del self.active_processes[job_id]
                await self.broadcast_status()
                self.queue.task_done()

# Global singleton
manager = DownloadManager()
