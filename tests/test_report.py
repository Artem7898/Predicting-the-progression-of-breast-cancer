"""Portable demo uses fixed synthetic data and all resources are embedded."""

import json

from bcp.demo import demo_data
from bcp.report import demo_report


def test_portable_demo() -> None:
    """Check offline asset inclusion, model results and export integrity."""
    html = demo_report().decode()
    assert "connect-src 'none'" in html
    assert "data:image/webp;base64," in html
    assert '<script type="module" src=' not in html
    results = json.loads(html.split('id="demo-results">')[1].split("</script>")[0])
    assert set(results) == {"cox", "aft", "ensemble"}
    for key, payload in results.items():
        assert payload["report"]["model"] == key
        assert len(payload["csv"].splitlines()) == len(demo_data()[1].splitlines())
