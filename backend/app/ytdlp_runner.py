"""
Viddor yt-dlp execution runner.
Patches CDN image extensions (e.g. MSN .img thumbnails) and handles empty TTML subtitles before invoking yt-dlp CLI.
"""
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

import yt_dlp

if __name__ == "__main__":
    sys.exit(yt_dlp.main())
