"""法律与离线文档静态资源一致性检查。"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "frontend" / "public"


def test_legal_copies_match_root_sources():
    assert (PUBLIC / "legal" / "LICENSE").read_bytes() == (ROOT / "LICENSE").read_bytes()
    assert (
        (PUBLIC / "legal" / "THIRD_PARTY_NOTICES.md").read_bytes()
        == (ROOT / "THIRD_PARTY_NOTICES.md").read_bytes()
    )
    for source in (ROOT / "licenses").glob("*.txt"):
        target = PUBLIC / "legal" / "licenses" / source.name
        assert target.is_file()
        assert target.read_bytes() == source.read_bytes()


def test_settings_legal_and_docs_links_exist():
    settings = (ROOT / "frontend" / "src" / "views" / "SettingsView.vue").read_text()
    assert 'href="/legal/LICENSE.html"' in settings
    assert 'href="/legal/THIRD_PARTY_NOTICES.html"' in settings
    assert 'href: "/docs/manual/README.html"' in settings
    assert 'href: "/docs/README.html"' in settings
    for relative in (
        "legal/LICENSE.html",
        "legal/THIRD_PARTY_NOTICES.html",
        "docs/README.html",
        "docs/manual/README.html",
    ):
        assert (PUBLIC / relative).is_file()


def test_third_party_notices_html_license_links_exist():
    html = (PUBLIC / "legal" / "THIRD_PARTY_NOTICES.html").read_text()
    links = re.findall(r'href="(licenses/[^"]+)"', html)
    assert links
    for link in links:
        assert (PUBLIC / "legal" / link).is_file()


def test_offline_docs_generated_for_manual_and_readme():
    expected = [
        "docs/README.html",
        "docs/CHANGELOG.html",
        "docs/SECURITY.html",
        "docs/manual/README.html",
        "docs/manual/quickstart.html",
        "docs/manual/user-guide.html",
        "docs/manual/operations.html",
        "docs/manual/configuration.html",
        "docs/manual/api.html",
    ]
    for relative in expected:
        path = PUBLIC / relative
        assert path.is_file()
        assert "<html" in path.read_text().lower()
