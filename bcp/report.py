"""Build a portable interactive demonstration from synthetic data only."""

import base64
import json
from pathlib import Path

from bcp.demo import demo_data
from bcp.pipeline import Pipeline
from bcp.storage import write_local


def demo_report() -> bytes:
    """Bundle the study UI and precomputed demo results with networking disabled."""
    assets = Path(__file__).parent / "web"
    train, test = demo_data()
    results = {}
    for model in ("cox", "aft", "ensemble"):
        report, output = Pipeline().run(train, test, model)
        results[model] = {"report": report, "csv": output.decode()}
    payload = json.dumps(results, allow_nan=False).replace("<", r"\u003c")
    script = "\n".join(
        line.removeprefix("export ")
        for name in ("locale.js", "graphics.js", "app.js")
        for line in (assets / name).read_text(encoding="utf-8").splitlines()
        if not line.startswith("import ")
    )
    styles = (assets / "app.css").read_text(encoding="utf-8")
    content = (assets / "index.html").read_text(encoding="utf-8")
    content = content.replace(
        '<link rel="stylesheet" href="/app.css">',
        f"<style>{styles}</style>",
    ).replace(
        '<script type="module" src="/app.js"></script>',
        f'<script type="application/json" id="demo-results">{payload}</script>'
        f'<script type="module">{script}</script>',
    )
    for filename, mime in (("cells.webp", "image/webp"), ("logo.svg", "image/svg+xml")):
        encoded = base64.b64encode((assets / filename).read_bytes()).decode()
        content = content.replace(f"/{filename}", f"data:{mime};base64,{encoded}")
    return content.replace(
        "<head>",
        """<head>
        <meta http-equiv="Content-Security-Policy"
        content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline';
        img-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'">""",
    ).encode("utf-8")


if __name__ == "__main__":
    write_local("artifacts/OncoLens-demo.html", ".html", demo_report())
