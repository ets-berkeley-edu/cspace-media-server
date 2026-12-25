"""The SVG files Serena sends in place of a museum's image: only elements SVG 1.1 defines.

A browser ignores an element it doesn't know, but the SVG reader in CollectionSpace's reports (Batik) stops on one,
and the whole report fails.
"""

from importlib import resources

import pytest
from defusedxml.ElementTree import fromstring

SVG = "{http://www.w3.org/2000/svg}"
# The SVG 1.1 elements a still picture needs. Add another one only if SVG 1.1 defines it.
ALLOWED = {
    "svg", "g", "defs", "title", "desc", "metadata", "use", "symbol", "path", "rect", "circle", "ellipse", "line",
    "polyline", "polygon", "text", "tspan", "linearGradient", "radialGradient", "stop", "clipPath", "mask", "pattern",
}  # fmt: skip


@pytest.mark.parametrize("name", ["unavailable.svg", "placeholder.svg"])
def test_only_svg_elements(name: str) -> None:
    root = fromstring(resources.files("serena.static").joinpath(name).read_bytes())
    assert root.tag == f"{SVG}svg"
    elements = {e.tag.removeprefix(SVG) for e in root.iter() if e.tag.startswith(SVG)}
    assert elements <= ALLOWED, f"not SVG 1.1 elements: {sorted(elements - ALLOWED)}"
