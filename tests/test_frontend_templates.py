"""Frontend content contracts for the public-safety, open-source deployment."""

import re
from pathlib import Path

import pytest

from app import create_app
from app.config import Config


@pytest.fixture()
def client(tmp_path):
    class TestConfig(Config):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'frontend.sqlite'}"
        UPLOAD_DIR = str(tmp_path / "uploads")
        RESULT_DIR = str(tmp_path / "results")
        WEIGHTS_DIR = str(tmp_path / "weights")
        SECRET_KEY = "test"

    app = create_app(TestConfig)
    app.config.update(TESTING=True)
    with app.test_client() as test_client:
        yield test_client


def test_templates_do_not_contain_single_brace_gettext_remnants():
    templates_dir = Path(__file__).resolve().parent.parent / "app/templates"
    malformed = []
    pattern = re.compile(r"(?<!\{)\{ _\(")
    for template in templates_dir.glob("*.html"):
        for lineno, line in enumerate(template.read_text(encoding="utf-8").splitlines(), start=1):
            if pattern.search(line):
                malformed.append(f"{template.name}:{lineno}: {line.strip()}")
    assert not malformed, "Malformed Jinja gettext (use {{ _('...') }}):\n" + "\n".join(malformed)


def test_logo_asset_is_used_in_header_and_footer(client):
    logo_path = Path(__file__).resolve().parent.parent / "app/static/img/logo.png"
    assert logo_path.is_file()

    response = client.get("/")
    assert response.status_code == 200
    html = response.data.decode()
    logo_tag = '<img class="brand-logo" src="/static/img/logo.png" alt="" width="512" height="575">'

    header_start = html.index('<header class="site-nav"')
    header_end = html.index("</header>")
    assert logo_tag in html[header_start:header_end]

    footer_start = html.index('<footer class="site-footer"')
    footer_end = html.index("</footer>")
    assert logo_tag in html[footer_start:footer_end]


def test_landing_is_public_safety_open_source_without_pricing_or_stories(client):
    response = client.get("/")
    assert response.status_code == 200
    html = response.data.decode()

    assert "police officers" in html
    assert "public-safety" in html
    assert "Open source" in html
    assert "Self-hosted" in html
    assert "human verification" in html.lower()
    assert "{{ url_for" not in html

    removed = [
        "pricing",
        "testimonials",
        "customer stories",
        "your story",
        "our story",
        "story-band",
        'id="story"',
        'id="testimonials"',
        'id="pricing"',
        "three analyses are included",
        "no card required",
        "unique-entry",
        "unique entries",
    ]
    for phrase in removed:
        assert phrase.lower() not in html.lower()

    header_start = html.index('<header class="site-nav"')
    header_end = html.index("</header>")
    nav = html[header_start:header_end]
    mobile_start = nav.index('id="mobile-menu"')

    assert 'href="/docs"' in nav[:mobile_start]
    assert 'href="/docs"' in nav[mobile_start:]
    assert 'href="https://github.com/JanRoslein/crowd_counter"' in nav
    assert "Stories" not in nav
    assert "Pricing" not in nav

    footer = html[html.index('<footer class="site-footer"') : html.index("</footer>")]
    assert 'href="/docs"' in footer
    assert 'href="/docs#tracking"' in footer
    assert 'href="/docs#counting"' in footer
    assert "Pricing" not in footer
    assert "Stories" not in footer
    assert "mailto:hello@crowdcounter.app" not in footer


def test_docs_explain_tracking_counting_outputs_and_responsible_use(client):
    response = client.get("/docs")
    assert response.status_code == 200
    html = response.data.decode()

    required = [
        "How tracking works",
        "How counting works",
        "ByteTrack",
        "temporary track IDs",
        "bounding-box center",
        "unique_count",
        "max_concurrent_in_area",
        "Unique in area",
        "Max in area at once",
        "not an entry counter",
        "maximum number of",
        "Annotated MP4",
        "Downloadable JSON" if "Downloadable JSON" in html else "JSON output",
        "original",
        "Verification checklist",
        "Responsible use",
        "police",
        "Self-hosting",
        "Open source",
    ]
    for phrase in required:
        assert phrase.lower() in html.lower(), phrase

    # Core factual correction: unique inside tracks, not first-entry-only counting.
    assert "at least one processed frame" in html
    assert "leaving and re-entering does not add another count" in html
    assert "not a verified name or identity" in html.lower()

    home = client.get("/").data.decode()
    assert 'href="/docs"' in home
    sitemap = client.get("/sitemap.xml").data.decode()
    assert "<loc>http://localhost/docs</loc>" in sitemap


def test_app_does_not_keep_newsletter_or_pricing_js_hooks():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    for relative in [
        "app/static/js/landing.js",
        "app/static/js/site.js",
        "app/templates/base.html",
        "app/templates/landing.html",
    ]:
        source = (root / relative).read_text().lower()
        assert "newsletter" not in source
        assert "billing-toggle" not in source
        assert "price-value" not in source
