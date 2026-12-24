"""The static output for crawlers and agents: sitemap, project pages, JSON API,
and the hand-written files that must agree with it."""
import json
import re
import xml.dom.minidom
from pathlib import Path

from test_pipeline import metrics_for

from whitescore import config, pipeline, sitegen

SITE = Path(__file__).resolve().parent.parent / "site"
ROOT = SITE.parent


def board_of(*names, **overrides):
    projects = []
    for rank, name in enumerate(names, 1):
        p = pipeline.build_project(metrics_for(name))
        p["rank"] = rank
        p["delta_7d"] = {"overall": 1.5, "stars": 10}
        p.update(overrides.get(name.replace("/", "__"), {}))
        projects.append(p)
    return {"generated_at": "2026-12-24T11:38:21Z", "version": "0.1.0", "window_days": 90,
            "project_count": len(projects), "categories": sorted({p["category"] for p in projects}),
            "weights": {"overall": config.OVERALL_WEIGHTS, "maturity": config.MATURITY_WEIGHTS,
                        "health": config.HEALTH_WEIGHTS, "popularity": config.POPULARITY_WEIGHTS,
                        "risk": config.RISK_WEIGHTS, "sustainability": config.SUSTAINABILITY_WEIGHTS},
            "license": config.DATA_LICENSE, "license_url": config.DATA_LICENSE_URL,
            "attribution": config.DATA_ATTRIBUTION, "projects": projects}


def test_build_writes_pages_api_and_sitemap_at_lower_case_paths(tmp_path):
    board = board_of("Acme/AI-Tool", "b/two")
    history = {"Acme/AI-Tool": [{"d": "2026-12-23", "o": 80.0, "stars": 100}]}
    assert sitegen.build(board, history, tmp_path) == {"projects": 2, "skipped": 0}

    page = (tmp_path / "projects" / "acme" / "ai-tool" / "index.html").read_text()
    assert '<link rel="canonical" href="https://openscores.io/projects/acme/ai-tool/">' in page
    assert "<title>Acme/AI-Tool · White Score" in page
    assert 'href="../../../styles.css"' in page and 'href="../../../#Acme%2FAI-Tool"' in page
    assert "rank 1 of 2 open source AI projects" in page
    ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S).group(1))
    types = {node["@type"] for node in ld["@graph"]}
    assert types == {"SoftwareSourceCode", "WebPage", "BreadcrumbList"}
    assert ld["@graph"][0]["codeRepository"] == "https://github.com/Acme/AI-Tool"

    record = json.loads((tmp_path / "api" / "projects" / "acme" / "ai-tool.json").read_text())
    assert record["schema"] == "openscores.project/1" and record["project"]["full_name"] == "Acme/AI-Tool"
    assert record["history"] == history["Acme/AI-Tool"]
    assert record["links"]["page"] == "https://openscores.io/projects/acme/ai-tool/"
    assert record["links"]["interactive"] == "https://openscores.io/#Acme%2FAI-Tool"
    assert json.loads((tmp_path / "api" / "projects" / "b" / "two.json").read_text())["history"] == []

    index = json.loads((tmp_path / "api" / "index.json").read_text())
    assert index["schema"] == "openscores.index/1" and index["project_count"] == 2
    assert [p["full_name"] for p in index["projects"]] == ["Acme/AI-Tool", "b/two"]
    first = index["projects"][0]
    assert first["json"] == "https://openscores.io/api/projects/acme/ai-tool.json"
    assert first["overall"] == board["projects"][0]["scores"]["overall"] and first["overall_change_7d"] == 1.5
    assert index["score_direction"]["risk"] == "lower is better"

    directory = (tmp_path / "projects" / "index.html").read_text()
    assert 'href="../projects/acme/ai-tool/"' in directory and ">b/two</a>" in directory

    urls = [n.firstChild.data for n in xml.dom.minidom.parse(str(tmp_path / "sitemap.xml")).getElementsByTagName("loc")]
    assert urls[0] == "https://openscores.io/" and "https://openscores.io/agents.html" in urls
    assert "https://openscores.io/projects/acme/ai-tool/" in urls and "https://openscores.io/projects/b/two/" in urls
    assert len(urls) == len(sitegen.STATIC_PAGES) + 2


def test_untrusted_repository_text_is_escaped_everywhere(tmp_path):
    nasty = {"description": '</script><script>alert(1)</script> "quoted" <b>bold</b>',
             "topics": ["<img src=x onerror=alert(1)>"], "homepage": "javascript:alert(1)",
             "image": "javascript:alert(2)"}
    sitegen.build(board_of("a/one", a__one=nasty), {}, tmp_path)
    page = (tmp_path / "projects" / "a" / "one" / "index.html").read_text()
    assert "<script>alert(1)</script>" not in page and "<b>bold</b>" not in page
    assert "<img src=x" not in page and "javascript:alert" not in page
    # the JSON-LD block survives a </script> in the description and still parses
    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)
    assert len(blocks) == 1 and "alert(1)" in json.loads(blocks[0])["@graph"][0]["description"]


def test_rebuild_drops_projects_that_left_and_refuses_unsafe_names(tmp_path):
    sitegen.build(board_of("a/one", "b/two"), {}, tmp_path)
    assert (tmp_path / "projects" / "b" / "two" / "index.html").exists()
    unsafe = board_of("a/one", "c/three")
    unsafe["projects"][1]["full_name"] = "../../etc"
    assert sitegen.build(unsafe, {}, tmp_path) == {"projects": 1, "skipped": 1}
    assert not (tmp_path / "projects" / "b").exists() and not (tmp_path / "api" / "projects" / "b").exists()
    assert (tmp_path / "projects" / "a" / "one" / "index.html").exists()
    assert not (tmp_path.parent / "etc").exists()
    assert sitegen._safe("a/b") and not sitegen._safe("a/..") and not sitegen._safe("nope") and not sitegen._safe("a/b/c")


def test_pipeline_run_builds_the_site(tmp_path, monkeypatch):
    class Client:
        def __init__(self, token=None, *a, **kw):
            self.token, self.requests_made, self.graphql_points_used = token or "t", 0, 0

        def rest(self, path, params=None, allow_404=True, headers=None):
            return None

    monkeypatch.setattr(pipeline, "GitHubClient", Client)
    monkeypatch.setattr(pipeline, "collect_repo", lambda client, name, now: metrics_for(name))
    monkeypatch.setattr(pipeline, "fetch_light", lambda client, names: {})
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(pipeline, "SITE_DIR", tmp_path)
    monkeypatch.setattr(pipeline, "LEADERBOARD_PATH", tmp_path / "data" / "leaderboard.json")
    monkeypatch.setattr(pipeline, "HISTORY_PATH", tmp_path / "data" / "history.json")
    monkeypatch.setattr(pipeline, "CACHE_PATH", tmp_path / "cache.json")
    monkeypatch.setattr(pipeline, "TOKEN_PREFS_PATH", tmp_path / "prefs.json")
    monkeypatch.delenv("GITHUB_TOKEN_FALLBACK", raising=False)
    pipeline.run(repos=["a/one"])
    assert (tmp_path / "sitemap.xml").exists() and (tmp_path / "projects" / "a" / "one" / "index.html").exists()
    record = json.loads((tmp_path / "api" / "projects" / "a" / "one.json").read_text())
    assert record["project"]["rank"] == 1 and len(record["history"]) == 1     # today's point


# ---------------------------------------------------------------- the hand-written files
def test_robots_txt_allows_crawling_and_names_the_sitemap():
    robots = (SITE / "robots.txt").read_text()
    assert "User-agent: *" in robots and re.search(r"^Allow: /$", robots, re.M)
    assert "Sitemap: %s/sitemap.xml" % config.SITE_URL in robots
    assert not re.search(r"^Disallow: /$", robots, re.M)


def test_every_page_has_the_search_and_sharing_metadata():
    pages = {"index.html": "/", "catalog.html": "/catalog.html", "methodology.html": "/methodology.html",
             "agents.html": "/agents.html"}
    for name, path in pages.items():
        text = (SITE / name).read_text()
        assert '<link rel="canonical" href="%s%s">' % (config.SITE_URL, path) in text, name
        for needle in ('<meta name="description" content="', 'property="og:title"', 'property="og:image"',
                       'name="twitter:card" content="summary_large_image"', 'rel="alternate" type="text/markdown"',
                       'src="agent-tools.js"', 'href="agents.html"'):
            assert needle in text, (name, needle)
        assert len(re.findall(r"<title>[^<]{20,70}</title>", text)) == 1, name
        description = re.search(r'<meta name="description" content="([^"]+)"', text).group(1)
        assert 80 <= len(description) <= 220, (name, len(description))
        for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', text, re.S):
            json.loads(block)
        assert sitegen.STATIC_PAGES and any(p == path.lstrip("/") for p, _ in sitegen.STATIC_PAGES), name
    for asset in ("og.png", "favicon.svg", "favicon.ico", "apple-touch-icon.png", "404.html", "llms.txt", "agents.md"):
        assert (SITE / asset).stat().st_size > 0, asset


def test_agent_docs_openapi_and_tools_describe_the_same_api():
    spec = json.loads((SITE / "api" / "openapi.json").read_text())
    assert spec["openapi"].startswith("3.1") and spec["servers"] == [{"url": config.SITE_URL}]
    assert {"/api/index.json", "/api/projects/{owner}/{name}.json", "/data/leaderboard.json"} <= set(spec["paths"])
    # every field the generator writes for an index entry is documented, and nothing else
    entry = sitegen.index_entry(board_of("a/one")["projects"][0])
    assert set(entry) == set(spec["components"]["schemas"]["IndexEntry"]["properties"])
    record = sitegen.build_project_json(board_of("a/one"), board_of("a/one")["projects"][0], [])
    documented = set(spec["components"]["schemas"]["Meta"]["properties"]) | \
        set(spec["components"]["schemas"]["ProjectFile"]["allOf"][1]["properties"])
    assert set(record) == documented
    assert set(sitegen.HISTORY_KEYS) == set(spec["components"]["schemas"]["HistoryPoint"]["properties"])

    agents, llms, tools = (SITE / "agents.md").read_text(), (SITE / "llms.txt").read_text(), (SITE / "agent-tools.js").read_text()
    for needle in ("/api/index.json", "/api/projects/{owner}/{name}.json", "lower is better", "generated_at",
                   "CC BY 4.0", "openscores_search_projects", "window.OpenScores"):
        assert needle in agents, needle
    for name in re.findall(r'name: "(openscores_[a-z_]+)"', tools):
        assert name in agents, name
    assert llms.startswith("# OpenScores\n\n> ") and "%s/agents.md" % config.SITE_URL in llms
    # every sort key the tools accept is a field of an index entry
    keys = json.loads(re.search(r"var SORT_KEYS = (\[[^\]]+\]);", tools).group(1))
    assert set(keys) <= set(entry)
    assert (ROOT / "AGENTS.md").read_text().startswith("# AGENTS.md")
