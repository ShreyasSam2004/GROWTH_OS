"""Running the bundled ffmpeg: fixed arguments, no shell, no console input, and a time limit."""
import logging
import re
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from growthos.core.errors import DomainError

log = logging.getLogger(__name__)

# What Facebook and Instagram ask for: H.264, 30 frames a second, closed groups of pictures and stereo AAC sound.
FPS = 30
H264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-profile:v", "high", "-r", str(FPS), "-g", str(FPS * 2), "-keyint_min", str(FPS * 2), "-sc_threshold", "0", "-flags", "+cgop", "-threads", "2"]
AAC = ["-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart"]
SILENCE = ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]


@lru_cache
def _exe() -> str:
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def run(args: list[str], timeout: int = 150) -> None:
    cmd = [_exe(), "-hide_banner", "-loglevel", "error", "-y", *args]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)  # noqa: S603  (our own program and arguments, no shell)
    except (subprocess.SubprocessError, OSError) as e:
        log.error("ffmpeg failed: %s", (getattr(e, "stderr", None) or b"")[-600:].decode(errors="replace") or type(e).__name__)
        raise DomainError("The video could not be made. Try again, or use a picture instead.") from e


@dataclass(frozen=True)
class Probe:
    seconds: float
    video: bool
    sound: bool


def probe(path: Path) -> Probe:
    """What a file really contains, whatever its name says."""
    try:
        done = subprocess.run([_exe(), "-hide_banner", "-i", str(path)], capture_output=True, timeout=30, stdin=subprocess.DEVNULL)  # noqa: S603
    except (subprocess.SubprocessError, OSError) as e:
        raise DomainError("The video could not be read") from e
    text = done.stderr.decode(errors="replace")
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", text)
    return Probe(int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0, "Video:" in text, "Audio:" in text)
