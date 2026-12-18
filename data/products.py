from pathlib import Path

from flask import current_app, g


CATEGORIES = {"jewelry": "Jewellery", "watches": "Watches"}
BESPOKE_DESIGNS = {
    "meridian-watch": "Meridian watch",
    "contour-ring": "Contour ring",
    "fold-cuff": "Fold cuff",
    "ivory-step-watch": "Ivory Step watch",
}
AVAILABLE_PRODUCTS = "SELECT * FROM products WHERE visible = 1 AND stock > 0"
PHOTO_EXTENSIONS = {".avif", ".gif", ".jpeg", ".jpg", ".png", ".webp"}


def product_photos():
    if "product_photos" not in g:
        folder = (Path(current_app.static_folder) / "img").resolve()
        g.product_photos = sorted(
            photo.name for photo in folder.iterdir()
            if photo.suffix.lower() in PHOTO_EXTENSIONS and not photo.is_symlink() and photo.is_file()
        ) if folder.is_dir() else []
    return g.product_photos
