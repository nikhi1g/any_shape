"""`mass`: a part whose stated mass and modelled solid cannot both be right.

A part with a stated `mass_g` (`@part(bought=True, mass_g=...)`) weighs what it says and shows what it
models, and nothing else holds the two together: a plate rated 1134 g drawn at 417 cm3 is 2.7 g/cm3,
and cast iron is 7.2. The material is the part's `material`, else the one its name or the first line of
its doc names; a part that names none, or two, is not judged. A hollow or assembled part, or one drawn
as its envelope, says `solid=False` on its `@part`: it may then be lighter than its material, never
heavier. Library items are envelopes with a mass of their own, so they are not judged.
"""
from __future__ import annotations

import re

from ..model import Finding

FAR = 0.6  # a density under 0.6 or over 1 / 0.6 of the material's is no tolerance or simplification (estimate)
# Words in a part's name or doc -> (what to call it, g/cm3 or the library material that holds it).
# The numbers are typical handbook values (estimates): the test is whether a figure is far off.
WORDS = (
    (r"(?:cast|grey|gray|ductile) iron", "cast iron", 7.2),
    (r"stainless(?: steel)?", "stainless steel", "304"),
    (r"steel", "steel", "mild_steel"),
    (r"alumini?um", "aluminium", "6061-T6"),
    (r"brass", "brass", "brass"),
    (r"copper", "copper", "copper"),
    (r"titanium", "titanium", "ti_grade5"),
    (r"oak|beech|maple|birch|ash|walnut|hardwood", "hardwood", 0.7),
    (r"pine|spruce|fir|softwood|lumber", "softwood", "lumber"),
    (r"plywood", "plywood", "plywood"),
    (r"mdf", "MDF", "MDF"),
    (r"acrylic", "acrylic", "acrylic"),
    (r"concrete", "concrete", 2.4),
    (r"rubber", "rubber", 1.2),
)


def density(node) -> tuple[str, float] | None:
    """(material, g/cm3) of a part: its library material, else the one its name or doc line names."""
    from ..lib import materials
    if node.material:
        try:
            m = materials.get(node.material)
            return m["name"], float(m["density_g_cm3"])
        except KeyError:
            pass
    said = " ".join([node.name, str(node.definition or "").split(":")[-1],
                     (node.doc or "").strip().split("\n")[0]]).lower().replace("_", " ")
    found = {}
    for rx, name, rho in WORDS:
        said, n = re.subn(rf"\b(?:{rx})\b", " ", said)
        if n:
            found[name] = rho
    if len(found) != 1:
        return None
    name, rho = found.popitem()
    return name, float(rho if isinstance(rho, float) else materials.get(rho)["density_g_cm3"])


def mass(design) -> list[Finding]:
    """A warning per part whose stated mass over its volume is far from its material's density."""
    groups: dict = {}  # copies of one part are one finding
    for n in design.root.walk():
        meta = n.meta or {}
        if n.kind in ("made", "bought") and n.definition and not n.key and n.shape_key and meta.get("mass_g") is not None:
            groups.setdefault((n.definition, n.shape_key, str(meta["mass_g"]), n.material), []).append(n)
    found = []
    for (definition, _, grams, _), nodes in groups.items():
        n = nodes[0]
        vol = float((n.props or {}).get("volume_mm3") or 0.0) / 1000.0
        known = density(n)
        try:
            g = float(grams)
        except ValueError:
            continue
        if vol <= 0 or g <= 0 or known is None:
            continue
        name, rho = known
        is_, whole = g / vol, n.meta.get("solid") is not False
        if is_ <= rho / FAR and (is_ >= rho * FAR or not whole):
            continue
        copies = f" ({len(nodes)} of them)" if len(nodes) > 1 else ""
        found.append(Finding(
            "warn", "mass.density", n.path,
            f"{g:g} g over {vol:.4g} cm3 is {is_:.2g} g/cm3, and {name} is about {rho:g}{copies}",
            value=round(is_, 2), limit=rho, unit="g/cm3", kind="computed",
            hint=f"in {definition}: correct the size ({g:g} g of {name} is {g / rho:.4g} cm3) or mass_g (this solid is "
                 f"{vol * rho:.4g} g)" + ("; if it is hollow, assembled or drawn as its envelope, add solid=False to its @part"
                                          if whole and is_ < rho else "")))
    return found


__all__ = ["density", "mass"]
