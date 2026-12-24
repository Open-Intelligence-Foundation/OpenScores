"""Shared test setup: the suite never reaches the network."""
import pytest

from whitescore import collect, pipeline


@pytest.fixture(autouse=True)
def no_http(monkeypatch):
    """Project image discovery fetches logos, avatars and websites over plain
    HTTP; tests stub that layer out and get 'nothing found' unless they say
    otherwise."""
    monkeypatch.setattr(collect, "_http_get", lambda url, stream=False: None)


@pytest.fixture(autouse=True)
def site_output_in_tmp(monkeypatch, tmp_path_factory):
    """pipeline.run ends by writing project pages, the JSON API and the sitemap
    into the site directory; tests send that to a temporary directory so a run
    with fake data never lands in the real site."""
    monkeypatch.setattr(pipeline, "SITE_DIR", tmp_path_factory.mktemp("site"))
