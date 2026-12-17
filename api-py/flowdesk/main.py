"""FastAPI-Einstiegspunkt für FlowDesk (Python-Backend, Port 8000 inkl. /mock/v1-Brücke & SSE-Streaming)."""
from __future__ import annotations

import hmac
import json
from pathlib import Path
from typing import Any

from fastapi import Cookie, FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import betrieb, db, harness, llm, mcp_server, rag, sla, support, team, triage, webhooks, zugang

app = FastAPI(title="FlowDesk API (Python)", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Mcp-Session-Id"],
)

CONN = db.verbinden()
if CONN.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='anfragen'").fetchone()[0] == 0:
    CONN.close()
    CONN = db.reset_datenbank()
rag._sichere_azure_vektor_tabelle(CONN)

RATE_LIMITER = betrieb.SlidingWindowRateLimiter()


def _externen_zugriff_absichern(request: Request) -> None:
    erlaubt, hinweis = betrieb.externer_llm_zugriff_erlaubt(
        CONN,
        host=request.headers.get("host", ""),
        forwarded_host=request.headers.get("x-forwarded-host", ""),
        session_token=request.cookies.get("flowdesk_session"),
        secret_header=request.headers.get("x-flowdesk-secret"),
    )
    if not erlaubt:
        raise HTTPException(status_code=401, detail=hinweis)


@app.get("/health")
def health() -> dict[str, Any]:
    cfg = llm.einstellungen()
    return {"status": "ok", "backend": "python", "modell": cfg.model, "provider": cfg.provider}


@app.get("/bereit")
def bereit(response: Response) -> dict[str, Any]:
    code, body = betrieb.readiness_pruefen(CONN)
    response.status_code = code
    return body


# --- Ein-Port-Brücke für das lokale Mock-LLM (Tag 04 / Tag 05 / Tag 07 über Port 8000) ---
@app.get("/mock/health")
@app.get("/mock/v1/health")
def mock_health_proxy() -> Response:
    code, raw, headers = betrieb.mock_proxy_weiterleiten("GET", "/health")
    return Response(content=raw, status_code=code, media_type=headers.get("Content-Type", "application/json"))


@app.post("/mock/v1/chat/completions")
async def mock_chat_proxy(request: Request) -> Response:
    body = await request.body()
    code, raw, headers = betrieb.mock_proxy_weiterleiten("POST", "/v1/chat/completions", body, dict(request.headers))
    resp_headers = {"Retry-After": headers["Retry-After"]} if "Retry-After" in headers else None
    return Response(
        content=raw,
        status_code=code,
        media_type=headers.get("Content-Type", "application/json"),
        headers=resp_headers,
    )


@app.post("/mock/v1/embeddings")
async def mock_embeddings_proxy(request: Request) -> Response:
    body = await request.body()
    code, raw, headers = betrieb.mock_proxy_weiterleiten("POST", "/v1/embeddings", body, dict(request.headers))
    return Response(content=raw, status_code=code, media_type=headers.get("Content-Type", "application/json"))


@app.get("/api/uebersicht")
def uebersicht() -> dict[str, Any]:
    return sla.uebersicht_berechnen(CONN)


@app.get("/api/status")
def status() -> dict[str, Any]:
    return sla.system_status_pruefen(CONN)


@app.get("/api/anfragen")
def anfragen_liste(flowdesk_session: str | None = Cookie(default=None)) -> list[dict[str, Any]]:
    user = zugang.sitzung_pruefen(CONN, flowdesk_session)
    if user:
        return zugang.anfragen_fuer_benutzer(CONN, user)
    return [dict(r) for r in CONN.execute("SELECT * FROM anfragen ORDER BY erstellt_am DESC").fetchall()]


@app.post("/api/anfragen/{anfrage_id}/sla-bewerten")
def sla_bewerten_route(anfrage_id: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    b = body or {}
    try:
        return sla.sla_bewerten(
            CONN,
            anfrage_id,
            geschaetzte_kosten_eur=float(b.get("geschaetzte_kosten_eur", 0.0)),
            ausserhalb_geschaeftszeit=bool(b.get("ausserhalb_geschaeftszeit", False)),
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/webhooks/stoerung")
async def webhook_stoerung(
    request: Request,
    response: Response,
    x_flowdesk_secret: str | None = Header(default=None),
    x_flowdesk_signature: str | None = Header(default=None),
    x_idempotency_key: str | None = Header(default=None),
) -> dict[str, Any]:
    raw = await request.body()
    try:
        payload = json.loads(raw.decode("utf-8"))
        code, body = webhooks.stoerung_webhook_verarbeiten(
            CONN,
            payload,
            secret_header=x_flowdesk_secret,
            signature_header=x_flowdesk_signature,
            raw_body=raw,
            idempotency_key=x_idempotency_key,
        )
        response.status_code = code
        return body
    except webhooks.WebhookAuthFehler as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except (webhooks.WebhookValidierungsFehler, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/anfragen/{anfrage_id}/triage")
def triage_route(anfrage_id: str, request: Request) -> dict[str, Any]:
    _externen_zugriff_absichern(request)
    row = CONN.execute("SELECT * FROM anfragen WHERE id = ?", (anfrage_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Anfrage nicht gefunden")
    clean = betrieb.pii_maskieren(row["text"])["bereinigt"]
    return triage.anfrage_triagieren(row["betreff"], clean)


@app.post("/api/wissen/fragen")
def wissen_route(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _externen_zugriff_absichern(request)
    frage = str(body.get("frage", "")).strip()
    if not frage:
        raise HTTPException(status_code=422, detail="Feld 'frage' darf nicht leer sein")
    return rag.wissen_beantworten(CONN, frage)


@app.post("/api/wissen/import", status_code=201)
def wissen_import_route(
    body: dict[str, Any],
    x_flowdesk_secret: str | None = Header(default=None),
) -> dict[str, Any]:
    expected = webhooks.webhook_secret()
    if not expected or not hmac.compare_digest((x_flowdesk_secret or "").strip(), expected):
        db.audit_schreiben(CONN, "extern_import", "wissen_import", "api/wissen/import", "abgelehnt_401")
        raise HTTPException(status_code=401, detail="Ungültiges X-Flowdesk-Secret für Wissens-Import")
    docs: Any = body["dokumente"] if "dokumente" in body else [body]
    try:
        return rag.wissen_dokumente_importieren(CONN, docs)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/vektor/import", status_code=201)
def vektor_import_route(
    body: dict[str, Any],
    x_flowdesk_secret: str | None = Header(default=None),
) -> dict[str, Any]:
    expected = webhooks.webhook_secret()
    if not expected or not hmac.compare_digest((x_flowdesk_secret or "").strip(), expected):
        db.audit_schreiben(CONN, "extern_import", "vektor_import", "api/vektor/import", "abgelehnt_401")
        raise HTTPException(status_code=401, detail="Ungültiges X-Flowdesk-Secret für Vektor-Import")
    raw_clear = body.get("clear", True)
    clear = False if (raw_clear is False or str(raw_clear).strip().lower() in {"false", "0", "nein"}) else bool(raw_clear)
    eintraege: Any = body.get("eintraege")
    try:
        return rag.vektor_chunks_importieren(CONN, eintraege, clear=clear)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/vektor/suche")
def vektor_suche_route(body: dict[str, Any]) -> dict[str, Any]:
    frage = str(body.get("frage") or "").strip()
    embedding: Any = body.get("embedding")
    top_k: Any = body.get("top_k", 4)
    raw_hybrid = body.get("hybrid", True)
    hybrid = False if (raw_hybrid is False or str(raw_hybrid).strip().lower() in {"false", "0", "nein"}) else bool(raw_hybrid)
    min_score: Any = body.get("min_score", 0.15)
    try:
        return rag.vektor_chunks_suchen(
            CONN,
            frage=frage,
            embedding=embedding,
            top_k=top_k,
            hybrid=hybrid,
            min_score=min_score,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/vektor/status")
def vektor_status_route() -> dict[str, Any]:
    return rag.vektor_chunks_status(CONN)


@app.post("/api/anfragen/{anfrage_id}/agent")
def agent_route(anfrage_id: str, request: Request) -> dict[str, Any]:
    _externen_zugriff_absichern(request)
    try:
        return harness.service_agent_ausfuehren(CONN, anfrage_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/anfragen/{anfrage_id}/team")
def team_route(anfrage_id: str, request: Request) -> dict[str, Any]:
    _externen_zugriff_absichern(request)
    try:
        return team.team_bearbeiten(CONN, anfrage_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/freigaben")
def freigaben_liste() -> list[dict[str, Any]]:
    return [dict(r) for r in CONN.execute("SELECT * FROM freigaben ORDER BY erstellt_am DESC").fetchall()]


@app.post("/api/freigaben/{freigabe_id}/entscheiden")
def freigabe_entscheiden(freigabe_id: str, body: dict[str, Any], flowdesk_session: str | None = Cookie(default=None)) -> dict[str, Any]:
    user = zugang.sitzung_pruefen(CONN, flowdesk_session)
    try:
        return support.freigabe_entscheiden_ausfuehren(CONN, freigabe_id, body, user=user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/chat")
def chat_stream(request: Request, body: dict[str, Any]) -> StreamingResponse:
    _externen_zugriff_absichern(request)
    client_ip = request.client.host if request.client else "lokal"
    if not RATE_LIMITER.erlauben(client_ip):
        raise HTTPException(status_code=429, detail="Zu viele Anfragen pro Minute – bitte kurz warten.")
    nachrichten = body.get("nachrichten") or []
    stream = rag.wissen_chat_stream(
        CONN,
        nachrichten,
        pii_filter=lambda txt: betrieb.pii_maskieren(txt)["bereinigt"],
    )
    return StreamingResponse(stream, media_type="text/event-stream")


@app.post("/api/auth/login")
def login(body: dict[str, Any], response: Response) -> dict[str, Any]:
    res = zugang.anmelden(CONN, str(body.get("email", "")), str(body.get("passwort", "")))
    if not res:
        raise HTTPException(status_code=401, detail="Ungültige Zugangsdaten")
    response.set_cookie("flowdesk_session", res["token"], httponly=True, path="/", samesite="lax")
    return res["benutzer"]


@app.get("/api/auth/me")
def me(flowdesk_session: str | None = Cookie(default=None)) -> dict[str, Any]:
    user = zugang.sitzung_pruefen(CONN, flowdesk_session)
    if not user:
        raise HTTPException(status_code=401, detail="Nicht angemeldet")
    return user


@app.post("/api/auth/logout")
def logout(response: Response, flowdesk_session: str | None = Cookie(default=None)) -> dict[str, str]:
    if flowdesk_session:
        zugang.abmelden(CONN, flowdesk_session)
    response.delete_cookie("flowdesk_session", path="/")
    return {"status": "abgemeldet"}


@app.get("/api/compliance/audit-export")
def audit_export(flowdesk_session: str | None = Cookie(default=None)) -> dict[str, Any]:
    user = zugang.sitzung_pruefen(CONN, flowdesk_session)
    if not user:
        raise HTTPException(status_code=401, detail="Anmeldung erforderlich")
    try:
        return betrieb.compliance_audit_export(CONN, user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


# --- Customer-Support-Agent-Werkzeuge & Embedded-Chat-Proxy (Tag 07 / Woche 2) ---
@app.get("/api/support/kunden")
@app.get("/api/kunden")
def support_kunden_route(suche: str = "") -> dict[str, Any]:
    return support.kunden_suchen(CONN, suche=suche)


@app.get("/api/support/ersatzteile")
@app.get("/api/ersatzteile")
def support_ersatzteile_route(suche: str = "") -> dict[str, Any]:
    return support.ersatzteile_suchen(CONN, suche=suche)


@app.get("/api/support/tickets")
def support_tickets_route(kunde_id: str = "", suche: str = "", status: str = "") -> dict[str, Any]:
    return support.tickets_suchen(CONN, kunde_id=kunde_id, suche=suche, status=status)


@app.post("/api/support/ticket-anlegen", status_code=201)
def support_ticket_anlegen_route(body: dict[str, Any]) -> dict[str, Any]:
    try:
        return support.ticket_anlegen(CONN, body)
    except KeyError as exc:
        detail = exc.args[0] if exc.args else str(exc)
        raise HTTPException(status_code=404, detail=detail) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/support/ticket-notiz")
def support_ticket_notiz_route(body: dict[str, Any]) -> dict[str, Any]:
    try:
        return support.ticket_notiz_hinzufuegen(CONN, body)
    except KeyError as exc:
        detail = exc.args[0] if exc.args else str(exc)
        raise HTTPException(status_code=404, detail=detail) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/support/freigabe-anfordern", status_code=201)
def support_freigabe_anfordern_route(body: dict[str, Any]) -> dict[str, Any]:
    try:
        return support.freigabe_anfordern(CONN, body)
    except KeyError as exc:
        detail = exc.args[0] if exc.args else str(exc)
        raise HTTPException(status_code=404, detail=detail) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# --- Tag 08: Modulare Repo-Skills & Deterministisches Hook-/Governance-Audit-Log ---
@app.get("/api/support/skills")
def support_skills_liste_route(suche: str = "", log: bool = False) -> dict[str, Any]:
    return support.skills_abrufen(CONN, suche=suche, log=log)


@app.post("/api/support/skills", status_code=201)
def support_skill_speichern_route(body: dict[str, Any]) -> dict[str, Any]:
    try:
        return support.skill_speichern(CONN, body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/support/audit-log")
def support_audit_log_route(limit: int = 60, suche: str = "") -> dict[str, Any]:
    return support.audit_log_abrufen(CONN, limit=limit, suche=suche)


@app.post("/api/support/audit-event", status_code=201)
def support_audit_event_route(body: dict[str, Any]) -> dict[str, Any]:
    try:
        return support.audit_event_schreiben(CONN, body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/n8n-chat-proxy")
def n8n_chat_proxy_route(body: dict[str, Any]) -> JSONResponse:
    code, payload = support.n8n_chat_weiterleiten(body)
    return JSONResponse(status_code=code, content=payload)


# --- Tag 09 / Tag 10: Eingebauter Streamable-HTTP-MCP-Server auf Port 8000 (/mcp/lesen, /mcp/aktionen, /mcp) ---
def _mcp_http_antwort(code: int, resp_body: Any) -> Response:
    if resp_body is None:
        return Response(status_code=code)
    return JSONResponse(status_code=code, content=resp_body)


@app.get("/mcp/status")
def mcp_status_route() -> dict[str, Any]:
    return mcp_server.mcp_status_uebersicht()


@app.post("/mcp/lesen")
@app.post("/mcp/lesen/", include_in_schema=False)
async def mcp_lesen_post_route(request: Request) -> Response:
    code, resp_body = mcp_server.streamable_http_verarbeiten(CONN, await request.body(), modus="lesen")
    return _mcp_http_antwort(code, resp_body)


@app.post("/mcp/aktionen")
@app.post("/mcp/aktionen/", include_in_schema=False)
async def mcp_aktionen_post_route(request: Request) -> Response:
    code, resp_body = mcp_server.streamable_http_verarbeiten(CONN, await request.body(), modus="aktionen")
    return _mcp_http_antwort(code, resp_body)


@app.post("/mcp")
@app.post("/mcp/", include_in_schema=False)
async def mcp_alle_post_route(request: Request) -> Response:
    code, resp_body = mcp_server.streamable_http_verarbeiten(CONN, await request.body(), modus="alle")
    return _mcp_http_antwort(code, resp_body)


@app.get("/mcp/lesen")
@app.get("/mcp/lesen/", include_in_schema=False)
@app.get("/mcp/aktionen")
@app.get("/mcp/aktionen/", include_in_schema=False)
@app.get("/mcp")
@app.get("/mcp/", include_in_schema=False)
def mcp_get_nicht_unterstuetzt() -> JSONResponse:
    return JSONResponse(
        status_code=405,
        headers={"Allow": "POST, DELETE, OPTIONS"},
        content={
            "jsonrpc": "2.0",
            "id": None,
            "error": {
                "code": -32000,
                "message": (
                    "Stateless Streamable-HTTP-MCP-Endpunkt (kein GET-SSE-Stream). "
                    "Sende JSON-RPC-Anfragen per HTTP POST; Status-Übersicht unter GET /mcp/status."
                ),
            },
        },
    )


@app.delete("/mcp/lesen")
@app.delete("/mcp/lesen/", include_in_schema=False)
@app.delete("/mcp/aktionen")
@app.delete("/mcp/aktionen/", include_in_schema=False)
@app.delete("/mcp")
@app.delete("/mcp/", include_in_schema=False)
def mcp_session_beenden() -> Response:
    return Response(status_code=204)


# Ausgeliefertes Frontend im Staging-Container (Tag 13)
WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"
if WEB_DIST.exists():
    app.mount("/", StaticFiles(directory=str(WEB_DIST), html=True), name="web")
