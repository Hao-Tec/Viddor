"""
Viddor yt-dlp execution runner.
Patches CDN image extensions (.img thumbnails), handles empty TTML subtitles,
and prevents GEM raster decoding errors before invoking yt-dlp CLI.
"""
import os
import struct
import sys
import shutil
from typing import Dict, Optional, Tuple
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


def _sanitize_hls_fragment(
    frag_content: bytes,
    expected_kind: Optional[str] = None,
) -> Tuple[bytes, Optional[str], Optional[str]]:
    """Strips disguised CDN image headers before 188-byte TS or fMP4 data without dropping fragment payloads."""
    if not frag_content:
        return frag_content, expected_kind, None

    # Valid clean 188-byte MPEG-TS
    if len(frag_content) >= 188 and frag_content[0] == 0x47 and (
        len(frag_content) == 188 or frag_content[188] == 0x47 or len(frag_content) % 188 == 0
    ):
        return frag_content, "mpegts", None

    # Valid clean ISO-BMFF / fMP4 segment
    if len(frag_content) >= 8 and frag_content[4:8] in (
        b"ftyp", b"styp", b"moof", b"sidx", b"mdat", b"emsg", b"free", b"prft"
    ):
        return frag_content, "fmp4", None

    # Valid WebVTT subtitle fragment
    if frag_content.lstrip(b"\xef\xbb\xbf \t\r\n").startswith((b"WEBVTT", b"X-TIMESTAMP-MAP")):
        return frag_content, "vtt", None

    # PNG-prefixed fragment (\x89PNG\r\n\x1a\n ... IEND + 4-byte CRC)
    if frag_content.startswith(b"\x89PNG\r\n\x1a\n"):
        iend = frag_content.find(b"IEND", 8, min(len(frag_content), 65536))
        if iend != -1:
            ts_off = iend + 8
            if ts_off < len(frag_content) and (len(frag_content) - ts_off) >= 188:
                if frag_content[ts_off] == 0x47 and (
                    (len(frag_content) - ts_off) % 188 == 0
                    or (ts_off + 188 < len(frag_content) and frag_content[ts_off + 188] == 0x47)
                ):
                    return frag_content[ts_off:], "mpegts", None
            if (len(frag_content) - ts_off) >= 8 and frag_content[ts_off + 4:ts_off + 8] in (
                b"ftyp", b"styp", b"moof", b"sidx"
            ):
                return frag_content[ts_off:], "fmp4", None

    # Generic disguised-prefix scan for GIF/JPEG/WebP/BMP before 188-byte aligned TS packets
    if len(frag_content) >= 377:
        max_scan = min(4096, len(frag_content) - 377)
        pos = frag_content.find(b"\x47", 1, max_scan)
        while pos != -1:
            rem = len(frag_content) - pos
            if rem % 188 == 0 and frag_content[pos + 188] == 0x47 and frag_content[pos + 376] == 0x47:
                return frag_content[pos:], "mpegts", None
            if (
                pos + 564 < len(frag_content)
                and frag_content[pos + 188] == 0x47
                and frag_content[pos + 376] == 0x47
                and frag_content[pos + 564] == 0x47
            ):
                aligned_len = (rem // 188) * 188
                return frag_content[pos:pos + aligned_len], "mpegts", None
            pos = frag_content.find(b"\x47", pos + 1, max_scan)

    # Pass all other payloads through unmodified — never drop or cut fragments
    return frag_content, expected_kind, None


def _strip_disguised_ts_prefix(frag_content: bytes) -> bytes:
    """Strips prepended fake image/CDN headers (e.g. 70-byte 1x1 PNG) from MPEG-TS HLS fragments."""
    clean, _, _ = _sanitize_hls_fragment(frag_content)
    return clean


def _iter_mp4_boxes_raw(buf: bytes, start: int, end: int):
    """Yields (box_type, header_len, box_start, payload_start, box_end) for ISOBMFF boxes."""
    pos = start
    while pos + 8 <= end:
        size, btype = struct.unpack_from(">I4s", buf, pos)
        hlen = 8
        if size == 1:
            if pos + 16 > end:
                break
            size = struct.unpack_from(">Q", buf, pos + 8)[0]
            hlen = 16
        elif size == 0:
            size = end - pos
        if size < hlen or pos + size > end:
            break
        yield btype, hlen, pos, pos + hlen, pos + size
        pos += size


def _is_fmp4_init_fragment(data: bytes) -> bool:
    """Returns True if data starts with an fMP4 initialization segment containing a moov box."""
    if not data or len(data) < 16:
        return False
    for btype, _, _, _, _ in _iter_mp4_boxes_raw(data, 0, len(data)):
        if btype == b"moov":
            return True
    return False


def _extract_fmp4_track_timescales(init_bytes: bytes) -> Dict[int, int]:
    """Parses {track_id: mdhd_timescale} from an fMP4 init segment (supports v0/v1 FullBoxes)."""
    scales: Dict[int, int] = {}
    if not init_bytes:
        return scales
    for btype, _, _, s, e in _iter_mp4_boxes_raw(init_bytes, 0, len(init_bytes)):
        if btype != b"moov":
            continue
        for t2, _, _, s2, e2 in _iter_mp4_boxes_raw(init_bytes, s, e):
            if t2 != b"trak":
                continue
            track_id = 0
            timescale = 0
            for t3, _, _, s3, e3 in _iter_mp4_boxes_raw(init_bytes, s2, e2):
                if t3 == b"tkhd" and s3 + 20 <= e3:
                    ver = init_bytes[s3]
                    if ver == 0 and s3 + 16 <= e3:
                        track_id = struct.unpack_from(">I", init_bytes, s3 + 12)[0]
                    elif ver == 1 and s3 + 24 <= e3:
                        track_id = struct.unpack_from(">I", init_bytes, s3 + 20)[0]
                elif t3 == b"mdia":
                    for t4, _, _, s4, e4 in _iter_mp4_boxes_raw(init_bytes, s3, e3):
                        if t4 == b"mdhd" and s4 + 16 <= e4:
                            ver = init_bytes[s4]
                            if ver == 0 and s4 + 16 <= e4:
                                timescale = struct.unpack_from(">I", init_bytes, s4 + 12)[0]
                            elif ver == 1 and s4 + 24 <= e4:
                                timescale = struct.unpack_from(">I", init_bytes, s4 + 20)[0]
            if track_id > 0 and timescale > 0:
                scales[track_id] = timescale
    return scales


def _rescale_fmp4_sidx_in_place(buf: bytearray, s: int, e: int, num: int, den: int) -> None:
    """Rescales timescale, earliest_presentation_time, and subsegment_duration inside an sidx box."""
    if s + 12 > e:
        return
    ver = buf[s]
    # reference_ID (4) + timescale (4)
    old_ts = struct.unpack_from(">I", buf, s + 8)[0]
    if old_ts <= 0 or old_ts == num:
        return
    new_ts = num if (old_ts == den) else max(1, min(0xFFFFFFFF, round(old_ts * num / den)))
    struct.pack_into(">I", buf, s + 8, new_ts)
    if ver == 0:
        if s + 24 > e:
            return
        old_ept = struct.unpack_from(">I", buf, s + 12)[0]
        struct.pack_into(">I", buf, s + 12, min(0xFFFFFFFF, round(old_ept * num / den)))
        ref_count = struct.unpack_from(">H", buf, s + 22)[0]
        off = s + 24
    else:
        if s + 32 > e:
            return
        old_ept = struct.unpack_from(">Q", buf, s + 12)[0]
        struct.pack_into(">Q", buf, s + 12, min(0xFFFFFFFFFFFFFFFF, round(old_ept * num / den)))
        ref_count = struct.unpack_from(">H", buf, s + 30)[0]
        off = s + 32
    for _ in range(ref_count):
        if off + 12 > e:
            break
        old_sd = struct.unpack_from(">I", buf, off + 4)[0]
        new_sd = max(1, min(0xFFFFFFFF, round(old_sd * num / den)))
        struct.pack_into(">I", buf, off + 4, new_sd)
        off += 12


def _rescale_fmp4_moof_timescale(
    frag_bytes: bytes,
    scale_ratios: Dict[int, Tuple[int, int]],
) -> bytes:
    """
    Rescales tfhd.default_sample_duration, tfdt.baseMediaDecodeTime, trun
    sample durations / composition offsets, and sidx boxes in-place when resuming
    from a mirror whose init.mp4 uses a different timescale (e.g. 90kHz vs 24kHz/48kHz).
    Box byte sizes stay identical so trun.data_offset remains exact.
    """
    if not frag_bytes or not scale_ratios:
        return frag_bytes
    buf = bytearray(frag_bytes)
    total_len = len(buf)

    for btype, _, _, s, e in _iter_mp4_boxes_raw(buf, 0, total_len):
        if btype == b"sidx" and s + 8 <= e:
            ref_id = struct.unpack_from(">I", buf, s + 4)[0]
            ratio = scale_ratios.get(ref_id)
            if ratio and ratio[0] > 0 and ratio[1] > 0 and ratio[0] != ratio[1]:
                _rescale_fmp4_sidx_in_place(buf, s, e, ratio[0], ratio[1])
            continue
        if btype != b"moof":
            continue
        for t2, _, _, s2, e2 in _iter_mp4_boxes_raw(buf, s, e):
            if t2 != b"traf":
                continue
            track_id = 0
            # First pass: locate track_ID in tfhd
            for t3, _, _, s3, e3 in _iter_mp4_boxes_raw(buf, s2, e2):
                if t3 == b"tfhd" and s3 + 8 <= e3:
                    track_id = struct.unpack_from(">I", buf, s3 + 4)[0]
                    break
            ratio = scale_ratios.get(track_id)
            if not ratio:
                continue
            num, den = ratio
            if num <= 0 or den <= 0 or num == den:
                continue

            # Second pass: rescale tfhd, tfdt, and trun timestamps in-place
            for t3, _, _, s3, e3 in _iter_mp4_boxes_raw(buf, s2, e2):
                if t3 == b"tfhd" and s3 + 8 <= e3:
                    flags = int.from_bytes(buf[s3 + 1:s3 + 4], "big")
                    off = s3 + 8
                    if flags & 0x000001:  # base-data-offset-present
                        off += 8
                    if flags & 0x000002:  # sample-description-index-present
                        off += 4
                    if flags & 0x000008 and off + 4 <= e3:  # default-sample-duration-present
                        old_dur = struct.unpack_from(">I", buf, off)[0]
                        new_dur = max(1, min(0xFFFFFFFF, round(old_dur * num / den)))
                        struct.pack_into(">I", buf, off, new_dur)
                elif t3 == b"tfdt" and s3 + 8 <= e3:
                    ver = buf[s3]
                    if ver == 0 and s3 + 8 <= e3:
                        old_bd = struct.unpack_from(">I", buf, s3 + 4)[0]
                        new_bd = min(0xFFFFFFFF, round(old_bd * num / den))
                        struct.pack_into(">I", buf, s3 + 4, new_bd)
                    elif ver == 1 and s3 + 12 <= e3:
                        old_bd = struct.unpack_from(">Q", buf, s3 + 4)[0]
                        new_bd = min(0xFFFFFFFFFFFFFFFF, round(old_bd * num / den))
                        struct.pack_into(">Q", buf, s3 + 4, new_bd)
                elif t3 == b"trun" and s3 + 8 <= e3:
                    ver = buf[s3]
                    flags = int.from_bytes(buf[s3 + 1:s3 + 4], "big")
                    sample_count = struct.unpack_from(">I", buf, s3 + 4)[0]
                    off = s3 + 8
                    if flags & 0x000001:  # data-offset-present
                        off += 4
                    if flags & 0x000004:  # first-sample-flags-present
                        off += 4
                    has_dur = bool(flags & 0x000100)
                    has_size = bool(flags & 0x000200)
                    has_flags = bool(flags & 0x000400)
                    has_cto = bool(flags & 0x000800)
                    if not (has_dur or has_cto):
                        continue

                    cum_in = 0
                    cum_out = 0
                    for _ in range(sample_count):
                        if has_dur:
                            if off + 4 > e3:
                                break
                            old_d = struct.unpack_from(">I", buf, off)[0]
                            cum_in += old_d
                            target_out = round(cum_in * num / den)
                            new_d = max(1, min(0xFFFFFFFF, target_out - cum_out))
                            cum_out += new_d
                            struct.pack_into(">I", buf, off, new_d)
                            off += 4
                        if has_size:
                            off += 4
                        if has_flags:
                            off += 4
                        if has_cto:
                            if off + 4 > e3:
                                break
                            if ver == 1:
                                old_c = struct.unpack_from(">i", buf, off)[0]
                                new_c = max(-0x80000000, min(0x7FFFFFFF, round(old_c * num / den)))
                                struct.pack_into(">i", buf, off, new_c)
                            else:
                                old_c = struct.unpack_from(">I", buf, off)[0]
                                new_c = max(0, min(0xFFFFFFFF, round(old_c * num / den)))
                                struct.pack_into(">I", buf, off, new_c)
                            off += 4
    return bytes(buf)


def _read_fmp4_init_scales_from_file(file_path: str) -> Optional[Dict[int, int]]:
    """
    Walks top-level ISOBMFF boxes iteratively using seek() so large metadata/cover boxes
    or moov atoms >64 KB are still detected reliably on resume.
    """
    try:
        fsize = os.path.getsize(file_path)
        if fsize <= 32:
            return None
        pos = 0
        with open(file_path, "rb") as tf:
            while pos + 8 <= fsize:
                tf.seek(pos)
                hdr = tf.read(8)
                if len(hdr) < 8:
                    break
                size, btype = struct.unpack_from(">I4s", hdr, 0)
                hlen = 8
                if size == 1:
                    ext = tf.read(8)
                    if len(ext) < 8:
                        break
                    size = struct.unpack_from(">Q", ext, 0)[0]
                    hlen = 16
                elif size == 0:
                    size = fsize - pos
                if size < hlen or pos + size > fsize:
                    break
                if btype == b"moov":
                    payload_size = size - hlen
                    if 0 < payload_size <= 64 * 1024 * 1024:
                        tf.seek(pos)
                        moov_box = tf.read(size)
                        return _extract_fmp4_track_timescales(moov_box)
                    return {}
                if btype in (b"moof", b"mdat"):
                    return None
                pos += size
    except OSError:
        return None
    return None


_orig_append_fragment = yt_dlp.downloader.fragment.FragmentFD._append_fragment


def _safe_append_fragment(self, ctx, frag_content):
    ctx["_viddor_max_frag_index"] = max(
        ctx.get("_viddor_max_frag_index", 0),
        ctx.get("fragment_index", 0),
    )

    if not ctx.get("_viddor_fmp4_init_checked"):
        ctx["_viddor_fmp4_init_checked"] = True
        ytdl_path = None
        if hasattr(self, "ytdl_filename") and ctx.get("filename"):
            try:
                ytdl_path = self.ytdl_filename(ctx["filename"])
            except Exception:
                ytdl_path = None
        elif isinstance(ctx.get("tmpfilename"), str) and ctx["tmpfilename"].endswith(".part"):
            ytdl_path = ctx["tmpfilename"][:-5] + ".ytdl"
        if ytdl_path and os.path.isfile(ytdl_path):
            try:
                import json as _json
                with open(ytdl_path, "r", encoding="utf-8") as yf:
                    yd = _json.load(yf)
                saved_idx = int(yd.get("downloader", {}).get("current_fragment", {}).get("index", 0) or 0)
                if saved_idx > ctx.get("_viddor_max_frag_index", 0):
                    ctx["_viddor_max_frag_index"] = saved_idx
            except Exception:
                pass
        tmp_path = ctx.get("tmpfilename")
        if tmp_path and tmp_path != "-":
            scales = _read_fmp4_init_scales_from_file(tmp_path)
            if scales is not None:
                ctx["_viddor_fmp4_orig_timescales"] = scales
                ctx["_viddor_fmp4_has_init"] = True

    if isinstance(frag_content, (bytes, bytearray)):
        clean, detected_kind, _ = _sanitize_hls_fragment(
            bytes(frag_content),
            ctx.get("_viddor_media_kind"),
        )
        if detected_kind:
            ctx["_viddor_media_kind"] = detected_kind

        if _is_fmp4_init_fragment(clean):
            if not ctx.get("_viddor_fmp4_has_init"):
                ctx["_viddor_fmp4_orig_timescales"] = _extract_fmp4_track_timescales(clean)
                ctx["_viddor_fmp4_has_init"] = True
                frag_content = clean
            else:
                new_scales = _extract_fmp4_track_timescales(clean)
                orig_scales = ctx.get("_viddor_fmp4_orig_timescales") or {}
                ctx["_viddor_fmp4_scale_ratios"] = {
                    tid: (orig_ts, new_scales[tid])
                    for tid, orig_ts in orig_scales.items()
                    if new_scales.get(tid, 0) > 0 and orig_ts > 0 and new_scales[tid] != orig_ts
                }
                ctx["fragment_index"] = max(
                    ctx.get("_viddor_max_frag_index", 0),
                    ctx.get("fragment_index", 0),
                )
                return _orig_append_fragment(self, ctx, b"")
        elif (
            ctx.get("_viddor_fmp4_scale_ratios")
            and len(clean) >= 8
            and clean[4:8] in (b"moof", b"sidx", b"styp", b"free", b"prft", b"emsg")
        ):
            frag_content = _rescale_fmp4_moof_timescale(clean, ctx["_viddor_fmp4_scale_ratios"])
        else:
            frag_content = clean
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
