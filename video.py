import io
import json
import logging
import subprocess
from pathlib import Path
from queue import Full, Queue
from tempfile import TemporaryDirectory, TemporaryFile
from threading import Event, Thread

from PIL import Image

logger = logging.getLogger(__name__)
VIDEO_FPS = 25
INPUT_OPTIONS = ["-protocol_whitelist", "file", "-format_whitelist", "mov,matroska,webm"]
VIDEO_FILTER = "scale='min(iw*sar,min(1280,720*dar))':'min(ih,min(720,1280/dar))',setsar=1"
VIDEO_TYPES = {
    "h264": ("mp4", "video/mp4"),
    "vp8": ("webm", "video/webm"),
    "vp9": ("webm", "video/webm"),
}


def decode_command(path: Path, filters: str, *options: str) -> list[str]:
    return [
        "ffmpeg", "-nostdin", "-v", "error", *INPUT_OPTIONS,
        "-threads", "2", "-i", str(path), "-map", "0:V:0", "-an",
        "-filter_threads", "1", "-vf", filters, *options, "-threads:v", "1", "pipe:1",
    ]


def prepare_video(data: bytearray, max_pixels: int) -> tuple[str, bytes]:
    with TemporaryDirectory() as directory:
        path = Path(directory) / "upload"
        path.write_bytes(data)
        probe = subprocess.run(
            ["ffprobe", "-v", "error", *INPUT_OPTIONS,
             "-select_streams", "V:0", "-show_entries",
             "format=format_name:stream=codec_name,width,height", "-of", "json", str(path)],
            capture_output=True, check=True, timeout=6,
        )
        metadata = json.loads(probe.stdout)
        streams = metadata.get("streams", [])
        if not streams:
            raise ValueError("Aucune piste vidéo")
        stream = streams[0]
        container, media_type = VIDEO_TYPES.get(stream.get("codec_name"), ("", ""))
        formats = metadata.get("format", {}).get("format_name", "").split(",")
        if container not in formats or not 0 < stream["width"] * stream["height"] <= max_pixels:
            raise ValueError("Format ou dimensions vidéo non pris en charge")
        preview = subprocess.run(
            decode_command(path, "scale=360:360:force_original_aspect_ratio=decrease",
                           "-frames:v", "1", "-f", "image2pipe", "-c:v", "png"),
            capture_output=True, check=True, timeout=6,
        ).stdout
        if not preview:
            raise ValueError("Aucune image vidéo lisible")
        thumbnail = io.BytesIO()
        with Image.open(io.BytesIO(preview)) as frame:
            frame.save(thumbnail, format="WEBP")
        return media_type, thumbnail.getvalue()


class VideoFrames:
    def __init__(self, data: bytes):
        self.frame: Image.Image | None = None
        self.failed = False
        self.frames: Queue[Image.Image | None] = Queue(maxsize=2)
        self.stopped = Event()
        self.process: subprocess.Popen | None = None
        Thread(target=self.decode, args=(data,), daemon=True).start()

    def close(self):
        self.stopped.set()
        if self.process is not None:
            self.process.kill()

    def take(self) -> Image.Image | None:
        frame = self.frames.get_nowait()
        if frame is not None:
            self.frame = frame
        return frame

    def put(self, frame: Image.Image | None):
        while not self.stopped.is_set():
            try:
                self.frames.put(frame, timeout=0.1)
                return
            except Full:
                pass

    def decode(self, data: bytes):
        try:
            with TemporaryDirectory() as directory, TemporaryFile() as errors:
                path = Path(directory) / "video"
                path.write_bytes(data)
                command = decode_command(path, f"{VIDEO_FILTER},fps={VIDEO_FPS}:round=up",
                                         "-f", "image2pipe", "-c:v", "ppm")
                with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors) as process:
                    self.process = process
                    try:
                        pipe = process.stdout
                        while not self.stopped.is_set():
                            header = pipe.readline()
                            if not header:
                                break
                            if header != b"P6\n":
                                raise ValueError("En-tête d’image FFmpeg invalide")
                            width, height = map(int, pipe.readline().split())
                            if pipe.readline() != b"255\n":
                                raise ValueError("Profondeur d’image FFmpeg invalide")
                            size = width * height * 3
                            pixels = pipe.read(size)
                            if len(pixels) != size:
                                raise ValueError("Image FFmpeg incomplète")
                            self.put(Image.frombytes("RGB", (width, height), pixels))
                        if not self.stopped.is_set() and process.wait():
                            end = errors.seek(0, 2)
                            errors.seek(max(0, end - 2048))
                            detail = errors.read().decode(errors="replace").strip()
                            raise ValueError(f"FFmpeg (code {process.returncode}) : {detail}")
                    finally:
                        if process.poll() is None:
                            process.kill()
        except (OSError, ValueError) as error:
            if not self.stopped.is_set():
                self.failed = True
                logger.warning("Échec du décodage vidéo : %s", error)
        finally:
            self.put(None)
