/* SafeRoute AI — show the REAL elapsed time of an analysis.
 *
 * This is read-only instrumentation: it wraps window.fetch, observes responses
 * from POST /api/analyze, and displays the backend's own timings_ms values.
 * It never inserts a delay and never turns a cached/instant response into a
 * claimed computation time.
 */
(function () {
  "use strict";

  if (window.__saferouteTimingHooked || typeof window.fetch !== "function") return;
  window.__saferouteTimingHooked = true;
  var nativeFetch = window.fetch;

  function fmt(ms) {
    var value = Number(ms);
    return Number.isFinite(value) ? Math.round(value) + " ms" : "n/a";
  }

  function show(timings) {
    var box = document.getElementById("saferoute-timing");
    if (!box) {
      box = document.createElement("div");
      box.id = "saferoute-timing";
      box.setAttribute("role", "status");
      box.style.cssText = [
        "position:fixed", "right:12px", "bottom:12px", "z-index:2147483646",
        "max-width:420px", "padding:8px 12px", "border-radius:6px",
        "background:rgba(17,24,39,0.92)", "color:#fff",
        "font:12px/1.5 system-ui,sans-serif", "box-shadow:0 2px 10px rgba(0,0,0,.35)",
      ].join(";");
      (document.body || document.documentElement).appendChild(box);
    }
    var stages = [
      ["routing", timings.routing_ms],
      ["imagery", timings.imagery_ms],
      ["detection", timings.detection_ms],
      ["risk", timings.risk_scoring_ms],
      ["explanation", timings.explanation_ms],
    ].filter(function (pair) { return Number.isFinite(Number(pair[1])); })
      .map(function (pair) { return pair[0] + " " + fmt(pair[1]); });
    box.textContent = "Analysis took " + fmt(timings.total_ms) +
      (stages.length ? " (" + stages.join(" · ") + ")" : "");
  }

  window.fetch = function (input, init) {
    var url = typeof input === "string" ? input : ((input && input.url) || "");
    var method = ((init && init.method) || (input && input.method) || "GET").toUpperCase();
    var isAnalyze = /\/api\/analyze(?:[?/]|$)/.test(url) && method === "POST";
    return nativeFetch.apply(this, arguments).then(function (response) {
      if (isAnalyze && response.ok && typeof response.clone === "function") {
        response.clone().json().then(function (payload) {
          if (payload && payload.timings_ms && Number.isFinite(Number(payload.timings_ms.total_ms))) {
            show(payload.timings_ms);
          }
        }).catch(function () { /* A non-JSON response is not our concern. */ });
      }
      return response;
    });
  };
})();
