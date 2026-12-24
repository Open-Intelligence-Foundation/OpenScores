/* OpenScores agent interface. Plain JS, no dependencies.

   Gives software agents working in a browser a way to query the leaderboard
   without scraping the table:

     window.OpenScores    search(), project(), categories(), open(), index()
     WebMCP tools         the same operations, registered where the browser
                          exposes modelContext.registerTool

   Everything reads the static JSON API under /api/. Instructions for agents
   are at /agents.md. */
(function () {
  "use strict";

  var script = document.currentScript;
  var ROOT = script && script.src ? new URL(".", script.src).href : new URL("/", location.href).href;
  var SORT_KEYS = ["overall", "maturity", "health", "popularity", "sustainability", "risk", "stars", "stars_90d", "overall_change_7d"];
  var indexPromise = null;

  function getJSON(path) {
    return fetch(ROOT + path).then(function (r) {
      if (r.status === 404) throw new Error("Not found: " + path);
      if (!r.ok) throw new Error(path + " returned HTTP " + r.status);
      return r.json();
    });
  }

  // The compact list of every project; fetched once per page.
  function index() {
    if (!indexPromise) indexPromise = getJSON("api/index.json").catch(function (err) { indexPromise = null; throw err; });
    return indexPromise;
  }

  // "owner/name", a github.com URL or mixed case -> the lower-case path form.
  function slug(repository) {
    var m = /^\s*(?:https?:\/\/(?:www\.)?github\.com\/)?([A-Za-z0-9._-]+)\/([A-Za-z0-9._-]+?)(?:\.git)?\/?\s*$/.exec(String(repository == null ? "" : repository));
    if (!m) throw new Error('Expected a repository as "owner/name", got ' + JSON.stringify(repository));
    return m[1].toLowerCase() + "/" + m[2].toLowerCase();
  }

  function project(repository) {
    var s;
    try { s = slug(repository); } catch (err) { return Promise.reject(err); }
    return getJSON("api/projects/" + s.split("/").map(encodeURIComponent).join("/") + ".json").catch(function (err) {
      if (/^Not found/.test(err.message)) throw new Error(s + " is not on the OpenScores leaderboard. It may still be in the catalog (data/catalog.json).");
      throw err;
    });
  }

  function lower(v) { return String(v == null ? "" : v).toLowerCase(); }
  function num(v) { var n = Number(v); return v === null || v === undefined || v === "" || isNaN(n) ? null : n; }

  function search(opts) {
    opts = opts || {};
    return index().then(function (data) {
      var terms = lower(opts.query).split(/\s+/).filter(Boolean);
      var category = lower(opts.category), language = lower(opts.language), license = lower(opts.license);
      var minOverall = num(opts.min_overall), maxRisk = num(opts.max_risk);
      var sort = SORT_KEYS.indexOf(opts.sort) >= 0 ? opts.sort : "overall";
      var asc = opts.order ? lower(opts.order) === "asc" : sort === "risk";   // risk: lower is better
      var limit = Math.max(1, Math.min(100, Math.floor(num(opts.limit) || 10)));
      var hits = data.projects.filter(function (p) {
        if (category && lower(p.category) !== category) return false;
        if (language && lower(p.language) !== language) return false;
        if (license && lower(p.license) !== license) return false;
        if (minOverall !== null && p.overall < minOverall) return false;
        if (maxRisk !== null && p.risk > maxRisk) return false;
        if (!terms.length) return true;
        var hay = lower([p.full_name, p.description, p.category, p.language, (p.topics || []).join(" ")].join(" "));
        return terms.every(function (t) { return hay.indexOf(t) >= 0; });
      });
      hits.sort(function (a, b) {
        var x = a[sort], y = b[sort];
        if (x === null || x === undefined) return 1;
        if (y === null || y === undefined) return -1;
        return (asc ? x - y : y - x) || a.rank - b.rank;
      });
      return {
        generated_at: data.generated_at, attribution: data.attribution, license: data.license,
        score_direction: "0-100; higher is better for every score except risk, where lower is better",
        total_matches: hits.length, returned: Math.min(limit, hits.length), sorted_by: sort + (asc ? " ascending" : " descending"),
        projects: hits.slice(0, limit)
      };
    });
  }

  function categories() {
    return index().then(function (data) {
      var counts = {};
      data.projects.forEach(function (p) { counts[p.category] = (counts[p.category] || 0) + 1; });
      return {
        generated_at: data.generated_at, project_count: data.project_count,
        categories: Object.keys(counts).sort().map(function (c) { return { category: c, projects: counts[c] }; })
      };
    });
  }

  // Show a project's panel to the person looking at the page.
  function open(repository) {
    var s;
    try { s = slug(repository); } catch (err) { return Promise.reject(err); }
    return index().then(function (data) {
      var hit = null;
      for (var i = 0; i < data.projects.length; i++) if (lower(data.projects[i].full_name) === s) { hit = data.projects[i]; break; }
      if (!hit) throw new Error(s + " is not on the OpenScores leaderboard.");
      var url = ROOT + "#" + encodeURIComponent(hit.full_name);
      if (document.getElementById("board")) location.hash = encodeURIComponent(hit.full_name);
      else location.href = url;
      return { opened: hit.full_name, url: url, page: hit.page };
    });
  }

  window.OpenScores = {
    version: 1, root: ROOT, instructions: ROOT + "agents.md", openapi: ROOT + "api/openapi.json",
    index: index, search: search, project: project, categories: categories, open: open
  };

  // ---- WebMCP: the same operations as tools, where the browser supports it.
  var modelContext = (document.modelContext && document.modelContext.registerTool && document.modelContext) ||
    (navigator.modelContext && navigator.modelContext.registerTool && navigator.modelContext) || null;
  if (!modelContext) return;

  function asText(promise) { return promise.then(function (value) { return JSON.stringify(value); }); }
  var repositoryInput = {
    type: "object",
    properties: { repository: { type: "string", description: 'GitHub repository as "owner/name", for example "vllm-project/vllm". Case does not matter.' } },
    required: ["repository"]
  };
  var tools = [
    {
      name: "openscores_search_projects",
      description: "Search and rank the open source AI projects on the OpenScores leaderboard. Returns rank, the six White Scores (0-100; higher is better except risk, where lower is better), stars, category, language, licence and links. Quote generated_at with any score.",
      inputSchema: {
        type: "object",
        properties: {
          query: { type: "string", description: "Words to match in the name, description, topics, category or language. All words must match." },
          category: { type: "string", description: "Exact category name, as returned by openscores_list_categories." },
          language: { type: "string", description: 'Primary language, for example "Python" or "Rust".' },
          license: { type: "string", description: 'SPDX identifier, for example "Apache-2.0" or "MIT".' },
          min_overall: { type: "number", description: "Lowest overall White Score to include, 0-100." },
          max_risk: { type: "number", description: "Highest risk score to include, 0-100. Lower risk is better." },
          sort: { type: "string", enum: SORT_KEYS, description: "Field to sort by. Default overall. Risk sorts ascending unless order is given." },
          order: { type: "string", enum: ["asc", "desc"] },
          limit: { type: "integer", minimum: 1, maximum: 100, description: "Projects to return. Default 10." }
        }
      },
      annotations: { readOnlyHint: true, untrustedContentHint: true },
      execute: function (input) { return asText(search(input)); }
    },
    {
      name: "openscores_get_project",
      description: "Get one project's full OpenScores record: the six White Scores, every score component, raw GitHub metrics, 7-day change and daily score history.",
      inputSchema: repositoryInput,
      annotations: { readOnlyHint: true, untrustedContentHint: true },
      execute: function (input) { return asText(project((input || {}).repository)); }
    },
    {
      name: "openscores_list_categories",
      description: "List the OpenScores categories with the number of projects in each.",
      inputSchema: { type: "object", properties: {} },
      annotations: { readOnlyHint: true },
      execute: function () { return asText(categories()); }
    },
    {
      name: "openscores_open_project",
      description: "Show a project's score breakdown to the person viewing the page by opening its panel on the leaderboard. Navigates the page.",
      inputSchema: repositoryInput,
      execute: function (input) { return asText(open((input || {}).repository)); }
    }
  ];
  tools.forEach(function (tool) {
    try {
      var registered = modelContext.registerTool(tool);
      if (registered && typeof registered.catch === "function") registered.catch(function () { /* already registered or refused */ });
    } catch (err) { /* an unsupported shape must never break the page */ }
  });
})();
