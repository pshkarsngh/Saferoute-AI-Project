"""SafeRoute AI — stdlib HTTP API server.

Implements the TRD §11 endpoints without third-party web frameworks (FastAPI is
not installed and installing it is gated by Rule 19). Uses http.server + sqlite3
from the standard library so the API runs with zero new dependencies.

Endpoints:
    GET  /api/health
    GET  /api/config          (non-secret provider/capability summary)
    POST /api/geocode         (place name -> coordinates; keyless Nominatim)
    POST /api/routes
    POST /api/analyze
    GET  /api/analyze/{id}
    GET  /api/analysis/{id}/hazards
    GET  /api/analysis/{id}/comparison
    GET  /api/analysis/{id}/explanation
    POST /api/facilities
    GET  /                    (serves the frontend/)

The server also statically serves the workspace `frontend/` directory so the UI
and API run from a single process (real-life single-command startup).
"""

from __future__ import annotations

import json
import math
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from src.api.bootstrap import build_geocoder, build_pipeline
from src.api.pipeline import SafetyAnalysisPipeline
from src.api.store import AnalysisStore
from src.config import Settings, load_settings
from src.geocoding.interfaces import GeocodingProvider
from src.routing.schemas import Coordinate

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent.parent

#: Deployment hardening (audit F-12): reject oversized request bodies before
#: buffering them into memory. The largest legitimate payload is a facilities
#: request carrying a few route polylines, well below 1 MiB.
MAX_REQUEST_BYTES = 1_048_576

#: Applied to every response. These are safe for the single-origin local demo
#: and for a reverse-proxied deployment; they do not change any safety logic.
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}


class CoordinateValidationError(ValueError):
    """A supplied coordinate is malformed or outside the valid WGS-84 range."""

    def __init__(self, message: str, detail: str = ""):
        super().__init__(message)
        self.message = message
        self.detail = detail


def _parse_coord(value: Any, field_name: str = "coordinate") -> Optional[Coordinate]:
    """Strictly parse a WGS-84 coordinate.

    Returns ``None`` only when no coordinate value was supplied. A supplied but
    malformed or out-of-range value raises :class:`CoordinateValidationError` so
    the API can return HTTP 400 instead of silently substituting a default.
    """
    if value is None:
        return None

    if isinstance(value, dict):
        if "latitude" not in value or "longitude" not in value:
            raise CoordinateValidationError(
                f"'{field_name}' must contain both 'latitude' and 'longitude'.",
                f"received keys: {sorted(str(k) for k in value.keys())}",
            )
        raw_lat, raw_lon = value.get("latitude"), value.get("longitude")
        kind = "object"
    elif isinstance(value, (list, tuple)):
        if len(value) != 2:
            raise CoordinateValidationError(
                f"'{field_name}' must be a [latitude, longitude] pair.",
                f"received {len(value)} value(s)",
            )
        raw_lat, raw_lon = value[0], value[1]
        kind = "pair"
    else:
        raise CoordinateValidationError(
            f"'{field_name}' must be an object with latitude/longitude or a "
            "[latitude, longitude] pair.",
            f"received {type(value).__name__}",
        )

    try:
        lat = float(raw_lat)
        lon = float(raw_lon)
    except (TypeError, ValueError):
        raise CoordinateValidationError(
            f"'{field_name}' latitude and longitude must be numbers.",
            f"received latitude={raw_lat!r}, longitude={raw_lon!r}",
        ) from None

    if not math.isfinite(lat) or not math.isfinite(lon):
        raise CoordinateValidationError(
            f"'{field_name}' latitude and longitude must be finite numbers.",
            f"received latitude={lat!r}, longitude={lon!r}",
        )
    if lat < -90.0 or lat > 90.0:
        raise CoordinateValidationError(
            f"'{field_name}' latitude must be between -90 and 90 degrees.",
            f"received latitude={lat}",
        )
    if lon < -180.0 or lon > 180.0:
        raise CoordinateValidationError(
            f"'{field_name}' longitude must be between -180 and 180 degrees.",
            f"received longitude={lon}",
        )
    return Coordinate(latitude=lat, longitude=lon)


def _error(code: str, message: str, detail: str = "") -> Dict[str, Any]:
    return {"status": "failed", "error": {"code": code, "message": message, "detail": detail}}


class SafeRouteAPI:
    """Request router holding the pipeline, geocoder and persistence store."""

    def __init__(
        self,
        pipeline: Optional[SafetyAnalysisPipeline] = None,
        store: Optional[AnalysisStore] = None,
        settings: Optional[Settings] = None,
        geocoder: Optional[GeocodingProvider] = None,
    ):
        self.settings = settings or load_settings()
        self.pipeline = pipeline or build_pipeline(self.settings)
        self.store = store or AnalysisStore()
        self.geocoder = geocoder if geocoder is not None else build_geocoder(self.settings)
        # PHASE_47: the address the server is actually bound to. `settings.port`
        # is the configured default and may be overridden on the command line,
        # so reporting only the setting would misstate the live endpoint.
        self.effective_host: Optional[str] = None
        self.effective_port: Optional[int] = None
        self.detector_warmup_ms: Optional[float] = None
        # PHASE_47: persist the resolved checkpoint identity so every stored
        # analysis can be joined back to the artifact (hash/status/path) that
        # produced it. This is provenance only and never changes a score.
        try:
            self.store.register_model_version(self.pipeline.model_identity.to_dict())
        except Exception:  # noqa: BLE001 - provenance must never block startup
            pass

    # ------------------------------------------------------------------ #
    def health(self) -> Tuple[int, Dict[str, Any]]:
        identity = self.pipeline.model_identity
        return 200, {
            "status": "ok",
            "model_version": self.pipeline.model_version,
            "model_status": self.pipeline.model_status,
            "detection_validated": self.pipeline.detection_validated,
            "detector_warmup_ms": getattr(self, "detector_warmup_ms", None),
            "model_identity": identity.to_dict(),
            "config_hash": self.pipeline.config_hash,
            "effective_bind": {
                "host": self.effective_host or self.settings.host,
                "port": self.effective_port or self.settings.port,
            },
            "llm_fallback_count": int(
                getattr(self.pipeline.explainer, "fallback_count", 0)
            ),
            "providers": {
                "routing": getattr(self.pipeline.routing, "provider_name", "unknown"),
                "imagery": getattr(self.pipeline.imagery, "provider_name", "unknown"),
                "facilities": getattr(self.pipeline.facilities.provider, "provider_name", "unknown"),
                "geocoding": getattr(self.geocoder, "provider_name", None) if self.geocoder else None,
                "llm": "ollama" if getattr(self.pipeline.explainer, "enabled", False) else "fallback",
            },
            "capabilities": {
                "geocoding": bool(self.settings.geocoding_enabled and self.geocoder),
                "live_imagery": getattr(self.pipeline.imagery, "provider_name", "") == "mapillary",
                "live_llm": bool(getattr(self.pipeline.explainer, "enabled", False)),
            },
        }

    def config(self) -> Tuple[int, Dict[str, Any]]:
        identity = self.pipeline.model_identity
        return 200, {
            "status": "ok",
            "model_version": self.pipeline.model_version,
            "model_status": self.pipeline.model_status,
            "detection_validated": self.pipeline.detection_validated,
            "detector_warmup_ms": getattr(self, "detector_warmup_ms", None),
            "model_identity": identity.to_dict(),
            # Configured defaults (may be overridden by the launcher).
            "settings": self.settings.to_safe_dict(),
            # The endpoint the process is actually serving on.
            "effective_bind": {
                "host": self.effective_host or self.settings.host,
                "port": self.effective_port or self.settings.port,
            },
        }

    def runtime_config_js(self) -> str:
        """Return same-origin/overridable browser configuration as JavaScript.

        The default is an empty ``apiBaseUrl``, which makes the built frontend
        use relative URLs on whatever host/port serves it. This is what makes
        the documented ``--port`` option work without rebuilding the bundle.
        """
        identity = self.pipeline.model_identity
        config = {
            "apiBaseUrl": self.settings.api_base_url or "",
            "geocodingEnabled": bool(self.settings.geocoding_enabled and self.geocoder),
            "modelStatus": self.pipeline.model_status,
            "modelVersion": self.pipeline.model_version,
            "detectionValidated": bool(self.pipeline.detection_validated),
            "modelStatusDetail": identity.detail,
        }
        payload = json.dumps(config, ensure_ascii=True)
        return (
            f"window.SAFEROUTE_CONFIG={payload};"
            "window.SAFEROUTE_API_BASE_URL=window.SAFEROUTE_CONFIG.apiBaseUrl;"
        )

    # ------------------------------------------------------------------ #
    def _geocode_coordinate(self, query: str) -> Tuple[Optional[Coordinate], Optional[str]]:
        """Resolve a place name through the live geocoder, or report why not."""
        if self.geocoder is None:
            return None, f"Could not resolve '{query}': no geocoding provider is configured."
        try:
            result = self.geocoder.geocode(query, limit=1)
        except Exception as exc:  # noqa: BLE001 - a provider failure is reported, never hidden
            return None, f"Could not resolve '{query}': {exc}"
        if result.status.value == "ok" and result.candidates:
            best = result.candidates[0]
            return Coordinate(best.latitude, best.longitude), None
        return None, f"Could not resolve '{query}': {result.error_message or result.status.value}"

    def _resolve_location(
        self,
        payload: Dict[str, Any],
        coord_key: str,
        query_key: str,
        required: bool = True,
        prefer_live_geocode: bool = False,
    ) -> Tuple[Optional[Coordinate], Optional[Dict[str, str]], str]:
        """Resolve a location from coordinates or a place-name query.

        Returns ``(coordinate, error, source)``. ``error`` is a structured
        ``{code, message, detail}`` record. ``source`` records WHICH input the
        point came from ("geocoder" or "coordinates") so the response can
        disclose it instead of silently swapping one for the other (Rule 9).

        A supplied coordinate is validated strictly. It is never silently
        replaced by a default location or by a geocoder result when malformed.
        When ``prefer_live_geocode`` is set and a place-name query is present,
        the live geocoder's own point for that name wins over a valid supplied
        coordinate, so the routing provider is asked about the real place.
        """
        raw = payload.get(coord_key)
        query = payload.get(query_key)
        if query is None and isinstance(raw, str):
            query = raw

        coord: Optional[Coordinate] = None
        if raw is not None and not isinstance(raw, str):
            try:
                coord = _parse_coord(raw, coord_key)
            except CoordinateValidationError as exc:
                return None, {
                    "code": "invalid_coordinates",
                    "message": exc.message,
                    "detail": exc.detail,
                }, ""

        if (
            prefer_live_geocode
            and query
            and self.settings.geocoding_enabled
            and self.geocoder is not None
        ):
            resolved, _err = self._geocode_coordinate(str(query))
            if resolved is not None:
                return resolved, None, "geocoder"

        if coord is not None:
            return coord, None, "coordinates"

        if query:
            if not self.settings.geocoding_enabled or self.geocoder is None:
                return None, {
                    "code": "geocoding_disabled",
                    "message": "Geocoding is disabled on this server; supply {latitude, longitude}.",
                    "detail": "",
                }, ""
            resolved, err = self._geocode_coordinate(str(query))
            if resolved is not None:
                return resolved, None, "geocoder"
            return None, {
                "code": "geocoding_failed",
                "message": err or f"Could not resolve '{query}'.",
                "detail": "",
            }, ""

        if required:
            return None, {
                "code": "missing_location",
                "message": (
                    f"'{coord_key}' is required: supply {{latitude, longitude}} "
                    f"or a place name ({query_key})."
                ),
                "detail": "No coordinates and no place-name query were supplied.",
            }, ""
        return None, None, ""

    def geocode(self, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        query = payload.get("query") or payload.get("q")
        if not query:
            return 400, _error("invalid_request", "Provide 'query' with a place name.", "")
        if not self.settings.geocoding_enabled or self.geocoder is None:
            return 503, _error("geocoding_disabled", "Geocoding is disabled on this server.", "")
        try:
            limit = int(payload.get("limit", 5))
        except (TypeError, ValueError):
            limit = 5
        limit = max(1, min(10, limit))
        try:
            result = self.geocoder.geocode(str(query), limit=limit)
        except Exception as exc:  # noqa: BLE001 - a provider failure is reported, never hidden
            return 502, _error(
                "geocoding_failed",
                "Geocoding provider failed; no coordinates were inferred.",
                str(exc)[:500],
            )
        code = 200 if result.status.value in ("ok", "no_results") else 502
        return code, result.to_dict()

    def routes(self, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        prefer = bool(payload.get("resolve_place_names"))
        origin, err, origin_source = self._resolve_location(
            payload, "origin", "origin_query", required=True, prefer_live_geocode=prefer)
        if err or origin is None:
            err = err or {
                "code": "missing_location",
                "message": "'origin' is required.",
                "detail": "",
            }
            return 400, _error(err["code"], err["message"], err.get("detail", ""))
        destination, err, destination_source = self._resolve_location(
            payload, "destination", "destination_query", required=True, prefer_live_geocode=prefer)
        if err or destination is None:
            err = err or {
                "code": "missing_location",
                "message": "'destination' is required.",
                "detail": "No geocoding provider resolved the destination.",
            }
            return 400, _error(err["code"], err["message"], err.get("detail", ""))
        result = self.pipeline.resolve_routes(origin, destination)
        result["origin_resolution"] = origin_source
        result["destination_resolution"] = destination_source
        return 200, result

    def analyze(self, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        prefer = bool(payload.get("resolve_place_names"))
        origin, err, origin_source = self._resolve_location(
            payload, "origin", "origin_query", required=True, prefer_live_geocode=prefer)
        if err or origin is None:
            err = err or {
                "code": "missing_location",
                "message": "'origin' is required.",
                "detail": "",
            }
            return 400, _error(err["code"], err["message"], err.get("detail", ""))
        destination, err, destination_source = self._resolve_location(
            payload, "destination", "destination_query", required=True, prefer_live_geocode=prefer)
        if err or destination is None:
            err = err or {
                "code": "missing_location",
                "message": "'destination' is required.",
                "detail": "No geocoding provider resolved the destination.",
            }
            return 400, _error(err["code"], err["message"], err.get("detail", ""))
        record = self.pipeline.analyze(origin, destination)
        record["destination_query"] = payload.get("destination_query")
        record["origin_query"] = payload.get("origin_query")
        # Disclose WHICH input the routed points came from, so a geocoded
        # place is never presented as if the supplied coordinate was used
        # (Rule 9).
        record["origin_resolution"] = origin_source
        record["destination_resolution"] = destination_source
        self.store.save_analysis(record)
        return 200, record

    # ------------------------------------------------------------------ #
    def _load(self, analysis_id: str):
        return self.store.get_analysis(analysis_id)

    def get_analysis(self, analysis_id: str):
        rec = self._load(analysis_id)
        if rec is None:
            return 404, _error("not_found", f"Analysis '{analysis_id}' not found.")
        return 200, rec

    def hazards(self, analysis_id: str):
        rec = self._load(analysis_id)
        if rec is None:
            return 404, _error("not_found", f"Analysis '{analysis_id}' not found.")
        hazards = []
        for r in rec.get("routes", []):
            for h in r.get("hazards", []):
                hazards.append({"route_id": r["route_id"], **h})
        return 200, {"analysis_id": analysis_id, "hazards_count": len(hazards), "hazards": hazards}

    def comparison(self, analysis_id: str):
        rec = self._load(analysis_id)
        if rec is None:
            return 404, _error("not_found", f"Analysis '{analysis_id}' not found.")
        return 200, {"analysis_id": analysis_id, "status": rec.get("status"),
                     "comparison": rec.get("comparison"), "recommendation": rec.get("recommendation")}

    def explanation(self, analysis_id: str):
        rec = self._load(analysis_id)
        if rec is None:
            return 404, _error("not_found", f"Analysis '{analysis_id}' not found.")
        return 200, rec.get("explanation", {})

    def facilities(self, payload: Dict[str, Any]):
        """Nearby facilities — CONTEXT ONLY (Rule 11).

        Three request shapes are supported:

        * ``{"location": {...}}`` (or a place name) — a circle around one point.
        * ``{"route": {"polylines": [[[lon, lat], ...], ...]}}`` — the corridor
          around one or more route geometries, which is what the SafeRoute UI
          uses so the browser never has to query OpenStreetMap itself.

        The response always carries the provider's honest status. A provider
        failure is never rewritten into "no hospitals exist" (Rule 20).

        PHASE_32 adds a third shape:

        * ``{"routes": [{"route_id": "...", "polylines": [...]}, ...]}`` — one
          facility result PER ROUTE. Each result is measured against that
          route's own geometry, so alternative routes do not share one corridor
          list. The OpenStreetMap query is still a single shared request.
        """
        routes = payload.get("routes")
        if isinstance(routes, list):
            radius = self._optional_float(payload.get("radius_m"))
            cats = payload.get("categories")
            include_road_access = payload.get("include_road_access", True)
            if not isinstance(include_road_access, bool):
                include_road_access = True
            return 200, self.pipeline.facilities.get_facilities_for_routes(
                routes,
                radius,
                cats,
                include_road_access=include_road_access,
                routing_provider=self.pipeline.routing,
            )

        route = payload.get("route")
        if isinstance(route, dict):
            polylines = route.get("polylines")
            radius = self._optional_float(payload.get("radius_m"))
            cats = payload.get("categories")
            include_road_access = payload.get("include_road_access", True)
            if not isinstance(include_road_access, bool):
                include_road_access = True
            result = self.pipeline.facilities.get_facilities_near_route(
                polylines,
                radius,
                cats,
                include_road_access=include_road_access,
                routing_provider=self.pipeline.routing,
            )
            return 200, result.to_dict()

        loc, err, _source = self._resolve_location(
            payload, "location", "location_query", required=False)
        if err is None and loc is None:
            loc, err, _source = self._resolve_location(
                payload, "destination", "destination_query", required=True)
        if err or loc is None:
            err = err or {
                "code": "missing_location",
                "message": "location must be {latitude, longitude} or a place name.",
                "detail": "",
            }
            return 400, _error(err["code"], err["message"], err.get("detail", ""))
        radius = self._optional_float(payload.get("radius_m"))
        cats = payload.get("categories")
        result = self.pipeline.facilities.get_nearby_facilities(loc.latitude, loc.longitude, radius, cats)
        return 200, result.to_dict()

    @staticmethod
    def _optional_float(value: Any) -> Optional[float]:
        """Parse an optional numeric field; an unusable value falls back to the default."""
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None


class _Handler(BaseHTTPRequestHandler):
    api: Optional[SafeRouteAPI] = None
    static_dir: Path = WORKSPACE_ROOT / "frontend"

    def log_message(self, *args):  # keep logs quiet & secret-free
        return

    def _send(self, code: int, obj: Dict[str, Any]):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        for name, value in _SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_js(self, body_text: str):
        body = body_text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/javascript; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        for name, value in _SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> Dict[str, Any]:
        n = int(self.headers.get("Content-Length", 0) or 0)
        if n <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    def _serve_static(self, path: str) -> bool:
        """Serve a file from the frontend directory. Returns True if handled."""
        rel = path.lstrip("/")
        if rel == "" or rel == "/":
            rel = "index.html"
        candidate = (self.static_dir / rel).resolve()
        try:
            candidate.relative_to(self.static_dir.resolve())
        except ValueError:
            return False  # path traversal attempt
        if not candidate.is_file():
            return False
        ctype, _ = mimetypes.guess_type(str(candidate))
        body = candidate.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Access-Control-Allow-Origin", "*")
        for name, value in _SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return True

    def _serve_spa_index(self) -> bool:
        """Serve the SPA index.html for client-side routes. Returns True if handled."""
        if not self.static_dir:
            return False
        candidate = (self.static_dir / "index.html").resolve()
        try:
            candidate.relative_to(self.static_dir.resolve())
        except ValueError:
            return False  # path traversal attempt
        if not candidate.is_file():
            return False
        ctype, _ = mimetypes.guess_type(str(candidate))
        body = candidate.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype or "text/html")
        self.send_header("Access-Control-Allow-Origin", "*")
        for name, value in _SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return True

    def do_OPTIONS(self):
        self._send(204, {})

    def do_GET(self):
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        parts = [p for p in path.split("/") if p]
        if not path.startswith("/api"):
            if path == "/runtime-config.js":
                self._send_js(self.api.runtime_config_js())
                return
            if self.static_dir and self._serve_static(path):
                return
            # SPA fallback for client-side routes (history API refresh/direct nav)
            if self.static_dir and self._serve_spa_index():
                return
            self._send(404, _error("not_found", f"Unknown path '{path}'."))
            return
        try:
            if path == "/api/health":
                code, obj = self.api.health()
            elif path == "/api/config":
                code, obj = self.api.config()
            elif len(parts) == 3 and parts[1] == "analyze":
                code, obj = self.api.get_analysis(parts[2])
            elif len(parts) == 4 and parts[1] == "analysis":
                sub = parts[3]
                if sub == "hazards":
                    code, obj = self.api.hazards(parts[2])
                elif sub == "comparison":
                    code, obj = self.api.comparison(parts[2])
                elif sub == "explanation":
                    code, obj = self.api.explanation(parts[2])
                else:
                    code, obj = 404, _error("not_found", f"Unknown path '{path}'.")
            else:
                code, obj = 404, _error("not_found", f"Unknown path '{path}'.")
        except Exception as e:
            code, obj = 500, _error("internal_error", "Unhandled server error.", f"{type(e).__name__}: {e}")
        self._send(code, obj)

    def do_POST(self):
        path = self.path.split("?", 1)[0].rstrip("/")
        try:
            length = int(self.headers.get("Content-Length", 0) or 0)
        except (TypeError, ValueError):
            length = -1
        if length < 0:
            self._send(400, _error("invalid_request", "Invalid Content-Length header.", ""))
            return
        if length > MAX_REQUEST_BYTES:
            # Do not read the body: reject before buffering it into memory.
            self._send(
                413,
                _error(
                    "payload_too_large",
                    f"Request body exceeds the {MAX_REQUEST_BYTES} byte limit.",
                    f"received Content-Length={length}",
                ),
            )
            return
        payload = self._read_json()
        try:
            if path == "/api/routes":
                code, obj = self.api.routes(payload)
            elif path == "/api/analyze":
                code, obj = self.api.analyze(payload)
            elif path == "/api/geocode":
                code, obj = self.api.geocode(payload)
            elif path == "/api/facilities":
                code, obj = self.api.facilities(payload)
            else:
                code, obj = 404, _error("not_found", f"Unknown path '{path}'.")
        except Exception as e:
            code, obj = 500, _error("internal_error", "Unhandled server error.", f"{type(e).__name__}: {e}")
        self._send(code, obj)


def create_server(host: str = "127.0.0.1", port: int = 8000, api: SafeRouteAPI = None,
                  static_dir: Optional[Path] = None) -> ThreadingHTTPServer:
    created_here = api is None
    api = api or SafeRouteAPI()
    if created_here:
        # Move the one-time CUDA/YOLO initialisation out of the first user
        # request. Tests inject fakes and intentionally skip this.
        try:
            api.detector_warmup_ms = api.pipeline.warmup_detector()
            print(f"[warmup] detector ready in {api.detector_warmup_ms} ms", flush=True)
        except Exception as exc:  # noqa: BLE001 - startup evidence must stay truthful
            api.detector_warmup_ms = None
            print(f"[warmup] FAILED: {type(exc).__name__}: {exc}", flush=True)
    else:
        api.detector_warmup_ms = None
    _Handler.api = api
    if static_dir is not None:
        _Handler.static_dir = Path(static_dir)
    elif api is not None:
        from src.config.env import WORKSPACE_ROOT as _WS
        _Handler.static_dir = (_WS / api.settings.static_dir)
    server = ThreadingHTTPServer((host, port), _Handler)
    # Record the actual bound address (port 0 becomes an ephemeral port).
    api.effective_host = host
    api.effective_port = server.server_address[1]
    return server


def main():
    settings = load_settings()
    host = settings.host
    port = settings.port
    server = create_server(host, port)
    print(f"SafeRoute AI API + UI listening on http://{host}:{port}")
    print(f"  routing={settings.routing_provider} imagery={settings.imagery_source} "
          f"facilities={settings.facilities_provider} geocoding={settings.geocoding_provider} "
          f"llm={'on' if settings.llm_enabled else 'off'} mapillary_token={'yes' if settings.mapillary_token else 'no'}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
