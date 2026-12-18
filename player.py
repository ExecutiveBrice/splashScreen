import argparse
import io
import logging
import sqlite3
import tkinter as tk
from collections import deque
from pathlib import Path
from queue import Empty
from time import monotonic

from PIL import Image, ImageOps, ImageTk

from image_queue import DEFAULT_DATA_DIR, DEFAULT_DURATION, ImageQueue
from video import VIDEO_FPS, VideoFrames

logger = logging.getLogger(__name__)
POLL_INTERVAL_MS = 750
HIGHLIGHT_MS = 10_000
VIDEO_STALL_SECONDS = 6
DECODE_ERRORS = (OSError, ValueError, EOFError, SyntaxError, Image.DecompressionBombError)


def fit_image(source: Image.Image, width: int, height: int, *, video_frame: bool = False) -> Image.Image:
    image = source if video_frame else ImageOps.exif_transpose(source)
    if image.mode in ("1", "P"):
        image = image.convert("RGBA")
    scale = min(width / image.width, height / image.height)
    size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    if image.size == size:
        return image
    resampling = Image.Resampling.BILINEAR if video_frame else Image.Resampling.LANCZOS
    return image.resize(size, resampling)


class Player:
    def __init__(self, window: tk.Tk, queue: ImageQueue, duration: float):
        self.window = window
        self.queue = queue
        self.slide_ms = round(duration * 1000)
        self.ids = None
        self.carousel_id = None
        self.current_id = None
        self.highlights = deque()
        self.highlighting = False
        self.highlight_timer = None
        self.advance_timer = None
        self.advance_at = 0.0
        self.remaining_ms = 0
        self.source = None
        self.photo = None
        self.frame_timer = None
        self.first_frame = 0
        self.repeats = 0
        self.video = None
        self.carousel_video = None
        self.video_frame_at = 0.0
        self.video_ready_at = 0.0

        window.title("SplashScreen")
        window.configure(background="black")
        window.attributes("-fullscreen", True)
        window.bind("<Escape>", lambda _event: window.destroy())

        self.canvas = tk.Canvas(window, background="black", highlightthickness=0, cursor="none")
        self.canvas.pack(fill="both", expand=True)
        self.slide = self.canvas.create_image(0, 0)
        self.message = self.canvas.create_text(
            0, 0, fill="white", font=("TkDefaultFont", 20), text="En attente de médias…"
        )
        self.canvas.bind("<Configure>", self.resize)
        window.after_idle(self.poll_queue)

    def make_photo(self, source: Image.Image, *, video_frame: bool = False) -> ImageTk.PhotoImage:
        image = fit_image(source, self.canvas.winfo_width(), self.canvas.winfo_height(), video_frame=video_frame)
        return ImageTk.PhotoImage(image, master=self.canvas)

    def draw(self, photo: ImageTk.PhotoImage):
        self.canvas.itemconfigure(self.slide, image=photo)
        self.canvas.itemconfigure(self.message, state="hidden")
        self.photo = photo

    def resize(self, event):
        for item in (self.slide, self.message):
            self.canvas.coords(item, event.width // 2, event.height // 2)
        source = self.video.frame if self.video is not None else self.source
        if source is not None:
            try:
                self.draw(self.make_photo(source, video_frame=self.video is not None))
            except DECODE_ERRORS:
                logger.warning("Redimensionnement impossible pour le média %s.", self.current_id)

    def close_slide(self):
        if self.frame_timer is not None:
            self.window.after_cancel(self.frame_timer)
            self.frame_timer = None
        if self.source is not None:
            self.source.close()
            self.source = None
        if self.video is not None:
            if self.video is not self.carousel_video:
                self.video.close()
            self.video = None

    def open_slide(self, media_id: str) -> bool:
        record = self.queue.get(media_id)
        if record is None:
            return False

        if record[1].startswith("video/"):
            self.show_video(media_id, VideoFrames(record[0]))
            return True

        source = None
        try:
            source = Image.open(io.BytesIO(record[0]))
            first_frame = int(bool(source.info.get("default_image")))
            source.seek(first_frame)
            photo = self.make_photo(source)
        except DECODE_ERRORS:
            if source is not None:
                source.close()
            logger.warning("Image illisible dans la file (%s).", media_id)
            return False

        self.close_slide()
        self.source = source
        self.current_id = media_id
        self.first_frame = first_frame
        self.draw(photo)
        if getattr(source, "is_animated", False):
            loops = source.info.get("loop")
            # GIF counts additional repeats. PNG and WebP count total plays.
            self.repeats = None if loops == 0 else (loops or 0)
            if self.repeats and source.format != "GIF":
                self.repeats -= 1
            self.schedule_frame()
        return True

    def show_video(self, media_id: str, video: VideoFrames):
        self.close_slide()
        self.video = video
        self.current_id = media_id
        if video.frame is not None:
            self.draw(self.make_photo(video.frame, video_frame=True))
        elif self.photo is None:
            self.canvas.itemconfigure(self.message, text="Chargement de la vidéo…", state="normal")
        now = monotonic()
        self.video_frame_at = now
        self.video_ready_at = now + VIDEO_STALL_SECONDS
        self.frame_timer = self.window.after(0, self.next_video_frame)

    def next_video_frame(self):
        self.frame_timer = None
        now = monotonic()
        try:
            frame = self.video.take()
        except Empty:
            if now < self.video_ready_at:
                self.frame_timer = self.window.after(15, self.next_video_frame)
                return
            self.finish_video(failed=True)
            return

        if frame is None:
            self.finish_video(failed=self.video.failed or self.video.frame is None)
            return

        try:
            self.draw(self.make_photo(frame, video_frame=True))
        except (OSError, ValueError, tk.TclError) as error:
            logger.warning("Impossible d’afficher une image de la vidéo %s : %s", self.current_id, error)
            self.finish_video(failed=True)
            return
        self.video_ready_at = now + VIDEO_STALL_SECONDS
        self.video_frame_at = max(self.video_frame_at + 1 / VIDEO_FPS, now)
        # A chain of zero-delay timers prevents Tk from repainting the canvas when rendering is slow.
        delay = max(1, round((self.video_frame_at - monotonic()) * 1000))
        self.frame_timer = self.window.after(delay, self.next_video_frame)

    def finish_video(self, *, failed: bool):
        if failed:
            logger.warning("Lecture interrompue pour la vidéo %s.", self.current_id)
        if self.video is self.carousel_video:
            self.carousel_video = None
        self.close_slide()
        self.current_id = None
        if self.highlighting:
            self.play_highlights()
        elif failed:
            if self.photo is None:
                self.canvas.itemconfigure(self.message, text="Vidéo illisible…", state="normal")
            self.schedule_advance(POLL_INTERVAL_MS)
        else:
            self.advance()

    def schedule_frame(self):
        delay = self.source.info.get("duration", 100)
        self.frame_timer = self.window.after(max(20, round(delay)), self.next_frame)

    def next_frame(self):
        self.frame_timer = None
        source = self.source
        try:
            frame = source.tell() + 1
            if frame >= source.n_frames:
                if self.repeats == 0:
                    return
                if self.repeats is not None:
                    self.repeats -= 1
                frame = self.first_frame
            source.seek(frame)
            self.draw(self.make_photo(source))
        except DECODE_ERRORS:
            logger.warning("Animation illisible dans la file (%s).", self.current_id)
            return
        self.schedule_frame()

    def poll_queue(self):
        try:
            ids = [entry["id"] for entry in self.queue.entries()]
            if self.ids is not None:
                previous = set(self.ids)
                self.highlights.extend(image_id for image_id in ids if image_id not in previous)
            self.ids = ids
            self.remove_deleted_media()
            if not self.highlighting:
                if self.highlights:
                    self.play_highlights()
                elif self.advance_timer is None and self.video is None:
                    self.advance()
        except sqlite3.Error:
            logger.exception("Lecture de la file impossible. Nouvelle tentative en cours.")
        finally:
            self.window.after(POLL_INTERVAL_MS, self.poll_queue)

    def remove_deleted_media(self):
        if self.carousel_id is not None and self.carousel_id not in self.ids:
            if self.carousel_video is not None and self.carousel_video is not self.video:
                self.carousel_video.close()
            self.carousel_video = None
            self.carousel_id = None

        if self.current_id is None or self.current_id in self.ids:
            return
        self.close_slide()
        self.current_id = None
        self.canvas.itemconfigure(self.slide, image="")
        self.photo = None
        if self.advance_timer is not None:
            self.window.after_cancel(self.advance_timer)
            self.advance_timer = None
        if self.highlighting:
            if self.highlight_timer is not None:
                self.window.after_cancel(self.highlight_timer)
            self.play_highlights()

    def schedule_advance(self, delay: int):
        self.advance_at = monotonic() + delay / 1000
        self.advance_timer = self.window.after(delay, self.advance)

    def play_highlights(self):
        self.highlight_timer = None
        started_at = monotonic()
        try:
            while self.highlights:
                media_id = self.highlights[0]
                opened = self.open_slide(media_id)
                self.highlights.popleft()
                if opened:
                    if self.advance_timer is not None:
                        self.remaining_ms = max(0, round((self.advance_at - started_at) * 1000))
                        self.window.after_cancel(self.advance_timer)
                        self.advance_timer = None
                    self.highlighting = True
                    if self.video is None:
                        self.highlight_timer = self.window.after(HIGHLIGHT_MS, self.play_highlights)
                    return
        except sqlite3.Error:
            logger.exception("Lecture du média à mettre en avant impossible. Nouvelle tentative en cours.")

        if self.highlighting:
            self.highlighting = False
            if self.carousel_video is not None:
                self.show_video(self.carousel_id, self.carousel_video)
                return
            if self.carousel_id is not None and self.carousel_id != self.current_id:
                try:
                    self.open_slide(self.carousel_id)
                except sqlite3.Error:
                    logger.exception("Reprise de l’image interrompue impossible.")
            self.schedule_advance(self.remaining_ms if self.current_id is not None else 0)

    def advance(self):
        self.advance_timer = None
        try:
            start = self.ids.index(self.carousel_id) + 1 if self.carousel_id in self.ids else 0
            for media_id in self.ids[start:] + self.ids[:start]:
                if media_id == self.current_id or self.open_slide(media_id):
                    self.carousel_id = media_id
                    self.carousel_video = self.video
                    break
            if self.current_id is None:
                text = "En attente d’un média lisible…" if self.ids else "En attente de médias…"
                if not self.ids:
                    self.canvas.itemconfigure(self.slide, image="")
                    self.photo = None
                self.canvas.itemconfigure(self.message, text=text, state="normal")
        except sqlite3.Error:
            logger.exception("Lecture du média impossible. Nouvelle tentative en cours.")
            self.schedule_advance(POLL_INTERVAL_MS)
        else:
            if self.current_id is not None and self.video is None:
                self.schedule_advance(self.slide_ms)


def main() -> int:
    parser = argparse.ArgumentParser(description="Lecteur natif SplashScreen")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument(
        "--duration", type=float, default=DEFAULT_DURATION,
        help="secondes par image (défaut %(default)s)",
    )
    args = parser.parse_args()
    if not 0.1 <= args.duration <= 86_400:
        parser.error("--duration doit être comprise entre 0,1 et 86400 secondes")
    try:
        window = tk.Tk()
    except tk.TclError as error:
        logger.error("Impossible d’ouvrir l’écran : %s", error)
        return 125
    player = Player(window, ImageQueue(args.data_dir), args.duration)
    try:
        window.mainloop()
    finally:
        if player.carousel_video is not None and player.carousel_video is not player.video:
            player.carousel_video.close()
        if player.video is not None:
            player.video.close()
        if player.source is not None:
            player.source.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
