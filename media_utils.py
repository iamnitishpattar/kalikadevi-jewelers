"""Image validation, EXIF stripping, and safe WebP re-encoding using Pillow."""

import io
from PIL import Image, ImageOps, UnidentifiedImageError

ALLOWED_INPUT_FORMATS = {"JPEG", "PNG", "WEBP"}
MAX_UPLOAD_BYTES = 3 * 1024 * 1024  # 3 MB raw upload cap


def sanitize_and_reencode_image(
    raw_bytes: bytes,
    *,
    max_dim: int = 1400,
    max_bytes: int = MAX_UPLOAD_BYTES,
) -> tuple[bytes, str, int, int]:
    """
    Validate true image header via Pillow (blocks SVG/HTML/scripts), transpose orientation,
    downscale to <= max_dim, strip all EXIF/metadata, and return clean WebP bytes + dimensions.
    """
    if not raw_bytes or len(raw_bytes) > max_bytes:
        raise ValueError("Image must be between 1 byte and 3 MB.")

    head = raw_bytes[:512].lstrip().lower()
    if head.startswith(b"<svg") or head.startswith(b"<?xml") or b"<script" in head:
        raise ValueError("SVG and HTML files are not permitted.")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as probe:
            fmt = (probe.format or "").upper()
            if fmt not in ALLOWED_INPUT_FORMATS:
                raise ValueError("Only JPEG, PNG, and WebP photos are supported.")
            probe.verify()

        with Image.open(io.BytesIO(raw_bytes)) as img:
            clean = ImageOps.exif_transpose(img)
            if clean.mode not in ("RGB", "RGBA"):
                clean = clean.convert("RGBA" if "A" in clean.getbands() else "RGB")
            clean.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            width, height = clean.size

            # Reconstruct image pixels cleanly to strip all EXIF/IPTC/GPS metadata
            rebuilt = Image.frombytes(clean.mode, clean.size, clean.tobytes())

            out = io.BytesIO()
            rebuilt.save(out, format="WEBP", quality=82, method=4)
            return out.getvalue(), "image/webp", width, height
    except ValueError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise ValueError("Invalid or corrupted image file.") from exc
