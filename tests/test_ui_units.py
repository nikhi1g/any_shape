"""Inches: what a person sees and types is in the window's unit, what is sent stays in mm."""
from tests.test_ui_shell import CHROME, run_js

import pytest

pytestmark = pytest.mark.skipif(not CHROME, reason="Chrome")


def test_inches_are_shown_and_typed_and_millimetres_are_sent():
    r = run_js("""
const { len } = await import('/ui/core/dom.js');
Object.assign(len, { unit: 'in', mm: 25.4 });
anyshape.select(['hook']);
await wait();
const at = () => $('#inspector .field:not(.place) input.num-field');
let field = at(); const label = field.closest('.field').querySelector('.muted').textContent.trim();
const was = field.value, slider = +field.closest('.field').querySelector('input[type=range]').value;
field.value = '2'; field.dispatchEvent(new Event('change'));
await wait();
const x = $('#inspector [aria-label="position x"]'); x.value = '1'; x.dispatchEvent(new Event('change'));
await wait();
field = at(); field.value = '30 mm'; field.dispatchEvent(new Event('change'));
await wait();
out = { label, was: +was, slider, size: [...document.querySelectorAll('#inspector dd')].map(d => d.textContent).find(t => / x .* x /.test(t)) };
""")
    sets = [a[1].split("=")[1] for a in r["sent"] if a[0] == "set"]
    assert sets == ["50.8", "30"]
    assert [a for a in r["sent"] if a[0] == "place"][0][2].startswith("at=25.4,")
    o = r["out"]
    assert o["label"] == "in" and o["size"].endswith(" in")
    assert o["was"] == pytest.approx(o["slider"] / 25.4, abs=5e-4)
