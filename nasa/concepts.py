"""Domain vocabulary, literal recognizers and directed relation grammar.

Patterns only propose facts between grounded mentions within one sentence.
No guesses about the subject of a pronoun or the owner of an isolated value.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

VOCAB = Path(__file__).with_name("vocabulary.json")
DASH = str.maketrans("–—‑−‐", "-----")


def norm(text: str) -> str:
    return text.translate(DASH).casefold()


VOCABULARY: dict[str, list[str]] = json.loads(VOCAB.read_text())
TERMS = {
    norm(alias): (kind, term.split("|")[0])
    for kind, terms in VOCABULARY.items()
    for term in terms
    for alias in term.split("|")
}
PATTERN = re.compile(
    r"(?<!\w)(?:"
    + "|".join(map(re.escape, sorted(TERMS, key=len, reverse=True)))
    + r")(?:(?!\w)|(?=\d{1,2}-\d{1,2}\b))",
    re.I,
)
MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
DATE = re.compile(
    rf"\b{MONTH} (?:to {MONTH} )?(?:\d{{1,2}}(?:st|nd|rd|th)?(?: and \d{{1,2}}(?:st|nd|rd|th)?)?,? )?(?:19|20)\d\d\b"
)
QUANTITY = re.compile(
    r"(?<![\w.])([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*-?\s*(kg/m3|m/s|km/s|W/m2|m/s2|g/cm3|kg|km|cm|mm|µm|microns?|m|nmi|kft|feet|ft|kHz|MHz|Hz|MPa|kPa|Pa|rpm|RPM|kW|W|Vdc|dBµA|dB|mA|kV|V|mAh|kWh|Wh|°C|°F|degrees|percent|%|hours?|days?|min|minutes?|seconds?|sec|G)(?!\w|/)"
)
FLIGHT = re.compile(r"\b(Flights?|Apollo|Sol|Artemis) (\d{1,3})(?: and (\d{1,3}))?\b")
MODEL = re.compile(r"\b[A-Z][A-Za-z]+ \d{3,}[A-Z]\d+\b")


@dataclass(frozen=True)
class Mention:
    kind: str
    label: str
    start: int
    end: int
    value: float | None = None
    unit: str | None = None


def mentions(text: str) -> list[Mention]:
    normalized = text.translate(DASH)
    found = []
    for m in PATTERN.finditer(normalized):
        kind, name = TERMS[norm(m[0])]
        if m.end() < len(text) and text[m.end()].isdigit() and kind != "Software":
            continue
        # Avoid reading ordinary unit symbols as abbreviated hardware names.
        if (
            len(m[0]) <= 4
            and m[0].islower()
            and name != m[0]
            and m[0] not in ("wing", "seal", "wire")
        ):
            continue
        found.append(Mention(kind, name, *m.span()))
    for m in FLIGHT.finditer(text):
        for number in m.group(2, 3):
            if number and m[1] != "Artemis":
                found.append(
                    Mention(
                        "Mission" if m[1] == "Apollo" else "Event",
                        m[1].removesuffix("s") + " " + number,
                        *m.span(),
                    )
                )
    for m in MODEL.finditer(text):
        found.append(Mention("Model", m[0], *m.span()))
    for m in DATE.finditer(text):
        found.append(Mention("Date", m[0], *m.span()))
    for m in QUANTITY.finditer(normalized):
        unit = {"percent": "%", "rpm": "RPM", "degrees": "°", "feet": "ft"}.get(
            m[2], m[2]
        )
        value = float(m[1].replace(",", ""))
        found.append(
            Mention("Measurement", f"{value:.12g} {unit}", *m.span(), value, unit)
        )
    return sorted(found, key=lambda x: (x.start, -x.end))


# Left type, intervening text, right type, predicate, reverse direction.
HARDWARE = "Component Instrument System Aircraft Spacecraft"
NAMED = HARDWARE + " Mission Method Software Experiment Model"
RULES = [
    ("Material", r"^ $", "Phenomenon", "exhibits", False),
    ("Phenomenon", r"^ (?:to the |on the )?$", "Component", "affects", False),
    (
        "Phenomenon",
        r"^ (?:to the [a-z]+ )?(?:could |may |can )?(?:impact|affect) (?:their |the )?$",
        "Property",
        "may_affect",
        False,
    ),
    ("Property", r"^ decreases as $", "Property", "decreases_as_rises", False),
    ("Experiment", r" (?:at|in) $", "Facility", "located_at", False),
    ("Software", r"^ (?:was )?used (?:for|in|as the) $", "Method", "implements", False),
    (
        "Software",
        r"^ (?:flow |computational )?solver was used to (?:investigate|analyze) (?:the )?$",
        "Aircraft Spacecraft",
        "models",
        False,
    ),
    ("Instrument", r"^ (?:data )?(?:has|had) (?:a )?$", "Property", "reports", False),
    (
        "Component Aircraft System Spacecraft",
        r"^ (?:has|had|achieved) (?:a |an |the )?$",
        "Property",
        "reports",
        False,
    ),
    (
        "Component",
        r"^ (?:was |is )?(?:deployed|released) (?:two |three |the )?$",
        "Component",
        "deploys",
        False,
    ),
    (
        "System",
        r"^ (?:deployed|released) (?:two |three |the )?$",
        "Component",
        "deploys",
        False,
    ),
    (
        NAMED,
        r"(?:developed|designed|manufactured|produced|built) by (?:the )?$",
        "Organization",
        "developed_by",
        False,
    ),
    (
        "Organization",
        r"^\)?(?: \([a-z]+\))?[ -](?:designed|developed|manufactured|built)[ -](?:the |a |an )?$",
        NAMED,
        "developed_by",
        True,
    ),
    (
        "Aircraft Spacecraft",
        r"(?:will be|would be|to be) deployed (?:from|via|by)",
        "Spacecraft",
        "planned_deployment_from",
        False,
    ),
    ("Mission", r"\busing (?:the )?$", "Spacecraft", "uses", False),
    (
        "Mission Event",
        r"\b(?:launched|occurred|flew) (?:on|in)",
        "Date",
        "occurred_on",
        False,
    ),
    (
        "Event Experiment",
        r"(?:occurred|conducted|took place|taken place|performed) (?:in|at)",
        "Place Facility Organization",
        "located_at",
        False,
    ),
    (
        "Experiment",
        r"(?:conducted|performed|completed|took place) (?:from|in|on)",
        "Date",
        "occurred_on",
        False,
    ),
    (
        HARDWARE,
        r"(?:connected|attached|mounted|installed) (?:onto|to|on|in) ",
        HARDWARE,
        "connected_to",
        False,
    ),
    (
        HARDWARE,
        r"(?:consists of|composed of|includes|features|contains) (?:a |an |the |two |a series of )?$",
        "Component Instrument System",
        "has_part",
        False,
    ),
    (HARDWARE, r"^(?:’s |'s | )?$", "Component", "has_part", False),
    (
        "Experiment Method Software System",
        r"\b(?:using|used|utiliz(?:ing|es)|employs|incorporates) (?:a |the |an )?$",
        NAMED + " Material",
        "uses",
        False,
    ),
    (
        "Instrument",
        r"(?:measures?|for (?:higher resolution )?|measurements of )$",
        "Property",
        "measures",
        False,
    ),
    (
        "Material",
        r"(?:selected|chosen|used) for (?:the )?$",
        "Component",
        "made_of",
        True,
    ),
    ("Material", r"^ $", "Component", "made_of", True),
    (
        "Property",
        r"^(?: (?:of|is|was|=|at|around|of up to|of approximately|of about|of roughly|was set to|is constrained to|of at least|from|to) )$",
        "Measurement",
        "has_value",
        False,
    ),
    (
        "Measurement",
        r"^ (?:maximum |total |design |science )?$",
        "Property",
        "has_value",
        True,
    ),
]


def facts(text: str, items: list[Mention]):
    for i, left in enumerate(items):
        for j, right in enumerate(items[i + 1 :], i + 1):
            if right.start - left.end > 85:
                break
            gap = norm(text[left.end : right.start])
            if (
                not gap
                or left.label == right.label
                or re.search(r"[.;?!]|\b(?:never|not|without)\b", gap)
            ):
                continue
            for a, pattern, b, verb, reverse in RULES:
                if (
                    left.kind in a.split()
                    and right.kind in b.split()
                    and re.search(pattern, gap)
                ):
                    if verb == "decreases_as_rises" and not text[
                        right.end :
                    ].startswith(" increases"):
                        continue
                    if verb == "deploys" and text[right.end :].startswith(" pilot"):
                        continue
                    if not supported(left, right, verb, gap, items[i + 1 : j]):
                        continue
                    yield (
                        (right if reverse else left),
                        verb,
                        (left if reverse else right),
                    )
                    break


# Constrain property links by physical dimension. The quote keeps qualifiers
# such as “up to”, “roughly”, baseline vs predicted, and the test conditions.
UNITS = {
    "mass": "kg",
    "payload": "kg",
    "altitude": "m km kft ft",
    "range": "km m nmi",
    "rotor radius": "m cm mm",
    "rotor diameter": "m cm mm",
    "rotor speed": "RPM",
    "efficiency": "%",
    "thickness ratio": "%",
    "solidity": "%",
    "density": "kg/m3 g/cm3",
    "frequency": "Hz kHz MHz",
    "sampling frequency": "Hz kHz MHz",
    "switching frequency": "Hz kHz MHz",
    "speed": "m/s km/s RPM",
    "airspeed": "m/s km/s",
    "tip speed": "m/s km/s",
    "velocity": "m/s km/s",
    "pressure": "Pa kPa MPa",
    "peak stress": "MPa Pa kPa",
    "voltage": "V Vdc kV",
    "launch load": "G",
    "endurance": "min minutes hours sec",
    "hover time": "min minutes sec",
    "temperature": "°C °F",
    "noise floor": "dB dBµA",
    "sweep amplitude": "°",
}


def supported(
    left: Mention, right: Mention, verb: str, gap: str, between: list[Mention]
) -> bool:
    if verb == "developed_by":
        if left.kind == "Experiment" and "technique" in gap:
            return False
        return (
            not between
            or (left.kind == "Method" and all(x.kind == "Experiment" for x in between))
        ) and "materials" not in gap
    if verb == "occurred_on":
        return " and " not in right.label
    if verb == "located_at":
        return not any(x.kind == "Place" for x in between)
    if verb == "uses":
        return (
            not any(x.kind == left.kind for x in between) and right.kind != "Component"
        )
    if verb == "may_affect":
        return all(x.kind == "Component" for x in between)
    if verb == "connected_to":
        return not any(
            x.kind in HARDWARE.split()
            and x.label not in (left.label, right.label, "Orion")
            for x in between
        )
    if between:
        return False
    if verb == "has_part" and left.kind == "Component":
        return left.label in {
            "LAS hatch",
            "hatch",
            "rotor",
            "cruise motor",
            "high lift motor",
            "high lift motor controller",
            "radiator",
            "Parallel PowerCable",
        }
    if verb == "has_value":
        prop, value = (left, right) if left.kind == "Property" else (right, left)
        return value.unit in UNITS.get(prop.label, "").split()
    if verb == "made_of":
        return left.label != "lunar dust"
    if verb == "exhibits":
        return left.label == "lunar dust" and right.label in {
            "adhesion",
            "abrasion",
            "dust accumulation",
            "infiltration",
        }
    if verb == "affects":
        return gap.strip() != "" and left.label in {
            "adhesion",
            "abrasion",
            "infiltration",
            "galling",
            "dust deposition",
        }
    return True
