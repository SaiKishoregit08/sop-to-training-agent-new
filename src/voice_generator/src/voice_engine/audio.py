"""Audio encoding (WAV/MP3), silence padding, checksums, and timing calculations."""

from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
import tempfile
import wave


def encode_wav_bytes(pcm_int16: bytes, sample_rate_hz: int) -> bytes:
    """Wrap 16-bit mono PCM frames into a RIFF/WAVE container."""
    buffer = BytesIO()
    with wave.open(buffer, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate_hz)
        wf.writeframes(pcm_int16)
    return buffer.getvalue()


def sha256_bytes(data: bytes) -> str:
    """Return hex SHA-256 digest for audio artifact auditability."""
    return sha256(data).hexdigest()


def silence_pcm(duration_ms: int, sample_rate_hz: int) -> bytes:
    """Generate exact 16-bit mono silence PCM frames for inter-segment spacing."""
    if duration_ms <= 0:
        return b""
    frame_count = round(duration_ms * sample_rate_hz / 1000)
    return b"\x00\x00" * frame_count


def pcm_duration_ms(pcm_int16: bytes, sample_rate_hz: int) -> int:
    """Compute exact duration in milliseconds for 16-bit mono PCM bytes."""
    frames = len(pcm_int16) // 2
    return round(frames * 1000 / sample_rate_hz) if frames > 0 else 0


def ffmpeg_available() -> bool:
    """Return True when an ffmpeg executable is available on PATH."""
    return shutil.which("ffmpeg") is not None


def encode_mp3_bytes(wav_bytes: bytes) -> bytes | None:
    """Convert WAV bytes to MP3 via local ffmpeg, or return None if unavailable."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return None
    with tempfile.TemporaryDirectory(prefix="sop_mp3_") as tmp_dir:
        tmp = Path(tmp_dir)
        in_wav = tmp / "input.wav"
        out_mp3 = tmp / "output.mp3"
        in_wav.write_bytes(wav_bytes)
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(in_wav),
                "-codec:a",
                "libmp3lame",
                "-qscale:a",
                "4",
                str(out_mp3),
            ],
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0 or not out_mp3.is_file():
            return None
        return out_mp3.read_bytes()
