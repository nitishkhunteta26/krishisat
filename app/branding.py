"""Per-deployment branding.

One codebase / one Docker image serves two websites from the same OVH box:

- ``balwaan``   -> genie.balwaan.com            (Balwaan Genie, Balwaan Krishi logo,
                                                  Modish TractorAurKisan Pvt. Ltd.)
- ``krishisat`` -> krishisat.purplesweetbox.com (KrishiSat, wheat mark, Purple Sweetbox;
                                                  no Balwaan names or logo anywhere)

Each container picks its identity with the ``APP_BRAND`` env var. The default is
``balwaan`` so the original deployment keeps its look without any config change.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from html import escape

from .config import get_settings

_WHEAT_FAVICON = (
    "data:image/svg+xml,<svg xmlns=%22http://www.w3.org/2000/svg%22 "
    "viewBox=%220 0 100 100%22><text y=%22.9em%22 font-size=%2290%22>🌾</text></svg>"
)


@dataclass(frozen=True)
class Brand:
    key: str
    app_name: str          # portal heading, page title, /docs title, logs
    user_agent: str        # sent to Nominatim
    logo_html: str         # masthead mark in the web portal
    favicon: str
    pdf_site: str          # website printed in the PDF footer
    pdf_name: str          # brand name in the PDF footer
    pdf_legal: str         # company name in the PDF footer
    has_logo_image: bool   # True: Balwaan logo PNG in the PDF masthead and
                           # /brand/* served; False: text wordmark, /brand/* 404s
    # Colours (RGB). Primary = buttons, pills, headings, PDF section bars;
    # accent = header rule, spinners, report button, PDF rules + wordmark.
    # Semantic data colours (healthy/watch/poor) are NOT brand colours.
    primary: tuple[int, int, int]
    primary_dark: tuple[int, int, int]
    accent: tuple[int, int, int]
    accent_dark: tuple[int, int, int]
    accent_soft: tuple[int, int, int]
    tint: tuple[int, int, int]
    override_css: bool     # False: style.css defaults already are this palette


BRANDS: dict[str, Brand] = {
    "balwaan": Brand(
        key="balwaan",
        app_name="Balwaan Genie",
        user_agent="BalwaanGenie/1.0 crop-monitoring",
        logo_html='<img class="logo" src="/brand/logo_header.png" alt="Balwaan Krishi" />',
        favicon="/brand/logo_header.png",
        pdf_site="balwaan.com",
        pdf_name="Balwaan Krishi",
        pdf_legal="Modish TractorAurKisan Pvt. Ltd.",
        has_logo_image=True,
        # Charcoal + red from the Balwaan Krishi logo.
        primary=(0x37, 0x34, 0x35), primary_dark=(0x23, 0x21, 0x22),
        accent=(0xAF, 0x02, 0x07), accent_dark=(0x8C, 0x01, 0x05),
        accent_soft=(0xD9, 0xA6, 0xA8), tint=(0xF6, 0xF1, 0xF1),
        override_css=False,
    ),
    "krishisat": Brand(
        key="krishisat",
        app_name="KrishiSat",
        user_agent="KrishiSat/1.0 crop-monitoring",
        logo_html='<span class="logo">🌾</span>',
        favicon=_WHEAT_FAVICON,
        pdf_site="krishisat.purplesweetbox.com",
        pdf_name="KrishiSat",
        pdf_legal="Purple Sweetbox",
        has_logo_image=False,
        # Deep field green + satellite blue ("Krishi" + "Sat").
        primary=(0x1F, 0x4D, 0x2C), primary_dark=(0x14, 0x38, 0x20),
        accent=(0x1E, 0x6B, 0xB8), accent_dark=(0x17, 0x55, 0x8F),
        accent_soft=(0xA9, 0xC7, 0xE6), tint=(0xEE, 0xF4, 0xFA),
        override_css=True,
    ),
}
DEFAULT_BRAND = "balwaan"


@lru_cache
def get_brand() -> Brand:
    key = (get_settings().app_brand or DEFAULT_BRAND).strip().lower()
    if key not in BRANDS:
        raise ValueError(f"Unknown APP_BRAND {key!r}; expected one of {sorted(BRANDS)}")
    return BRANDS[key]


def render_index(template: str, brand: Brand | None = None) -> str:
    """Fill the {{...}} placeholders in static/index.html."""
    b = brand or get_brand()
    return (template
            .replace("{{APP_NAME}}", escape(b.app_name))
            .replace("{{FAVICON}}", escape(b.favicon, quote=True))
            .replace("{{LOGO_HTML}}", b.logo_html)
            .replace("{{BRAND_STYLE}}", brand_style(b)))


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#%02x%02x%02x" % rgb


def brand_style(b: Brand) -> str:
    """Inline <style> overriding style.css's brand variables ("" when the
    defaults already match, so the Balwaan page is unchanged)."""
    if not b.override_css:
        return ""
    v = {"brand": b.primary, "brand-dark": b.primary_dark, "brand-accent": b.accent,
         "brand-accent-dark": b.accent_dark, "brand-accent-soft": b.accent_soft,
         "brand-tint": b.tint}
    body = " ".join(f"--{k}: {_hex(c)};" for k, c in v.items())
    return "\n  <style>:root { " + body + " }</style>"
