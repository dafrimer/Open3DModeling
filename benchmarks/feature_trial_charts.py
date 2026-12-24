"""Render T3 frozen-draft repair comparisons from a trial summary JSON file."""

import argparse
import json
import math
import re
from pathlib import Path
from statistics import fmean
from xml.sax.saxutils import escape

_MARGIN = 28
_PANEL_WIDTH = 452
_PANEL_GAP = 24
_PLOT_TOP = 180
_ROW_HEIGHT = 66
_BAR_Y = (14, 33, 52)
_COLORS = ("#215f9b", "#00755f", "#78428b")
_INVALID_XML = re.compile(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")

_STYLE = """
    text { font: 14px system-ui, sans-serif; }
    .title { font-size: 26px; font-weight: 700; }
    .subtitle, .note { fill: #46576b; }
    .heading, .case { font-weight: 650; }
    .tick-label, .note { font-size: 12px; }
    .value { font-size: 13px; font-weight: 650; font-variant-numeric: tabular-nums; }
    .grid { stroke: #d9e2eb; }
    .zero { stroke: #708398; stroke-width: 1.25; }
"""


def _xml_text(value):
    return escape(_INVALID_XML.sub("\ufffd", value))


class _Svg:
    def __init__(self, width, height, title):
        self.parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" fill="#15263a" role="img">',
            f'<title>{_xml_text(title)}</title>',
            f'<style>{_STYLE}</style>',
        ]
        self.rect(0, 0, width, height, "#ffffff")

    def text(self, x, y, label, css="", anchor="start", color=None):
        fill = f' fill="{color}"' if color else ""
        self.parts.append(
            f'<text x="{x:g}" y="{y:g}" class="{css}" text-anchor="{anchor}"{fill}>'
            f'{_xml_text(label)}</text>'
        )

    def rect(self, x, y, width, height, color):
        self.parts.append(
            f'<rect x="{x:g}" y="{y:g}" width="{width:g}" height="{height:g}" fill="{color}"/>'
        )

    def line(self, x1, y1, x2, y2, css="grid"):
        self.parts.append(f'<line x1="{x1:g}" y1="{y1:g}" x2="{x2:g}" y2="{y2:g}" class="{css}"/>')

    def dot(self, x, y, color):
        self.parts.append(f'<circle cx="{x:g}" cy="{y:g}" r="3" fill="{color}"/>')

    def render(self):
        return "\n".join([*self.parts, "</svg>", ""])


def _case_end(cases):
    longest = max((len(case["case"]) for case in cases), default=0)
    return _MARGIN + max(138, 20 + 10 * longest)


def _frame(cases, chart_x, title, subtitle, series, notes, *, mean=False):
    width = chart_x + 2 * _PANEL_WIDTH + _PANEL_GAP + _MARGIN
    rows = max(len(cases) + mean, 1)
    bottom = _PLOT_TOP + rows * _ROW_HEIGHT
    svg = _Svg(width, bottom + 24 + 22 * len(notes), title)
    svg.text(_MARGIN, 41, title, "title")
    svg.text(_MARGIN, 68, subtitle, "subtitle")
    for index, (label, color) in enumerate(zip(series, _COLORS)):
        x = _MARGIN + 242 * index
        svg.rect(x, 90, 12, 10, color)
        svg.text(x + 19, 100, label)
    svg.text(_MARGIN, 168, "Case", "heading")
    if mean:
        svg.rect(_MARGIN, bottom - _ROW_HEIGHT, width - 2 * _MARGIN, _ROW_HEIGHT, "#edf4fb")
    for index in range(rows + 1):
        y = _PLOT_TOP + index * _ROW_HEIGHT
        svg.line(_MARGIN, y, width - _MARGIN, y)
    for index, case in enumerate(cases):
        svg.text(_MARGIN, _PLOT_TOP + index * _ROW_HEIGHT + 38, case["case"], "case")
    if mean:
        unit = "case" if len(cases) == 1 else "cases"
        svg.text(_MARGIN, bottom - _ROW_HEIGHT + 38, f"Mean ({len(cases)} {unit})", "case")
    if not cases:
        svg.text(_MARGIN, _PLOT_TOP + 38, "No cases")
    for index, note in enumerate(notes):
        svg.text(_MARGIN, bottom + 26 + 22 * index, note, "note")
    return svg, bottom


def _ticks(maximum, *, signed=False):
    intervals = 2 if signed else 4
    target = (maximum or 1) / intervals
    unit = 10 ** math.floor(math.log10(target))
    step = next(factor * unit for factor in (1, 2, 2.5, 5, 10) if factor >= target / unit)
    first = -intervals if signed else 0
    return [i * step for i in range(first, intervals + 1)]


def _bar_panel(svg, x, bottom, title, rows, ticks, *, signed=False):
    left = x + 8
    right = x + _PANEL_WIDTH - 82
    value_x = x + _PANEL_WIDTH - 4
    domain_min, domain_max = ticks[0], ticks[-1]

    def position(value):
        return left + (right - left) * ((value - domain_min) / (domain_max - domain_min))

    svg.text(x, 132, title, "heading")
    for tick in ticks:
        tick_x = position(tick)
        label = f"{tick:+g}" if signed and tick else f"{tick:g}"
        svg.text(tick_x, 168, label, "tick-label", "middle")
        svg.line(tick_x, _PLOT_TOP, tick_x, bottom, "grid" if tick else "zero")
    zero = position(0)
    for index, row in enumerate(rows):
        top = _PLOT_TOP + index * _ROW_HEIGHT
        for offset, (value, imputed), color in zip(_BAR_Y, row, _COLORS):
            y = top + offset
            if value is None:
                label = "Unknown"
            else:
                if value == 0:
                    svg.dot(zero, y, color)
                else:
                    # Keep nonzero values visible when the scaled bar is subpixel.
                    width = max(1, abs(position(value) - zero))
                    svg.rect(zero - width if value < 0 else zero, y - 5, width, 10, color)
                label = f"{value:+.2f}" if signed else f"{value:.4g}"
                if imputed:
                    label += "†"
            svg.text(value_x, y + 4, label, "value", "end", color)


def _difference(after, before):
    return ((after or 0) - (before or 0)) * 100, after is None or before is None


def _gain_rows(cases, key):
    rows = []
    for case in cases:
        draft, plain, feature = (case[arm][key] for arm in ("baseline", "plain", "feature"))
        rows.append((_difference(plain, draft), _difference(feature, draft), _difference(feature, plain)))
    if rows:
        rows.append(tuple((fmean(value for value, _ in series), any(imputed for _, imputed in series))
                          for series in zip(*rows)))
    return rows


def _gain_chart(cases, *, evidence_pairs=None):
    case_end = _case_end(cases)
    chart_x = case_end + 174
    subtitle = "Changes in percentage points from the frozen draft, and feature repair vs. plain repair within each case."
    if evidence_pairs is not None:
        attempted = sum(case["baseline"]["valid_step"] for case in cases)
        subtitle = (f"Evidence in {evidence_pairs}/{attempted} attempted repair pairs. All other attempted pairs used identical inputs.")
    svg, bottom = _frame(
        cases, chart_x, "T3 repair gains by case", subtitle,
        ("Plain repair − draft", "Feature repair − draft", "Feature repair − plain repair"),
        ("† At least one metric was missing and counted as zero end-to-end utility, not as a measured zero.",
         "Means weight each case equally. “No” means no valid STEP export (missing or invalid)."),
        mean=bool(cases),
    )
    svg.text(case_end + 76, 132, "Valid STEP export", "heading", "middle")
    for offset, label, arm in ((23, "Draft", "baseline"), (76, "Plain", "plain"), (129, "Feature", "feature")):
        x = case_end + offset
        svg.text(x, 168, label, "tick-label", "middle")
        valid_count = 0
        for index, case in enumerate(cases):
            valid = case[arm]["valid_step"]
            valid_count += valid
            svg.text(x, _PLOT_TOP + index * _ROW_HEIGHT + 38, "Yes" if valid else "No",
                     "value", "middle", "#00755f" if valid else "#a5322e")
        if cases:
            svg.text(x, bottom - _ROW_HEIGHT + 38, f"{valid_count}/{len(cases)}", "value", "middle")
    panels = [("Official score change (pp)", _gain_rows(cases, "score")),
              ("Corrected overlap change (pp)", _gain_rows(cases, "corrected_overlap"))]
    maximum = max((abs(value) for _, rows in panels for row in rows for value, _ in row), default=0)
    ticks = _ticks(max(1, maximum), signed=True)
    for index, (title, rows) in enumerate(panels):
        _bar_panel(svg, chart_x + index * (_PANEL_WIDTH + _PANEL_GAP), bottom, title, rows, ticks, signed=True)
    return svg.render()


def _usage_chart(cases, *, shared_probe=False):
    chart_x = _case_end(cases) + 12
    query = "Shared hypothesis" if shared_probe else "Feature selection"
    accounting = ("Add the shared hypothesis to either workflow; it is billed once per pair. Excludes draft and local tools."
                  if shared_probe else
                  "Feature workflow usage is feature selection plus feature repair; elapsed time excludes local tool time.")
    svg, bottom = _frame(
        cases, chart_x, "T3 repair usage by case",
        "Repair usage for each arm, with the hypothesis call shown separately." if shared_probe else
        "Repair usage for each arm, with the feature-selection call shown separately.",
        ("Plain repair", "Feature repair", query),
        ("A dot marks a recorded zero. Unknown usage has no plotted mark.", accounting),
    )
    for index, (title, key) in enumerate((("Elapsed (seconds)", "seconds"), ("Reported credits", "credits"))):
        rows = [tuple((case[arm][key], False) for arm in ("plain", "feature", "probe")) for case in cases]
        maximum = max((value for row in rows for value, _ in row if value is not None), default=0)
        _bar_panel(svg, chart_x + index * (_PANEL_WIDTH + _PANEL_GAP), bottom, title, rows, _ticks(maximum))
    return svg.render()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, metavar="INPUT.json")
    parser.add_argument("output_dir", type=Path, metavar="OUTPUT_DIR")
    args = parser.parse_args(argv)
    try:
        data = json.loads(args.input.read_text(encoding="utf-8"))
        cases = data["cases"]
        args.output_dir.mkdir(parents=True, exist_ok=True)
        (args.output_dir / "t3-feature-repair-gains.svg").write_text(
            _gain_chart(cases, evidence_pairs=data.get("evidence_pairs")), encoding="utf-8",
        )
        (args.output_dir / "t3-feature-repair-usage.svg").write_text(
            _usage_chart(cases, shared_probe=data.get("shared_probe", False)), encoding="utf-8",
        )
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
