import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

DEFAULT_DATA_DIR = Path(__file__).resolve().parent / "data"
DEFAULT_DURATION = 8


class ImageQueue:
    def __init__(self, data_dir: Path):
        data_dir.mkdir(parents=True, exist_ok=True)
        self.database = data_dir / "images.sqlite3"
        with closing(sqlite3.connect(self.database)) as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS images (
                    position INTEGER PRIMARY KEY,
                    id TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    original BLOB NOT NULL,
                    preview BLOB NOT NULL
                )"""
            )

    def entries(self, *, images_only: bool = False) -> list[dict[str, str]]:
        with closing(sqlite3.connect(self.database)) as connection:
            rows = connection.execute(
                """SELECT id, name, media_type FROM images
                   WHERE NOT ? OR media_type LIKE 'image/%' ORDER BY position""",
                (images_only,),
            )
            return [{"id": media_id, "name": name, "media_type": media_type}
                    for media_id, name, media_type in rows]

    def append(self, name: str, media_type: str, original: bytearray, preview: bytes) -> dict[str, str]:
        image_id = uuid4().hex
        with closing(sqlite3.connect(self.database)) as connection, connection:
            connection.execute(
                "INSERT INTO images (id, name, media_type, original, preview) VALUES (?, ?, ?, ?, ?)",
                (image_id, name, media_type, original, preview),
            )
        return {"id": image_id, "name": name}

    def delete(self, media_id: str) -> None:
        with closing(sqlite3.connect(self.database)) as connection, connection:
            connection.execute("DELETE FROM images WHERE id = ?", (media_id,))

    def get(self, image_id: str, *, preview: bool = False) -> tuple[bytes, str] | None:
        with closing(sqlite3.connect(self.database)) as connection:
            if preview:
                return connection.execute(
                    "SELECT preview, 'image/webp' FROM images WHERE id = ?", (image_id,)
                ).fetchone()
            return connection.execute(
                "SELECT original, media_type FROM images WHERE id = ?", (image_id,)
            ).fetchone()
