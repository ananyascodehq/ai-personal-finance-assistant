"""Regenerate fictional receipt fixtures with Pillow's bundled font."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def _price(cents: int) -> str:
    whole, fraction = divmod(cents, 100)
    return f"{whole}.{fraction:02d}"


def render_receipt(
    merchant: str,
    date: str,
    items: tuple[tuple[str, int], ...],
    *,
    paper: int = 255,
    ink: int = 18,
) -> Image.Image:
    """Draw a receipt with prices in cents and a total computed from its items."""
    image = Image.new("L", (660, 310 + 52 * len(items)), paper)
    draw = ImageDraw.Draw(image)
    heading = ImageFont.load_default(size=42)
    body = ImageFont.load_default(size=34)
    draw.text((42, 34), merchant, font=heading, fill=ink)
    draw.text((42, 106), f"Date: {date}", font=body, fill=ink)
    draw.line((42, 166, 618, 166), fill=ink, width=2)
    y = 184
    for name, price in items:
        draw.text((42, y), name, font=body, fill=ink)
        draw.text((618, y), _price(price), font=body, fill=ink, anchor="ra")
        y += 52

    draw.line((42, y + 6, 618, y + 6), fill=ink, width=2)
    total = sum(price for _, price in items)
    draw.text((42, y + 20), "TOTAL", font=heading, fill=ink)
    draw.text((618, y + 20), _price(total), font=heading, fill=ink, anchor="ra")
    return image


def generate_receipts(output_dir: Path) -> None:
    """Write five deterministic synthetic fixtures into output_dir."""
    output_dir.mkdir(parents=True, exist_ok=True)
    render_receipt(
        "ALDER KITE MARKET", "05/12/2026",
        (("Rice", 50000), ("Vegetables", 25000), ("Milk", 20000)),
    ).save(output_dir / "grocery.png")
    render_receipt(
        "COPPER FINCH CAFE", "04/12/2026",
        (("Soup", 21000), ("Sandwich", 28550), ("Tea", 7500)),
    ).save(output_dir / "restaurant.png")
    render_receipt(
        "JUNIPER ARC FUEL", "03/12/2026",
        (("Petrol", 152575), ("Washer fluid", 9000)),
    ).save(output_dir / "fuel.jpg", quality=92)
    render_receipt(
        "PAPER LANTERN DELI", "02/12/2026",
        (("Salad", 18525), ("Lemonade", 6250)),
    ).rotate(12, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255).save(
        output_dir / "rotated.png"
    )
    render_receipt(
        "WILLOW COMET BAKERY", "01/12/2026",
        (("Bread", 12050), ("Muffin", 8500)),
        paper=184, ink=140,
    ).save(output_dir / "low_contrast.png")


if __name__ == "__main__":
    generate_receipts(Path(__file__).resolve().parent)
