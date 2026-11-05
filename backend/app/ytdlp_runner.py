"""
Viddor yt-dlp execution runner.
Patches CDN image extensions (.img thumbnails), handles empty TTML subtitles,
and prevents GEM raster decoding errors before invoking yt-dlp CLI.
"""
import os
import sys
import yt_dlp.utils._utils
import yt_dlp.postprocessor.ffmpeg

# 1. Register CDN thumbnail extensions (.img) to prevent _UnsafeExtensionError on MSN/Akamai
yt_dlp.utils._utils._UnsafeExtensionError.ALLOWED_EXTENSIONS = (
    yt_dlp.utils._utils._UnsafeExtensionError.ALLOWED_EXTENSIONS | {'img'}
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

# 3. Patch FFmpegThumbnailsConvertorPP & FFmpegEmbedThumbnailPP to prevent ffmpeg from misinterpreting JPEG .img files as Atari GEM images
def _fix_img_thumbnails(info):
    thumbnails = info.get('thumbnails') or []
    for t in thumbnails:
        filepath = t.get('filepath')
        if filepath and os.path.exists(filepath):
            stem, ext = os.path.splitext(filepath)
            if ext.lower() == '.img':
                try:
                    with open(filepath, 'rb') as f:
                        hdr = f.read(32)
                    real_ext = None
                    if hdr.startswith(b'\xff\xd8\xff'):
                        real_ext = '.jpg'
                    elif hdr.startswith(b'\x89PNG'):
                        real_ext = '.png'
                    elif hdr.startswith(b'RIFF') and b'WEBP' in hdr:
                        real_ext = '.webp'
                    
                    if real_ext:
                        new_path = stem + real_ext
                        os.replace(filepath, new_path)
                        t['filepath'] = new_path
                        if '__files_to_move' in info and filepath in info['__files_to_move']:
                            info['__files_to_move'][new_path] = info['__files_to_move'].pop(filepath)
                except Exception:
                    pass

_orig_convert_run = yt_dlp.postprocessor.ffmpeg.FFmpegThumbnailsConvertorPP.run

def _safe_convert_run(self, info):
    _fix_img_thumbnails(info)
    return _orig_convert_run(self, info)

yt_dlp.postprocessor.ffmpeg.FFmpegThumbnailsConvertorPP.run = _safe_convert_run

if hasattr(yt_dlp.postprocessor.ffmpeg, 'FFmpegEmbedThumbnailPP'):
    _orig_embed_run = yt_dlp.postprocessor.ffmpeg.FFmpegEmbedThumbnailPP.run
    def _safe_embed_run(self, info):
        _fix_img_thumbnails(info)
        return _orig_embed_run(self, info)
    yt_dlp.postprocessor.ffmpeg.FFmpegEmbedThumbnailPP.run = _safe_embed_run

import yt_dlp

if __name__ == "__main__":
    sys.exit(yt_dlp.main())
