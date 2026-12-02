from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageChops, ImageColor, ImageEnhance, ImageOps


class IconValidationError(ValueError):
    pass


def open_icon(source: Path | bytes) -> Image.Image:
    stream = io.BytesIO(source) if isinstance(source, bytes) else source
    with Image.open(stream) as image:
        return image.convert("RGBA")


def forge_icon(
    source: Path | bytes,
    *,
    crop_square: bool = True,
    tint: str | None = None,
    tint_strength: float = 0.0,
    brightness: float = 1.0,
    frame_color: str | None = None,
    badge_color: str | None = None,
) -> bytes:
    image = open_icon(source)
    if crop_square:
        edge = min(image.size)
        left = (image.width - edge) // 2
        top = (image.height - edge) // 2
        image = image.crop((left, top, left + edge, top + edge))
    image = ImageOps.fit(image, (64, 64), method=Image.Resampling.LANCZOS)
    if tint and tint_strength > 0:
        color = Image.new("RGBA", image.size, ImageColor.getcolor(tint, "RGBA"))
        luminance = ImageOps.grayscale(image)
        color.putalpha(luminance)
        image = Image.blend(image, color, max(0.0, min(1.0, tint_strength)))
    if brightness != 1:
        image = ImageEnhance.Brightness(image).enhance(max(0.1, brightness))
    if frame_color:
        color = ImageColor.getcolor(frame_color, "RGBA")
        frame = Image.new("RGBA", image.size, (0, 0, 0, 0))
        pixels = frame.load()
        for y in range(64):
            for x in range(64):
                if min(x, y, 63 - x, 63 - y) < 2:
                    pixels[x, y] = color
        image = Image.alpha_composite(image, frame)
    if badge_color:
        badge = Image.new("RGBA", image.size, (0, 0, 0, 0))
        pixels = badge.load()
        color = ImageColor.getcolor(badge_color, "RGBA")
        for y in range(45, 62):
            for x in range(45, 62):
                if (x - 53) ** 2 + (y - 53) ** 2 <= 64:
                    pixels[x, y] = color
        image = Image.alpha_composite(image, badge)
    output = io.BytesIO()
    image.save(output, "PNG", optimize=True)
    payload = output.getvalue()
    validate_icon(payload)
    return payload


def validate_icon(payload: bytes) -> None:
    with Image.open(io.BytesIO(payload)) as image:
        if image.size != (64, 64):
            raise IconValidationError(f"Icon must be exactly 64×64, got {image.size[0]}×{image.size[1]}")
        if image.mode != "RGBA":
            raise IconValidationError(f"Icon must be RGBA, got {image.mode}")
        image.verify()


def preview_icon(payload: bytes, size: int) -> bytes:
    image = open_icon(payload)
    image = image.resize((size, size), Image.Resampling.LANCZOS)
    output = io.BytesIO()
    image.save(output, "PNG")
    return output.getvalue()
