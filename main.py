import argparse
import io
import re
import subprocess
from pathlib import Path
from typing import Annotated

import uvicorn
from fastapi import FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool

from image_queue import DEFAULT_DATA_DIR, DEFAULT_DURATION, ImageQueue
from video import prepare_video

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_VIDEO_BYTES = 50_000_000
MAX_PIXELS = 32_000_000
FORMATS = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
    "GIF": "image/gif",
}


def prepare_image(data: bytearray) -> tuple[str, bytes]:
    try:
        with Image.open(io.BytesIO(data), formats=list(FORMATS)) as image:
            if image.width * image.height > MAX_PIXELS:
                raise HTTPException(422, "L’image dépasse 32 mégapixels.")
            image.thumbnail((360, 360))
            preview = io.BytesIO()
            ImageOps.exif_transpose(image).convert("RGBA").save(preview, format="WEBP")
            return FORMATS[image.format], preview.getvalue()
    except Image.DecompressionBombError as error:
        raise HTTPException(422, "L’image dépasse 32 mégapixels.") from error
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as error:
        raise HTTPException(415, "Choisissez une image JPEG, PNG, WebP ou GIF lisible.") from error


async def read_upload(request: Request, limit: int, error: str) -> bytearray:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            raise HTTPException(413, error)
        data.extend(chunk)
    return data


def video_response(request: Request, data: bytes, media_type: str, headers: dict[str, str]) -> Response:
    size = len(data)
    headers["Accept-Ranges"] = "bytes"
    range_header = request.headers.get("range", "")
    match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", range_header)
    if request.method == "GET" and match and any(match.groups()) and "if-range" not in request.headers:
        first, last = match.groups()
        start = int(first) if first else max(size - int(last), 0)
        end = min(int(last), size - 1) if first and last else size - 1
        if start > end:
            headers["Content-Range"] = f"bytes */{size}"
            return Response(status_code=416, headers=headers)
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        return Response(data[start:end + 1], status_code=206, media_type=media_type, headers=headers)
    headers["Content-Length"] = str(size)
    return Response(data if request.method == "GET" else b"", media_type=media_type, headers=headers)


def create_app(data_dir: Path, duration: float) -> FastAPI:
    queue = ImageQueue(data_dir)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")

    @app.get("/")
    def admin():
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/player")
    def player():
        return FileResponse(WEB / "player.html", headers={"Cache-Control": "no-cache"})

    @app.get("/api/images")
    def list_images(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return {
            "images": [{"id": item["id"], "name": item["name"]}
                       for item in queue.entries(images_only=True)],
            "duration": duration,
        }

    @app.get("/api/media")
    def list_media(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return {"media": queue.entries(), "duration": duration}

    @app.delete("/api/media/{media_id}", status_code=204)
    def delete_media(
        media_id: str,
        delete: Annotated[str | None, Header(alias="X-SplashScreen-Delete")] = None,
    ):
        if delete != "1":
            raise HTTPException(403, "Utilisez l’interface de gestion pour supprimer des médias.")
        queue.delete(media_id)
        return Response(status_code=204)

    def save_image(name: str, data: bytearray) -> dict[str, str]:
        media_type, preview = prepare_image(data)
        return queue.append(name, media_type, data, preview)

    @app.post("/api/images", status_code=201)
    async def upload_image(
        request: Request,
        name: Annotated[str, Query(min_length=1, max_length=255)],
        upload: Annotated[str | None, Header(alias="X-SplashScreen-Upload")] = None,
    ):
        if upload != "1":
            raise HTTPException(403, "Utilisez l’interface de gestion pour ajouter des images.")

        data = await read_upload(request, MAX_IMAGE_BYTES, "L’image dépasse 20 Mio.")
        return await run_in_threadpool(save_image, name, data)

    def save_video(name: str, data: bytearray) -> dict[str, str]:
        try:
            media_type, preview = prepare_video(data, MAX_PIXELS)
        except FileNotFoundError as error:
            raise HTTPException(503, "Installez FFmpeg sur le serveur pour ajouter des vidéos.") from error
        except (subprocess.SubprocessError, KeyError, ValueError) as error:
            raise HTTPException(415, "Choisissez une vidéo MP4 (H.264) ou WebM (VP8 ou VP9) lisible.") from error
        return queue.append(name, media_type, data, preview)

    @app.post("/api/videos", status_code=201)
    async def upload_video(
        request: Request,
        name: Annotated[str, Query(min_length=1, max_length=255)],
        upload: Annotated[str | None, Header(alias="X-SplashScreen-Upload")] = None,
    ):
        if upload != "1":
            raise HTTPException(403, "Utilisez l’interface de gestion pour ajouter des vidéos.")

        data = await read_upload(request, MAX_VIDEO_BYTES, "La vidéo dépasse 50 Mo.")
        return await run_in_threadpool(save_video, name, data)

    @app.api_route("/media/{media_id}", methods=["GET", "HEAD"])
    def media(request: Request, media_id: str, preview: bool = False):
        row = queue.get(media_id, preview=preview)
        if row is None:
            raise HTTPException(404, "Média introuvable.")
        data, media_type = row
        headers = {
            "Cache-Control": "public, max-age=604800, immutable",
            "X-Content-Type-Options": "nosniff",
        }
        if media_type.startswith("video/"):
            return video_response(request, data, media_type, headers)
        headers["Content-Length"] = str(len(data))
        return Response(data if request.method == "GET" else b"", media_type=media_type, headers=headers)

    return app


def main():
    parser = argparse.ArgumentParser(description="Diaporama et interface de gestion SplashScreen")
    parser.add_argument("--host", default="0.0.0.0", help="adresse d’écoute (défaut 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8000, help="port HTTP (défaut 8000)")
    parser.add_argument(
        "--duration", type=float, default=DEFAULT_DURATION,
        help="secondes par image (défaut %(default)s)",
    )
    parser.add_argument(
        "--data-dir", type=Path, default=DEFAULT_DATA_DIR,
        help="répertoire de stockage des médias et de la file",
    )
    args = parser.parse_args()
    if not 0.1 <= args.duration <= 86_400:
        parser.error("--duration doit être comprise entre 0,1 et 86400 secondes")
    if not 1 <= args.port <= 65535:
        parser.error("--port doit être compris entre 1 et 65535")
    uvicorn.run(create_app(args.data_dir, args.duration), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
