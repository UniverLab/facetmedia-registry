"""Title block, north arrow, and calibrated scale-bar overlays for ``cad.sheets``."""

from __future__ import annotations

from typing import Any

MARGIN_MM = 10.0
TITLE_STRIP_MM = 20.0
SCALE_BAR_MIN_MM = 25.0
SCALE_BAR_MAX_MM = 60.0
M_TO_MM = 1000.0
FONT_NAME = "DejaVu Sans"
SCALE_TOL = 1e-9


def _format_metres(value: float) -> str:
    """Format a ground distance in metres without trailing decimals."""
    if abs(value - round(value)) < SCALE_TOL:
        return str(int(round(value)))
    return f"{value:.4f}".rstrip("0").rstrip(".")


def scale_bar_length_m(scale: int) -> float:
    """Return the largest ``1/2/5 * 10^k`` m ground length fitting 25..60 mm at ``1:scale``."""
    candidates = [mantissa * (10.0**exp) for exp in range(-4, 7) for mantissa in (1, 2, 5)]
    fitting = [
        length
        for length in candidates
        if SCALE_BAR_MIN_MM - SCALE_TOL <= length * M_TO_MM / scale <= SCALE_BAR_MAX_MM + SCALE_TOL
    ]
    if fitting:
        return max(fitting)
    below = [
        length for length in candidates if length * M_TO_MM / scale <= SCALE_BAR_MAX_MM + SCALE_TOL
    ]
    return max(below) if below else candidates[0]


def draw_title_block(fig: Any, patches_mod: Any, spec: Any, project: str) -> Any:
    """Draw the sheet border and bottom 20 mm title block; return the overlay axes."""
    total_h_mm = spec.paper_h_mm - 2.0 * MARGIN_MM
    ax = fig.add_axes(
        [
            MARGIN_MM / spec.paper_w_mm,
            MARGIN_MM / spec.paper_h_mm,
            spec.printable_w_mm / spec.paper_w_mm,
            total_h_mm / spec.paper_h_mm,
        ],
        zorder=10,
    )
    ax.set_xlim(0.0, spec.printable_w_mm)
    ax.set_ylim(0.0, total_h_mm)
    ax.set_axis_off()
    ax.patch.set_alpha(0.0)
    w = spec.printable_w_mm
    strip = patches_mod.Rectangle(
        (0.0, 0.0), w, TITLE_STRIP_MM, facecolor="white", edgecolor="#222222", linewidth=0.8
    )
    outer = patches_mod.Rectangle(
        (0.0, 0.0), w, total_h_mm, facecolor="none", edgecolor="#222222", linewidth=0.8
    )
    ax.add_patch(strip)
    ax.add_patch(outer)
    ax.text(4.0, 14.0, project, fontsize=8.5, color="#555555", fontfamily=FONT_NAME, va="center")
    ax.text(
        4.0,
        6.5,
        spec.title,
        fontsize=11.0,
        fontweight="bold",
        color="#111111",
        fontfamily=FONT_NAME,
        va="center",
    )
    if spec.code:
        x_code = w * 0.62
        x_scale = w * 0.80
        ax.plot([x_code, x_code], [0.0, TITLE_STRIP_MM], color="#222222", linewidth=0.6)
        ax.text(
            (x_code + x_scale) / 2.0,
            10.0,
            spec.code,
            fontsize=10.5,
            fontweight="bold",
            color="#111111",
            fontfamily=FONT_NAME,
            ha="center",
            va="center",
        )
    else:
        x_scale = w * 0.78
    ax.plot([x_scale, x_scale], [0.0, TITLE_STRIP_MM], color="#222222", linewidth=0.6)
    ax.text(
        x_scale + 4.0,
        15.5,
        spec.paper,
        fontsize=8.5,
        color="#555555",
        fontfamily=FONT_NAME,
        va="center",
    )
    ax.text(
        w - 4.0,
        15.5,
        f"{spec.index}/{spec.total_sheets}",
        fontsize=8.5,
        color="#555555",
        fontfamily=FONT_NAME,
        ha="right",
        va="center",
    )
    ax.text(
        x_scale + 4.0,
        9.8,
        f"1:{spec.used_scale}",
        fontsize=10.5,
        fontweight="bold",
        color="#111111",
        fontfamily=FONT_NAME,
        va="center",
    )
    if spec.date:
        ax.text(
            x_scale + 4.0,
            4.2,
            spec.date,
            fontsize=8.5,
            color="#555555",
            fontfamily=FONT_NAME,
            va="center",
        )
    return ax


def draw_north_arrow(ax: Any, patches_mod: Any, spec: Any) -> None:
    """Draw a monochrome north arrow and 'N' label in the upper-right sheet corner."""
    total_h_mm = spec.paper_h_mm - 2.0 * MARGIN_MM
    cx = spec.printable_w_mm - 12.0
    cy = total_h_mm - 13.5
    radius = 5.5
    ring = patches_mod.Circle(
        (cx, cy),
        radius=radius,
        facecolor="white",
        edgecolor="#111111",
        linewidth=0.9,
        zorder=11,
    )
    arrow = patches_mod.Polygon(
        [(cx, cy + 4.2), (cx + 2.5, cy - 3.2), (cx, cy - 1.6), (cx - 2.5, cy - 3.2)],
        closed=True,
        facecolor="#111111",
        edgecolor="#111111",
        linewidth=0.6,
        zorder=12,
    )
    ax.add_patch(ring)
    ax.add_patch(arrow)
    ax.text(
        cx,
        cy + radius + 2.0,
        "N",
        fontsize=9.0,
        fontweight="bold",
        color="#111111",
        fontfamily=FONT_NAME,
        ha="center",
        va="center",
        zorder=12,
    )


def draw_scale_bar(ax: Any, patches_mod: Any, spec: Any) -> None:
    """Draw a calibrated 2-segment monochrome scale bar in the lower-left drawing area."""
    total_m = scale_bar_length_m(spec.used_scale)
    bar_mm = total_m * M_TO_MM / spec.used_scale
    half_mm = bar_mm / 2.0
    x0 = 6.0
    y0 = TITLE_STRIP_MM + 6.0
    bar_h = 2.4
    left = patches_mod.Rectangle(
        (x0, y0), half_mm, bar_h, facecolor="#111111", edgecolor="#111111", linewidth=0.7, zorder=11
    )
    right = patches_mod.Rectangle(
        (x0 + half_mm, y0),
        half_mm,
        bar_h,
        facecolor="white",
        edgecolor="#111111",
        linewidth=0.7,
        zorder=11,
    )
    ax.add_patch(left)
    ax.add_patch(right)
    y_label = y0 + bar_h + 1.4
    for x_pos, label in (
        (x0, "0"),
        (x0 + half_mm, _format_metres(total_m / 2.0)),
        (x0 + bar_mm, f"{_format_metres(total_m)} m"),
    ):
        ax.text(
            x_pos,
            y_label,
            label,
            fontsize=8.0,
            color="#111111",
            fontfamily=FONT_NAME,
            ha="center",
            va="bottom",
            zorder=12,
        )
