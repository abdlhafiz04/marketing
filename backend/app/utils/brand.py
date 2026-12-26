"""Original YH + MarketMind Brand Identity Registry.

Four distinct geometric concepts created for founders Yehya (Y) and Hamza (H).
All assets are stored under static/images/brand/ as SVG, transparent PNG, and favicon PNG.
"""

DEFAULT_LOGO = "yh_monogram"

BRAND_LOGOS = {
    "yh_monogram": {
        "id": "yh_monogram",
        "name": "Interlocking Monogram",
        "description": "Clean architectural Y+H monogram symbolizing precision and unity.",
        "palette": ["#065F46", "#34D399", "#FFFFFF"],
        "symbol_svg": "images/brand/yh_monogram_symbol.svg",
        "full_light_svg": "images/brand/yh_monogram_full_light.svg",
        "full_dark_svg": "images/brand/yh_monogram_full_dark.svg",
        "symbol_png": "images/brand/yh_monogram_symbol.png",
        "full_light_png": "images/brand/yh_monogram_full_light.png",
        "full_dark_png": "images/brand/yh_monogram_full_dark.png",
        "favicon_png": "images/brand/yh_monogram_favicon.png",
    },
    "yh_growth": {
        "id": "yh_growth",
        "name": "Growth Bars & Arrow",
        "description": "Rising analytics bars integrated with Y+H and an upward growth arrow.",
        "palette": ["#0F172A", "#10B981", "#34D399"],
        "symbol_svg": "images/brand/yh_growth_symbol.svg",
        "full_light_svg": "images/brand/yh_growth_full_light.svg",
        "full_dark_svg": "images/brand/yh_growth_full_dark.svg",
        "symbol_png": "images/brand/yh_growth_symbol.png",
        "full_light_png": "images/brand/yh_growth_full_light.png",
        "full_dark_png": "images/brand/yh_growth_full_dark.png",
        "favicon_png": "images/brand/yh_growth_favicon.png",
    },
    "yh_neural": {
        "id": "yh_neural",
        "name": "AI Node Network",
        "description": "Connected data nodes forming an intelligent YH analytics emblem.",
        "palette": ["#065F46", "#10B981", "#FFFFFF"],
        "symbol_svg": "images/brand/yh_neural_symbol.svg",
        "full_light_svg": "images/brand/yh_neural_full_light.svg",
        "full_dark_svg": "images/brand/yh_neural_full_dark.svg",
        "symbol_png": "images/brand/yh_neural_symbol.png",
        "full_light_png": "images/brand/yh_neural_full_light.png",
        "full_dark_png": "images/brand/yh_neural_full_dark.png",
        "favicon_png": "images/brand/yh_neural_favicon.png",
    },
    "yh_shield": {
        "id": "yh_shield",
        "name": "Hexagonal Data Shield",
        "description": "Precision hexagon emblem pairing YH with a live trend pulse.",
        "palette": ["#0F172A", "#10B981", "#34D399"],
        "symbol_svg": "images/brand/yh_shield_symbol.svg",
        "full_light_svg": "images/brand/yh_shield_full_light.svg",
        "full_dark_svg": "images/brand/yh_shield_full_dark.svg",
        "symbol_png": "images/brand/yh_shield_symbol.png",
        "full_light_png": "images/brand/yh_shield_full_light.png",
        "full_dark_png": "images/brand/yh_shield_full_dark.png",
        "favicon_png": "images/brand/yh_shield_favicon.png",
    },
}


def get_logo(logo_id: str | None) -> dict:
    """Return the requested brand logo config, falling back safely to DEFAULT_LOGO."""
    if logo_id and logo_id in BRAND_LOGOS:
        return BRAND_LOGOS[logo_id]
    return BRAND_LOGOS[DEFAULT_LOGO]
