"""Saving and deleting portfolio photos."""
import os
import uuid

from flask import current_app

ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}


def _looks_like_image(data):
    """Check the first bytes of the file, not just its name."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def save_photo(file_storage):
    """Save one uploaded photo.

    Returns (filename, None) on success or (None, error message).
    """
    original = file_storage.filename or ""
    extension = original.rsplit(".", 1)[-1].lower() if "." in original else ""
    if extension not in ALLOWED_EXTENSIONS:
        return None, f"'{original}' is not a JPG, PNG or WEBP image."

    limit = current_app.config["MAX_PHOTO_BYTES"]
    data = file_storage.read(limit + 1)
    if len(data) > limit:
        return None, f"'{original}' is larger than {limit // (1024 * 1024)} MB."

    kind = _looks_like_image(data)
    if kind is None:
        return None, f"'{original}' is not a valid image file."

    # Our own random name: never trust the uploaded file name.
    filename = f"{uuid.uuid4().hex}.{kind}"
    path = os.path.join(current_app.config["UPLOAD_FOLDER"], filename)
    with open(path, "wb") as handle:
        handle.write(data)
    return filename, None


def delete_photo_file(filename):
    path = os.path.join(current_app.config["UPLOAD_FOLDER"], os.path.basename(filename))
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
