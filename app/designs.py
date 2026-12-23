"""Built-in CAD recipes and the offline prompt parser."""

import re
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class Parameter:
    key: str
    label: str
    value: float
    min: float
    max: float
    step: float
    aliases: tuple[str, ...] = ()

    def describe(self, value: float) -> dict:
        return {
            "key": self.key, "label": self.label, "value": value,
            "min": self.min, "max": self.max, "step": self.step, "unit": "mm",
        }


@dataclass(frozen=True)
class Design:
    name: str
    prompt: str
    summary: str
    match: re.Pattern
    parameters: tuple[Parameter, ...]


DESIGNS = {
    "drywall-clip": Design(
        "Drywall patch clip", "Build a drywall patch clip",
        "The short jaw slips over the existing drywall. The drilled backing tab supports the patch. "
        "The two boards in Try it are fit references, not printable parts. Check fit on scrap first; not a structural fixing.",
        re.compile(r"\b(?:drywall|plasterboard)(?: patch)? clip\b"),
        (
            Parameter("board", "Drywall thickness", 12.7, 6, 25, .1, ("board thickness", "drywall", "plasterboard")),
            Parameter("width", "Clip width", 22, 14, 50, 1, ("wide", "width")),
            Parameter("grip", "Jaw depth", 12, 6, 24, 1, ("grip depth",)),
            Parameter("landing", "Backing tab length", 16, 10, 32, 1, ("tab length",)),
            Parameter("wall", "Wall thickness", 2.4, 1.6, 4, .1),
            Parameter("clearance", "Fit clearance", .5, .2, 1.5, .05, ("clearance",)),
        ),
    ),
    "cable-clip": Design(
        "Cable clip", "Make a cable clip for an 8 mm cable",
        "An open-ring cable guide with a screw tab. The gray cylinder represents the nominal cable diameter. "
        "Choose a material that flexes and check insertion on a test print.",
        re.compile(r"\b(?:cable|cord|wire)(?: guide| retaining)? clip\b"),
        (
            Parameter("diameter", "Cable diameter", 8, 4, 20, .1, ("cable", "diameter", "cord")),
            Parameter("width", "Clip width", 12, 6, 30, 1, ("wide", "width")),
            Parameter("wall", "Wall thickness", 2.4, 1.6, 4, .1),
            Parameter("clearance", "Radial clearance", .4, .2, 1.5, .05, ("fit clearance", "clearance")),
        ),
    ),
    "mounting-bracket": Design(
        "Right-angle mounting bracket", "Make a 40 mm wide right-angle mounting bracket",
        "An L-shaped bracket with a pair of through holes in each leg. Use the section view to check hole placement. "
        "The model has no load rating.",
        re.compile(r"\b(?:(?:right[ -]angle|l[ -]shaped|90[ -]degree) )?(?:(?:mounting|corner) bracket|l[ -]bracket)\b"),
        (
            Parameter("width", "Bracket width", 36, 20, 90, 1, ("wide", "width")),
            Parameter("height", "Upright height", 30, 20, 90, 1, ("height", "tall")),
            Parameter("depth", "Base depth", 28, 20, 90, 1, ("depth", "deep")),
            Parameter("wall", "Wall thickness", 4, 2.5, 6, .1),
            Parameter("hole", "Hole diameter", 4.5, 3, 6, .1, ("holes", "screw holes")),
        ),
    ),
}

NUMBER = r"(?:\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?|\.\d+)"
MEASURE = rf"(?P<amount>-?{NUMBER})\s*(?P<unit>mm\b|cm\b|inches\b|inch\b|in\b|\")"


def parse_prompt(prompt: str, previous: str | None) -> tuple[str, dict[str, float]]:
    text = " ".join(prompt.lower().replace("\u2011", "-").split())
    matches = [key for key, design in DESIGNS.items() if design.match.search(text)]
    if len(matches) > 1:
        raise ValueError("Build one part at a time: drywall patch clip, cable clip, or mounting bracket.")
    kind = matches[0] if matches else previous
    changes = {}
    if kind is not None:
        design = DESIGNS[kind]
        text = design.match.sub(" ", text)
        labels = {alias: p.key for p in design.parameters for alias in (p.label.lower(), *p.aliases)}
        names = "|".join(re.escape(label) for label in sorted(labels, key=len, reverse=True))
        measure = re.compile(MEASURE)
        alias = rf"\b(?P<label>{names})\b"
        dimension = re.compile(
            rf"{alias}\s*(?:to |of |is |at |=\s*|:\s*)?{MEASURE}"
            rf"|{MEASURE.replace('amount', 'after').replace('unit>', 'after_unit>')}\s*(?:-\s*)?"
            rf"{alias.replace('label>', 'after_label>')}"
        )
        for match in dimension.finditer(text):
            fields = match.groupdict()
            key = labels[fields["label"] or fields["after_label"]]
            amount = fields["amount"] or fields["after"]
            unit = fields["unit"] or fields["after_unit"]
            if key in changes:
                raise ValueError(f"Specify {key} only once.")
            if "/" in amount:
                whole, _, fraction = amount.strip().rpartition(" ")
                numerator, denominator = map(int, fraction.split("/"))
                if denominator == 0:
                    raise ValueError("A measurement cannot have a zero denominator.")
                value = (abs(int(whole or 0)) + abs(numerator) / denominator) * (-1 if amount.startswith("-") else 1)
            else:
                value = float(amount)
            changes[key] = round(value * {"mm": 1, "cm": 10}.get(unit, 25.4), 4)
        if measure.search(dimension.sub(" ", text)):
            raise ValueError("Name the dimension with its measurement, e.g. ‘drywall thickness 12.7 mm’.")
        if changes or matches:
            return kind, changes
    if previous:
        raise ValueError("Give a new supported part or a dimension with units, e.g. ‘set clip width to 28 mm’.")
    raise ValueError("This studio has no prompt model connected. Try a drywall patch clip, cable clip, or right-angle mounting bracket, or use an MCP client for a custom plan.")


def parameters_for(kind: str, changes: dict[str, float], previous: dict[str, float] | None = None) -> dict[str, float]:
    specs = {p.key: p for p in DESIGNS[kind].parameters}
    for key, value in changes.items():
        p = specs.get(key)
        if p is None:
            raise ValueError(f"Unknown parameter: {key}")
        if not isfinite(value) or not p.min <= value <= p.max:
            raise ValueError(f"{p.label} must be between {p.min:g} and {p.max:g} mm.")
    return {key: changes.get(key, previous[key] if previous else p.value) for key, p in specs.items()}
