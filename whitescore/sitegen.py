"""Static output built from the leaderboard for crawlers and agents.

The leaderboard page renders in the browser from one large JSON file, which
search engines index poorly and agents should not have to download to answer
a question about one project.  After every run this module writes, into the
site directory:

* ``sitemap.xml``
* ``projects/index.html``                    every project, as plain links
* ``projects/<owner>/<name>/index.html``     one readable page per project
* ``api/index.json``                         a compact list of every project
* ``api/projects/<owner>/<name>.json``       the full record of one project

Paths are lower-cased (GitHub names are case-insensitive, static hosts are
not).  Everything here is derived from the leaderboard and the score history;
nothing reaches the network.
"""
from __future__ import annotations

import argparse
import html
import json
import logging
import shutil
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import quote

from . import config

log = logging.getLogger("whitescore.sitegen")

ROOT = Path(__file__).resolve().parent.parent
SITE_DIR = ROOT / "site"

SCORE_KEYS = ["maturity", "health", "popularity", "sustainability", "risk"]
LABELS = {"overall": "Overall", "maturity": "Maturity", "health": "Health", "popularity": "Popularity",
          "sustainability": "Sustainability", "risk": "Risk"}
MEANINGS = {
    "maturity": "structural readiness and governance",
    "health": "current activity and responsiveness",
    "popularity": "adoption and community traction",
    "sustainability": "long-term viability",
    "risk": "dependency and abandonment risk; lower is better",
}
COMPONENT_LABELS = {
    "maturity": {"age": "Project age", "releases": "Release discipline", "documentation": "Documentation",
                 "governance": "Governance files", "ci_tests": "CI & tests", "maintainers": "Maintainer base",
                 "versioning": "Versioning", "compatibility": "Backward compatibility"},
    "health": {"commit_activity": "Commit activity", "issue_response": "Issue responsiveness",
               "pr_response": "PR responsiveness", "issue_closure": "Issue closure rate", "pr_merge": "PR merge rate",
               "backlog": "Backlog pressure", "contributor_diversity": "Contributor diversity",
               "release_freshness": "Release freshness", "ci_reliability": "CI reliability"},
    "popularity": {"stars": "Stars", "star_growth": "Star growth (90d)", "forks": "Forks",
                   "fork_growth": "Fork growth (90d)", "watchers": "Watchers", "contributors": "Contributor reach",
                   "external_engagement": "External engagement"},
    "sustainability": {"maintainers": "Active maintainers", "maintainer_diversity": "Maintainer diversity",
                       "retention": "Contributor retention", "sponsorship": "Sponsorship / funding",
                       "org_backing": "Organization backing", "governance": "Governance",
                       "release_consistency": "Release consistency", "workload": "Maintainer workload"},
    "risk": {"bus_factor": "Bus factor", "concentration": "Maintainer concentration",
             "commit_staleness": "Commit staleness", "release_staleness": "Release staleness",
             "security": "No security policy", "stale_issues": "Stale issue ratio",
             "ownership": "Individual ownership", "archived": "Archived"},
}
METRIC_ROWS = [
    ("stars", "Stars", "int"), ("stars_90d", "New stars (90 days)", "int"), ("forks", "Forks", "int"),
    ("forks_90d", "New forks (90 days)", "int"), ("watchers", "Watchers", "int"),
    ("contributors_total", "Contributors (all time)", "int"),
    ("active_contributors_90d", "Active contributors (90 days)", "int"),
    ("active_maintainers_180d", "Active maintainers (180 days)", "int"), ("bus_factor", "Bus factor", "int"),
    ("commits_90d", "Commits (90 days)", "int"), ("days_since_commit", "Days since last commit", "days"),
    ("releases_12m", "Releases (12 months)", "int"), ("days_since_release", "Days since last release", "days"),
    ("open_issues", "Open issues", "int"), ("median_issue_response_hours", "Median issue first response", "hours"),
    ("median_pr_response_hours", "Median PR first response", "hours"),
    ("ci_success_rate", "CI success rate (90 days)", "pct"),
    ("contributor_retention", "Contributor retention", "pct"), ("age_months", "Age (months)", "int"),
]
# The single-letter keys of a history point, spelled out for readers of the API.
HISTORY_KEYS = {"d": "date (UTC)", "o": "overall", "m": "maturity", "h": "health", "p": "popularity", "r": "risk",
                "s": "sustainability", "stars": "GitHub stars"}


# ------------------------------------------------------------------ paths
def slug(full_name: str) -> str:
    """owner/name as it appears in generated paths: lower-cased."""
    owner, _, name = full_name.partition("/")
    return "%s/%s" % (owner.lower(), name.lower())


def page_path(full_name: str) -> str:
    return "projects/%s/" % quote(slug(full_name))


def json_path(full_name: str) -> str:
    return "api/projects/%s.json" % quote(slug(full_name))


def _safe(full_name: str) -> bool:
    """A name that maps to a path inside the site directory and nowhere else."""
    owner, sep, name = full_name.partition("/")
    return bool(sep) and all(p and p not in (".", "..") and "/" not in p and "\\" not in p and "\0" not in p
                             for p in (owner, name))


# ------------------------------------------------------------------ helpers
def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def band_class(key: str, value: float) -> str:
    if key == "risk":
        return "strong" if value < 25 else "fair" if value < 50 else "weak" if value < 75 else "concern"
    return "strong" if value >= 70 else "fair" if value >= 50 else "weak" if value >= 25 else "concern"


def overall_band(value: float) -> str:
    return "Strong" if value >= 70 else "Adequate" if value >= 50 else "Weak" if value >= 25 else "Concern"


def fmt_int(value) -> str:
    return "{:,}".format(int(round(value)))


def fmt_metric(value, kind: str) -> str:
    if value is None:
        return "n/a"
    if kind == "pct":
        return "%d%%" % round(float(value) * 100)
    if kind == "days":
        return "%s d" % fmt_int(value)
    if kind == "hours":
        hours = float(value)
        return "%.1f h" % hours if hours < 48 else "%.1f d" % (hours / 24.0)
    return fmt_int(value)


def clip(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def json_ld(data: dict) -> str:
    """JSON for a <script type="application/ld+json"> block.  Repository text
    is untrusted, so the characters that could end the block or open a comment
    are written as JSON escapes."""
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def web_url(value) -> Optional[str]:
    """``value`` if it is an http(s) URL, else None."""
    value = (value or "").strip()
    return value if value.startswith(("https://", "http://")) else None


def dispute_url(full_name: str) -> str:
    return "%s/issues/new?template=score-dispute.yml&title=%s&repository=%s" % (
        config.REPO_URL, quote("Dispute: " + full_name, safe=""), quote(full_name, safe=""))


# ------------------------------------------------------------------ JSON API
def index_entry(p: dict) -> dict:
    s, m = p["scores"], p.get("metrics") or {}
    delta = p.get("delta_7d") or {}
    return {
        "full_name": p["full_name"], "rank": p.get("rank"),
        "overall": s["overall"], "maturity": s["maturity"], "health": s["health"], "popularity": s["popularity"],
        "sustainability": s["sustainability"], "risk": s["risk"],
        "overall_change_7d": delta.get("overall"),
        "stars": m.get("stars"), "stars_90d": m.get("stars_90d"),
        "category": p.get("category"), "language": p.get("language"), "license": p.get("license"),
        "topics": (p.get("topics") or [])[:5],
        "description": clip(p.get("description") or "", 160),
        "repository": p.get("url"),
        "page": "%s/%s" % (config.SITE_URL, page_path(p["full_name"])),
        "json": "%s/%s" % (config.SITE_URL, json_path(p["full_name"])),
    }


def common_meta(board: dict) -> dict:
    return {
        "generated_at": board.get("generated_at"),
        "license": board.get("license") or config.DATA_LICENSE,
        "license_url": board.get("license_url") or config.DATA_LICENSE_URL,
        "attribution": board.get("attribution") or config.DATA_ATTRIBUTION,
        "methodology": config.SITE_URL + "/methodology.html",
        "instructions": config.SITE_URL + "/agents.md",
    }


def build_index(board: dict, projects: List[dict]) -> dict:
    out = {"schema": "openscores.index/1"}
    out.update(common_meta(board))
    out.update({
        "project_count": len(projects),
        "window_days": board.get("window_days"),
        "score_range": "0-100",
        "score_direction": {"overall": "higher is better", "maturity": "higher is better",
                            "health": "higher is better", "popularity": "higher is better",
                            "sustainability": "higher is better", "risk": "lower is better"},
        "weights": board.get("weights"),
        "categories": board.get("categories") or sorted({p.get("category") for p in projects if p.get("category")}),
        "projects": [index_entry(p) for p in projects],
    })
    return out


def build_project_json(board: dict, p: dict, series: Optional[list]) -> dict:
    out = {"schema": "openscores.project/1"}
    out.update(common_meta(board))
    out.update({
        "project_count": board.get("project_count"),
        "links": {
            "page": "%s/%s" % (config.SITE_URL, page_path(p["full_name"])),
            "json": "%s/%s" % (config.SITE_URL, json_path(p["full_name"])),
            "interactive": "%s/#%s" % (config.SITE_URL, quote(p["full_name"], safe="")),
            "repository": p.get("url"),
            "dispute": dispute_url(p["full_name"]),
        },
        "project": p,
        "history_keys": HISTORY_KEYS,
        "history": series or [],
    })
    return out


# ------------------------------------------------------------------ HTML
def head(title: str, description: str, canonical: str, root: str, extra: str = "") -> str:
    image = config.SITE_URL + "/og.png"
    return """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <meta name="description" content="{description}">
  <link rel="canonical" href="{canonical}">
  <meta name="robots" content="index, follow, max-image-preview:large">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="OpenScores">
  <meta property="og:title" content="{title}">
  <meta property="og:description" content="{description}">
  <meta property="og:url" content="{canonical}">
  <meta property="og:image" content="{image}">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{title}">
  <meta name="twitter:description" content="{description}">
  <meta name="twitter:image" content="{image}">
  <meta name="theme-color" content="#2a78d6">
  <link rel="icon" href="{root}favicon.svg" type="image/svg+xml">
  <link rel="icon" href="{root}favicon.ico" sizes="32x32">
  <link rel="apple-touch-icon" href="{root}apple-touch-icon.png">
  <link rel="alternate" type="text/markdown" href="{root}agents.md" title="Instructions for AI agents">
  <link rel="stylesheet" href="{root}styles.css">
{extra}  <script>try {{ var t = localStorage.getItem("theme"); if (t) document.documentElement.setAttribute("data-theme", t); }} catch (e) {{}}</script>
</head>
""".format(title=esc(title), description=esc(description), canonical=esc(canonical), image=esc(image),
           root=root, extra=extra)


def topbar(root: str) -> str:
    return """<body>
  <div class="wrap">
    <header class="topbar">
      <div class="brand">
        <div class="mark" aria-hidden="true">W</div>
        <div><p class="site-name"><a href="{root}">OpenScores</a></p><p>White Score leaderboard for open source AI projects on GitHub · run by the <a href="https://openintelligence.foundation" target="_blank" rel="noopener">Open Intelligence Foundation</a></p></div>
      </div>
      <nav class="nav">
        <a href="{root}">Leaderboard</a>
        <a href="{root}catalog.html">Catalog</a>
        <a href="{root}methodology.html">Methodology</a>
        <a href="{root}agents.html">API &amp; agents</a>
      </nav>
    </header>
""".format(root=root)


def footer(board: dict, root: str) -> str:
    licence = (board.get("license") or config.DATA_LICENSE).replace("CC-BY-4.0", "CC BY 4.0")
    return """    <p class="foot">Last refreshed {when} UTC · <a href="{root}methodology.html">How scores are computed</a> · data <a href="{lic_url}" rel="license noopener" target="_blank">{lic}</a> · <a href="{root}agents.html">API &amp; agents</a> · OpenScores is run by the <a href="https://openintelligence.foundation" target="_blank" rel="noopener">Open Intelligence Foundation</a></p>
  </div>
  <script src="{root}agent-tools.js" defer></script>
</body>
</html>
""".format(when=esc((board.get("generated_at") or "").replace("T", " ").replace("Z", "")), root=root,
           lic_url=esc(board.get("license_url") or config.DATA_LICENSE_URL), lic=esc(licence))


def meter(key: str, value: float) -> str:
    return '<div class="meter b-%s"><i style="width:%d%%"></i></div>' % (band_class(key, value),
                                                                         max(0, min(100, round(value))))


def component_section(board: dict, p: dict, key: str) -> str:
    comps = ((p["scores"].get("components") or {}).get(key)) or {}
    weights = ((board.get("weights") or {}).get(key)) or {}
    rows = []
    for name in (list(weights) or list(comps)):
        if name not in comps:
            continue
        value = float(comps[name])
        weight = ("×%.2f" % weights[name]) if name in weights else ""
        rows.append('<div class="row"><span class="k">%s</span>%s<span class="w">%s</span><span class="v">%d</span></div>'
                    % (esc(COMPONENT_LABELS[key].get(name, name)), meter(key, value), weight, round(value)))
    if not rows:
        return ""
    return ('<details class="section" open><summary><span>%s components</span><span class="sum">%.1f · %s</span></summary>'
            '<div class="comp">%s</div></details>'
            % (LABELS[key], p["scores"][key], esc((p.get("bands") or {}).get(key, "")), "".join(rows)))


def project_page(board: dict, p: dict) -> str:
    root = "../../../"
    full_name, s, m = p["full_name"], p["scores"], p.get("metrics") or {}
    total = board.get("project_count") or len(board.get("projects") or [])
    canonical = "%s/%s" % (config.SITE_URL, page_path(full_name))
    title = "%s · White Score %.1f · OpenScores" % (full_name, s["overall"])
    summary = ("%s has an overall White Score of %.1f, rank %s of %s open source AI projects on OpenScores: "
               "maturity %.0f, health %.0f, popularity %.0f, sustainability %.0f, risk %.0f."
               % (full_name, s["overall"], p.get("rank"), fmt_int(total), s["maturity"], s["health"],
                  s["popularity"], s["sustainability"], s["risk"]))
    description = clip(summary + " " + (p.get("description") or ""), 300)

    ld = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "SoftwareSourceCode", "@id": canonical + "#project", "name": p.get("name"),
             "description": p.get("description") or None, "codeRepository": p.get("url"),
             "url": web_url(p.get("homepage")) or p.get("url"), "programmingLanguage": p.get("language"),
             "license": ("https://spdx.org/licenses/%s.html" % p["license"]) if p.get("license") else None,
             "keywords": ", ".join(p.get("topics") or []) or None, "image": web_url(p.get("image")),
             "author": {"@type": "Organization" if p.get("image_source") == "org" else "Person",
                        "name": p.get("owner"), "url": "https://github.com/%s" % p.get("owner")}},
            {"@type": "WebPage", "@id": canonical, "url": canonical, "name": title, "description": description,
             "dateModified": board.get("generated_at"), "about": {"@id": canonical + "#project"},
             "isPartOf": {"@type": "WebSite", "name": "OpenScores", "url": config.SITE_URL + "/"},
             "mainEntity": {
                 "@type": "Dataset", "name": "White Scores for %s" % full_name, "description": summary,
                 "license": board.get("license_url") or config.DATA_LICENSE_URL,
                 "creator": {"@type": "Organization", "name": "Open Intelligence Foundation",
                             "url": "https://openintelligence.foundation"},
                 "dateModified": board.get("generated_at"),
                 "distribution": {"@type": "DataDownload", "encodingFormat": "application/json",
                                  "contentUrl": "%s/%s" % (config.SITE_URL, json_path(full_name))},
                 "variableMeasured": [{"@type": "PropertyValue", "name": "%s White Score" % LABELS[k],
                                       "value": s[k], "minValue": 0, "maxValue": 100}
                                      for k in ["overall"] + SCORE_KEYS]}},
            {"@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "OpenScores", "item": config.SITE_URL + "/"},
                {"@type": "ListItem", "position": 2, "name": "Projects", "item": config.SITE_URL + "/projects/"},
                {"@type": "ListItem", "position": 3, "name": full_name, "item": canonical}]},
        ],
    }
    for node in ld["@graph"]:
        for k in [k for k, v in node.items() if v is None]:
            del node[k]
    extra = ('  <link rel="alternate" type="application/json" href="%s%s" title="This project as JSON">\n'
             '  <script type="application/ld+json">%s</script>\n' % (root, json_path(full_name), json_ld(ld)))

    image = p.get("image") or ""
    logo = ""
    if image.startswith(("https://", "http://", "data:image/")):
        cls = "src-" + (p.get("image_source") or "repo")
        logo = ('<img class="logo drawer-logo %s" src="%s" alt="" width="56" height="56" loading="lazy" '
                'referrerpolicy="no-referrer" onerror="this.remove()">' % (esc(cls), esc(image)))
    cards = "".join(
        '<div class="card" title="%s"><div class="label">%s</div><div class="value">%d</div>%s<div class="band">%s</div></div>'
        % (esc(LABELS[k] + ": " + MEANINGS[k]), LABELS[k], round(s[k]), meter(k, s[k]),
           esc((p.get("bands") or {}).get(k, ""))) for k in SCORE_KEYS)
    delta = (p.get("delta_7d") or {}).get("overall")
    change = "" if delta is None else " · %s%.1f over 7 days" % ("+" if delta >= 0 else "−", abs(delta))
    metric_rows = "".join("<tr><td>%s</td><td>%s%s</td></tr>" % (
        label, fmt_metric(m.get(key), kind),
        ' <span class="flag">est.</span>' if m.get(key + "_estimated") else "")
        for key, label, kind in METRIC_ROWS if key in m)
    meta = ["<span>#%s of %s</span>" % (p.get("rank"), fmt_int(total)), "<span>%s</span>" % esc(p.get("category"))]
    if p.get("language"):
        meta.append("<span>%s</span>" % esc(p["language"]))
    if p.get("license"):
        meta.append("<span>%s</span>" % esc(p["license"]))
    meta.append('<a href="%s" rel="noopener">GitHub ↗</a>' % esc(p.get("url")))
    if web_url(p.get("homepage")):
        meta.append('<a href="%s" rel="noopener nofollow">Website ↗</a>' % esc(web_url(p["homepage"])))
    topics = "".join('<span class="chip">%s</span>' % esc(t) for t in (p.get("topics") or [])[:12])

    body = """    <main class="project-page">
      <nav class="crumbs" aria-label="Breadcrumb"><a href="{root}">Leaderboard</a> › <a href="{root}projects/">Projects</a> › {full_name}</nav>
      <div class="drawer-head">{logo}<div><h1>{name} <small>{owner}</small></h1>
      <p class="desc">{desc}</p></div></div>
      <div class="meta">{meta}</div>
      <p class="lede">{summary}</p>
      <div class="cards"><div class="card overall"><div><div class="label">Overall White Score</div><div class="value">{overall:.1f}</div>
      {overall_meter}<div class="band">{overall_band}{change} · maturity, health, popularity 0.25 each · sustainability 0.15 · low risk 0.10</div></div><div></div></div>{cards}</div>
      <p class="actions"><a class="btn" href="{root}#{hash}">Open in the interactive leaderboard</a> <a class="btn" href="{root}{json}">This project as JSON</a> <a class="btn" href="{dispute}" rel="noopener nofollow">Dispute this score ↗</a></p>
      {sections}
      <details class="section" open><summary><span>Raw metrics</span><span class="sum">collected {collected}</span></summary><div class="comp"><table class="metrics">{metric_rows}</table></div></details>
      <p class="topics">{topics}</p>
      <p class="flag">Scores run from 0 to 100. Higher is better for every score except risk, where lower is better. They are computed from public GitHub data by the rules on the <a href="{root}methodology.html">methodology page</a> and are not an endorsement or a security audit.</p>
    </main>
""".format(root=root, full_name=esc(full_name), logo=logo, name=esc(p.get("name")), owner=esc(p.get("owner")),
           desc=esc(p.get("description") or ""), meta="".join(meta), summary=esc(summary), overall=s["overall"],
           overall_meter=meter("overall", s["overall"]), overall_band=overall_band(s["overall"]), change=change,
           cards=cards, hash=esc(quote(full_name, safe="")), json=json_path(full_name),
           dispute=esc(dispute_url(full_name)),
           sections="".join(component_section(board, p, k) for k in SCORE_KEYS),
           collected=esc((m.get("collected_at") or "")[:10]), metric_rows=metric_rows, topics=topics)
    return head(title, description, canonical, root, extra) + topbar(root) + body + footer(board, root)


def directory_page(board: dict, projects: List[dict]) -> str:
    root = "../"
    canonical = config.SITE_URL + "/projects/"
    title = "All %s open source AI projects by White Score · OpenScores" % fmt_int(len(projects))
    description = ("Every open source AI project tracked by OpenScores, ranked by overall White Score, with a page "
                   "for each: maturity, health, popularity, sustainability and risk.")
    ld = {"@context": "https://schema.org", "@type": "CollectionPage", "name": title, "url": canonical,
          "description": description, "dateModified": board.get("generated_at"),
          "isPartOf": {"@type": "WebSite", "name": "OpenScores", "url": config.SITE_URL + "/"}}
    rows = "".join(
        '<tr><td class="rank">%s</td><td><a href="%s%s">%s</a></td><td class="num">%.1f</td><td>%s</td></tr>'
        % (p.get("rank"), root, page_path(p["full_name"]), esc(p["full_name"]), p["scores"]["overall"],
           esc(p.get("category"))) for p in projects)
    body = """    <main class="project-page">
      <nav class="crumbs" aria-label="Breadcrumb"><a href="{root}">Leaderboard</a> › Projects</nav>
      <h1>All projects</h1>
      <p class="lede">{count} open source AI projects on GitHub, ranked by overall White Score. Each links to a page with the full breakdown. For filtering, sorting and score history, use the <a href="{root}">interactive leaderboard</a>; for machine-readable data, see <a href="{root}agents.html">API &amp; agents</a>.</p>
      <div class="table-wrap"><table class="directory"><thead><tr><th class="num">#</th><th>Project</th><th class="num">White Score</th><th>Category</th></tr></thead><tbody>{rows}</tbody></table></div>
    </main>
""".format(root=root, count=fmt_int(len(projects)), rows=rows)
    extra = '  <script type="application/ld+json">%s</script>\n' % json_ld(ld)
    return head(title, description, canonical, root, extra) + topbar(root) + body + footer(board, root)


# ------------------------------------------------------------------ sitemap
STATIC_PAGES = [("", True), ("projects/", True), ("catalog.html", True), ("methodology.html", False),
                ("agents.html", False)]


def sitemap(board: dict, projects: List[dict]) -> str:
    day = (board.get("generated_at") or "")[:10]
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for path, dated in STATIC_PAGES:
        lastmod = "<lastmod>%s</lastmod>" % day if dated and day else ""
        lines.append("  <url><loc>%s/%s</loc>%s</url>" % (config.SITE_URL, path, lastmod))
    for p in projects:
        lastmod = "<lastmod>%s</lastmod>" % day if day else ""
        lines.append("  <url><loc>%s/%s</loc>%s</url>" % (config.SITE_URL, esc(page_path(p["full_name"])), lastmod))
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ build
def build(board: dict, history: Optional[Dict[str, list]] = None, site_dir: Optional[Path] = None) -> Dict[str, int]:
    """Write every generated file for ``board`` under ``site_dir``."""
    site_dir = Path(site_dir or SITE_DIR)
    history = history or {}
    projects = [p for p in (board.get("projects") or []) if _safe(p.get("full_name") or "")]
    skipped = len(board.get("projects") or []) - len(projects)
    if skipped:
        log.warning("%d projects have names that cannot be used as paths and get no page", skipped)

    # Projects that left the board must not keep a page: rebuild both trees.
    for stale in (site_dir / "projects", site_dir / "api" / "projects"):
        if stale.is_dir():
            shutil.rmtree(stale)
    (site_dir / "api" / "projects").mkdir(parents=True, exist_ok=True)
    (site_dir / "projects").mkdir(parents=True, exist_ok=True)

    (site_dir / "api" / "index.json").write_text(
        json.dumps(build_index(board, projects), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for p in projects:
        owner, name = slug(p["full_name"]).split("/", 1)
        api_dir = site_dir / "api" / "projects" / owner
        api_dir.mkdir(parents=True, exist_ok=True)
        (api_dir / (name + ".json")).write_text(
            json.dumps(build_project_json(board, p, history.get(p["full_name"])), ensure_ascii=False,
                       separators=(",", ":")), encoding="utf-8")
        page_dir = site_dir / "projects" / owner / name
        page_dir.mkdir(parents=True, exist_ok=True)
        (page_dir / "index.html").write_text(project_page(board, p), encoding="utf-8")
    (site_dir / "projects" / "index.html").write_text(directory_page(board, projects), encoding="utf-8")
    (site_dir / "sitemap.xml").write_text(sitemap(board, projects), encoding="utf-8")
    log.info("wrote %d project pages, the JSON API and sitemap.xml under %s", len(projects), site_dir)
    return {"projects": len(projects), "skipped": skipped}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Rebuild the static project pages, JSON API and sitemap "
                                                 "from site/data/leaderboard.json.")
    parser.add_argument("--site", default=str(SITE_DIR), help="site directory (default: %(default)s)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    site_dir = Path(args.site)
    board_path = site_dir / "data" / "leaderboard.json"
    if not board_path.exists():
        log.error("%s does not exist; run the collector first", board_path)
        return 1
    board = json.loads(board_path.read_text(encoding="utf-8"))
    history_path = site_dir / "data" / "history.json"
    history = json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else {}
    build(board, history, site_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
