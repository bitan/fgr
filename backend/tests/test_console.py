"""The enrolment console: served by the API, and honest about what it may load.

No browser runs in this suite, so these checks cover the things that break a
static page before a person ever clicks anything: the assets resolve, the CSP
actually permits the blob previews the console uses, and nothing in the markup
needs an inline script the CSP would block.
"""

import re

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

client = TestClient(app)


def test_console_page_and_its_assets_are_served():
    page = client.get("/console/")
    assert page.status_code == 200
    assert "enrolment console" in page.text
    assert "/console/console.js" in page.text
    assert "/console/console.css" in page.text

    assert client.get("/console/console.js").status_code == 200
    assert client.get("/console/console.css").status_code == 200


def test_the_page_needs_nothing_the_content_security_policy_blocks():
    page = client.get("/console/")
    csp = page.headers["content-security-policy"]

    assert "'unsafe-inline'" not in csp
    assert "img-src 'self' blob:" in csp
    # An inline <script>, an on* handler or a style attribute would be dropped
    # by that policy, and the console would silently do nothing.
    assert not re.search(r"<script(?![^>]*\bsrc=)", page.text)
    assert not re.search(r"<style[ >]", page.text)
    assert "onclick=" not in page.text
    assert "style=" not in page.text


def test_the_console_is_public_but_the_data_behind_it_is_not():
    """Static files hold no data; every endpoint they call checks identity."""
    assert client.get("/console/").status_code == 200
    assert client.get("/v1/admin/reviews").status_code == 401
    assert client.get("/v1/admin/people").status_code == 401
