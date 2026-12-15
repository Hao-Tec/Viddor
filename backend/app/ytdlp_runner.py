"""
Viddor yt-dlp execution runner.
Patches CDN image extensions (.img thumbnails), handles empty TTML subtitles,
and prevents GEM raster decoding errors before invoking yt-dlp CLI.
"""
import os
import sys
import shutil
import yt_dlp.utils._utils
import yt_dlp.postprocessor.ffmpeg

# 1. Register CDN thumbnail extensions (.img, .image) to prevent _UnsafeExtensionError on MSN/Akamai/TikTok
yt_dlp.utils._utils._UnsafeExtensionError.ALLOWED_EXTENSIONS = (
    yt_dlp.utils._utils._UnsafeExtensionError.ALLOWED_EXTENSIONS | {'img', 'image'}
)

# 2. Patch dfxp2srt to safely handle empty TTML subtitle files without crashing the download
_orig_dfxp2srt = yt_dlp.utils._utils.dfxp2srt

def _safe_dfxp2srt(dfxp_data):
    try:
        return _orig_dfxp2srt(dfxp_data)
    except ValueError as e:
        if "Invalid dfxp/TTML subtitle" in str(e):
            # Return valid empty subtitle cue so ffmpeg embedder succeeds
            return "1\n00:00:00,000 --> 00:00:00,100\n \n"
        raise

yt_dlp.utils._utils.dfxp2srt = _safe_dfxp2srt
yt_dlp.postprocessor.ffmpeg.dfxp2srt = _safe_dfxp2srt

# 3. Patch FFmpegThumbnailsConvertorPP to prevent ffmpeg from misinterpreting JPEG .img/.image files as Atari GEM images
_orig_convert_thumbnail = yt_dlp.postprocessor.ffmpeg.FFmpegThumbnailsConvertorPP.convert_thumbnail

def _safe_convert_thumbnail(self, thumbnail_filename, target_ext):
    thumbnail_conv_filename = yt_dlp.utils._utils.replace_extension(thumbnail_filename, target_ext)
    self.to_screen(f'Converting thumbnail "{thumbnail_filename}" to {target_ext}')

    # Check magic bytes: if already a JPEG, PNG, or WebP matching target, avoid FFmpeg re-encoding
    try:
        with open(thumbnail_filename, 'rb') as f:
            hdr = f.read(32)
        if hdr.startswith(b'\xff\xd8\xff') and target_ext in ('jpg', 'jpeg'):
            shutil.copyfile(thumbnail_filename, thumbnail_conv_filename)
            return thumbnail_conv_filename
        if hdr.startswith(b'\x89PNG') and target_ext == 'png':
            shutil.copyfile(thumbnail_filename, thumbnail_conv_filename)
            return thumbnail_conv_filename
        if hdr.startswith(b'RIFF') and b'WEBP' in hdr and target_ext == 'webp':
            shutil.copyfile(thumbnail_filename, thumbnail_conv_filename)
            return thumbnail_conv_filename
    except Exception:
        pass

    # When FFmpeg conversion is required, ensure input demuxer/codec is explicitly specified
    # so FFmpeg never mistakes .img for Atari GEM raster
    _, source_ext = os.path.splitext(thumbnail_filename)
    input_args = []
    try:
        with open(thumbnail_filename, 'rb') as f:
            hdr = f.read(32)
        if hdr.startswith(b'\xff\xd8\xff'):
            input_args = ['-f', 'mjpeg']
        elif hdr.startswith(b'\x89PNG'):
            input_args = ['-f', 'image2', '-c:v', 'png']
        elif hdr.startswith(b'RIFF') and b'WEBP' in hdr:
            input_args = ['-f', 'image2', '-c:v', 'webp']
        else:
            input_args = [] if source_ext == '.gif' else ['-f', 'image2', '-pattern_type', 'none']
    except Exception:
        input_args = [] if source_ext == '.gif' else ['-f', 'image2', '-pattern_type', 'none']

    self.real_run_ffmpeg(
        [(thumbnail_filename, input_args)],
        [(thumbnail_conv_filename, self._options(target_ext))]
    )
    return thumbnail_conv_filename

yt_dlp.postprocessor.ffmpeg.FFmpegThumbnailsConvertorPP.convert_thumbnail = _safe_convert_thumbnail

import yt_dlp
import yt_dlp.downloader.fragment


def _strip_disguised_ts_prefix(frag_content: bytes) -> bytes:
    """Strips prepended fake image/CDN headers (e.g. 70-byte 1x1 PNG) from MPEG-TS HLS fragments."""
    if not frag_content or len(frag_content) < 189:
        return frag_content
    # Already clean 188-byte MPEG-TS or ISO-BMFF container (MP4/fMP4)
    if frag_content[0] == 0x47 and frag_content[188] == 0x47:
        return frag_content
    if len(frag_content) >= 8 and frag_content[4:8] in (b"ftyp", b"styp", b"moof", b"sidx"):
        return frag_content

    # Fast path: fake PNG header (\x89PNG\r\n\x1a\n ... IEND + 4-byte CRC) before 0x47 TS sync
    if frag_content.startswith(b"\x89PNG\r\n\x1a\n"):
        iend = frag_content.find(b"IEND", 8, 4096)
        if iend != -1:
            ts_off = iend + 8
            if ts_off < len(frag_content) and frag_content[ts_off] == 0x47 and (
                (len(frag_content) - ts_off) % 188 == 0
                or (ts_off + 188 < len(frag_content) and frag_content[ts_off + 188] == 0x47)
            ):
                return frag_content[ts_off:]

    # Generic fallback for disguised GIF/JPEG/WebP/BMP prefixes before 188-byte aligned TS packets
    if len(frag_content) >= 377:
        max_scan = min(4096, len(frag_content) - 377)
        pos = frag_content.find(b"\x47", 1, max_scan)
        while pos != -1:
            if (
                (len(frag_content) - pos) % 188 == 0
                and frag_content[pos + 188] == 0x47
                and frag_content[pos + 376] == 0x47
            ):
                return frag_content[pos:]
            pos = frag_content.find(b"\x47", pos + 1, max_scan)

    return frag_content


_orig_append_fragment = yt_dlp.downloader.fragment.FragmentFD._append_fragment


def _safe_append_fragment(self, ctx, frag_content):
    if isinstance(frag_content, (bytes, bytearray)):
        frag_content = _strip_disguised_ts_prefix(bytes(frag_content))
    return _orig_append_fragment(self, ctx, frag_content)


yt_dlp.downloader.fragment.FragmentFD._append_fragment = _safe_append_fragment

# 4. Patch _write_subtitles so subtitle failures (e.g. HTTP 429 Too Many Requests) warn instead of aborting the download
_orig_write_subtitles = yt_dlp.YoutubeDL._write_subtitles

def _safe_write_subtitles(self, *args, **kwargs):
    orig_ignore = self.params.get('ignoreerrors')
    self.params['ignoreerrors'] = True
    try:
        return _orig_write_subtitles(self, *args, **kwargs)
    finally:
        self.params['ignoreerrors'] = orig_ignore

yt_dlp.YoutubeDL._write_subtitles = _safe_write_subtitles

if __name__ == "__main__":
    sys.exit(yt_dlp.main())
