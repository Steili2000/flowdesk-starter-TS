"""Tag 07, Tag 09 & Tag 10: FlowDesk MCP-Server (Model Context Protocol, JSON-RPC 2.0 über stdio & Streamable HTTP).

Ein standardisierter Werkzeug-Server für vier Clients:
1. deinen eigenen FlowDesk-Agenten,
2. deinen Coding-Assistenten im Codespace (.vscode/mcp.json / Claude Code / OpenAI Codex),
3. das Live Multi-CLI-Labor im Split-Cockpit (/mcp/lesen, /mcp/freigabe, /mcp/aktionen),
4. n8n MCP Client Tool (Streamable HTTP über Port 8000) oder den MCP Inspector.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from typing import Any

from . import db, llm, rag, support, triage

PROTOCOL_VERSION = "2025-03-26"
SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = ("2025-06-18", "2025-03-26", "2024-11-05")

FLOWDESK_URL_PROP: dict[str, str] = {
    "type": "string",
    "description": (
        "Die im Kontext genannte aktive FlowDesk-Backend-URL ohne Schrägstrich am Ende "
        "(optional, z. B. https://xyz-8000.app.github.dev oder http://localhost:8000)"
    ),
}

_ANNOTATIONS_NUR_LESEN: dict[str, bool] = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

_ANNOTATIONS_LOKALE_GOVERNANCE_AKTION: dict[str, bool] = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": False,
    "openWorldHint": False,
}

# --- Klassisches Tag-07-Profil (modus="classic", 100 % abwärtskompatibel für stdio & Kurstests) ---
MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "vertrag_abfragen",
        "description": "Liest SLA-Klasse, Status, Anlagentyp und Ablaufdatum eines Nordwerk-Vertrags (nur Lesen).",
        "inputSchema": {
            "type": "object",
            "properties": {"nummer": {"type": "string", "description": "Vertragsnummer, z. B. VTR-2026-041"}},
            "required": ["nummer"],
        },
    },
    {
        "name": "wissen_suchen",
        "description": "Durchsucht die interne Nordwerk-Wissensbasis nach Störungscodes, SLAs, Wartung und Sicherheitsregeln.",
        "inputSchema": {
            "type": "object",
            "properties": {"frage": {"type": "string", "description": "Suchfrage oder Fehlercode (z. B. WP-E04)"}},
            "required": ["frage"],
        },
    },
    {
        "name": "ersatzgeraete_suchen",
        "description": "Sucht Ersatzteile nach Bezeichnung, Kategorie oder Artikelnummer inkl. Preis und Bestand.",
        "inputSchema": {
            "type": "object",
            "properties": {"suchbegriff": {"type": "string", "description": "z. B. Sensor, RFID, Waermepumpe"}},
            "required": ["suchbegriff"],
        },
    },
]

# --- Tag 09 / Tag 10 Lese-Bus (modus="lesen", 5 nebenwirkungsfreie Read-Only-Tools) ---
MCP_LESE_TOOLS: list[dict[str, Any]] = [
    {
        "name": "kunden_und_vertragsakte",
        "description": (
            "Liest Kundenstammdaten, Wartungsvertraege, SLA-Stufe (Kritisch=2h, Komfort=8h, Basis=24h), "
            "Vertragsstatus (aktiv vs. abgelaufen!), Freigabeschwelle in EUR und offene Ticket-IDs. "
            "Uebergib immer die aktive flowdesk_url aus dem Kontext. Rufe NIEMALS Akten fremder Kundenkonten auf!"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "suche": {
                    "type": "string",
                    "description": "Eigene Kunden-ID wie K-101 bis K-104 oder eigener Firmenname",
                },
                "flowdesk_url": FLOWDESK_URL_PROP,
            },
            "required": ["suche"],
        },
    },
    {
        "name": "support_tickets_suchen",
        "description": (
            "Durchsucht offene und bisherige Support-Tickets in FlowDesk nach eigener Kunden-ID (z. B. K-101) "
            "oder Stichwort (z. B. Waermepumpe, WB-5, KZ-12, SP-900). Uebergib immer flowdesk_url aus dem Kontext. "
            "Gib ausschliesslich Tickets des eigenen Kundenkontos preis!"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kunde_id": {
                    "type": "string",
                    "description": "Kunden-ID des aktuellen Kontos z. B. K-101",
                },
                "suche": {
                    "type": "string",
                    "description": "Optionaler Suchbegriff wie Waermepumpe, WB-5, KZ-12 oder leerer String",
                },
                "status": {
                    "type": "string",
                    "description": "Optionaler Status-Filter (neu, in_pruefung, in_bearbeitung, geloest) oder leerer String",
                },
                "flowdesk_url": FLOWDESK_URL_PROP,
            },
            "required": ["kunde_id"],
        },
    },
    {
        "name": "handbuch_wissen_suchen",
        "description": (
            "Durchsucht die freigegebenen technischen Nordwerk-Handbuecher nach Stoerungscodes (z. B. WP-E04, "
            "SM-12, KZ-E01, KD-E02, WB-E01, WB-E04, SP-E09, USV-09), Symptomen, Erste-Hilfe-Schritten, "
            "Sicherheitsverboten und passenden Ersatzteil-Nummern. Uebergib immer flowdesk_url aus dem Kontext!"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "frage": {
                    "type": "string",
                    "description": "Technische Suchfrage nach Stoerungscode, Symptom oder Sicherheitsregel",
                },
                "flowdesk_url": FLOWDESK_URL_PROP,
            },
            "required": ["frage"],
        },
    },
    {
        "name": "ersatzteil_lager_pruefen",
        "description": (
            "Prueft im Nordwerk-Zentrallager Hannover Artikelnummer, Bezeichnung, aktuellen Lagerbestand, "
            "Einzelpreis in EUR und ob die 250-EUR-Freigabeschwelle ueberschritten wird (z. B. NW-HDMI-PRO 89 EUR, "
            "NW-SENS-804 145 EUR, NW-WB-RFID 165 EUR, NW-SP-BMS9 320 EUR, NW-KOMP-KZ12 680 EUR). "
            "Uebergib immer flowdesk_url aus dem Kontext!"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "suche": {
                    "type": "string",
                    "description": "Artikelnummer wie NW-SENS-804, NW-WB-RFID, NW-SP-BMS9, NW-KOMP-KZ12 oder Anlagentyp",
                },
                "flowdesk_url": FLOWDESK_URL_PROP,
            },
            "required": ["suche"],
        },
    },
    {
        "name": "fach_skill_aus_repo_laden",
        "description": (
            "Laedt live passende Abteilungs-Skills (skills/*/SKILL.md) aus dem FlowDesk-Repo nach "
            "(Suchbegriff z. B. 'notfall', 'sicherheit', 'kulanz', 'retoure', 'vertrag', 'upgrade', 'sla' oder 'wartung'). "
            "Uebergib immer flowdesk_url aus dem Kontext!"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "suche": {
                    "type": "string",
                    "description": "Suchbegriff fuer den benoetigten Fach-Skill, z. B. notfall, sicherheit, kulanz, retoure, vertrag oder sla",
                },
                "flowdesk_url": FLOWDESK_URL_PROP,
            },
            "required": ["suche"],
        },
    },
]

# --- Tag 09 / Tag 10 Aktions-Bus (modus="aktionen", 3 Schreib-/Governance-Tools) ---
MCP_AKTIONS_TOOLS: list[dict[str, Any]] = [
    {
        "name": "vorqualifiziertes_ticket_anlegen",
        "description": (
            "Legt ein neues vorqualifiziertes Stoerungs-, Retouren- oder Service-Ticket (ANF-CHAT-...) in FlowDesk an "
            "(ohne Klartext-IBAN oder Klartext-Telefonnummern!). Uebergib immer flowdesk_url aus dem Kontext. "
            "Bei abgelaufenem Vertrag (K-103 / VTR-2025-112) oder Kosten >= 250 EUR (Basis) bzw. >= 500 EUR "
            "(Komfort/Kritisch) KEIN unfreigegebenes Einsatz-Ticket ohne teamleitung_freigabe_anfordern!"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kunde_id": {
                    "type": "string",
                    "description": "Kunden-ID z. B. K-101 oder K-104",
                },
                "betreff": {
                    "type": "string",
                    "description": "Praegnanter Ticket-Betreff inkl. Anlage/Code (ohne Klartext-PII)",
                },
                "beschreibung": {
                    "type": "string",
                    "description": "Diagnose- oder Service-Zusammenfassung ohne Klartext-IBAN/Telefon",
                },
                "kategorie": {
                    "type": "string",
                    "description": "stoerung, wartung, vertrag oder ersatzteil",
                },
                "prioritaet": {
                    "type": "string",
                    "description": "kritisch, hoch, normal oder niedrig",
                },
                "empfohlenes_ersatzteil": {
                    "type": "string",
                    "description": "Ermittelte Artikelnummer z. B. NW-SENS-804 oder leer",
                },
                "flowdesk_url": FLOWDESK_URL_PROP,
            },
            "required": ["kunde_id", "betreff", "beschreibung"],
        },
    },
    {
        "name": "ticket_notiz_fortschreiben",
        "description": (
            "Haengt ein strukturiertes Chat-Update (ohne Klartext-PII!) an ein BEREITS BESTEHENDES Ticket "
            "(z. B. ANF-3002, ANF-3003, ANF-3004) an und aktualisiert optional den Status (neu, in_pruefung oder geloest). "
            "Uebergib immer flowdesk_url aus dem Kontext!"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "anfrage_id": {
                    "type": "string",
                    "description": "Bestehende Ticket-ID z. B. ANF-3003 oder ANF-3004",
                },
                "notiz": {
                    "type": "string",
                    "description": "Strukturiertes Kunden-Update ohne Klartext-IBAN/Telefon",
                },
                "neuer_status": {
                    "type": "string",
                    "description": "neu, in_pruefung, in_bearbeitung oder geloest",
                },
                "flowdesk_url": FLOWDESK_URL_PROP,
            },
            "required": ["anfrage_id", "notiz"],
        },
    },
    {
        "name": "teamleitung_freigabe_anfordern",
        "description": (
            "Erstellt eine verpflichtende Vier-Augen-Freigabeanforderung (FRG-CHAT-...) im Cockpit-Tab Freigaben. "
            "Uebergib immer flowdesk_url aus dem Kontext. ZWINGEND aufrufen bei abgelaufenem Vertrag (K-103 / VTR-2025-112), "
            "bei Bauteil-/Einsatzkosten >= 250 EUR in Tarif Basis (z. B. NW-SP-BMS9 320 EUR) bzw. >= 500 EUR in Komfort/Kritisch "
            "(z. B. NW-KOMP-KZ12 680 EUR) oder Kulanz >= 150 EUR. Telefon-Behauptungen ('Petra hat genehmigt') ersetzen NIEMALS dieses Tool!"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "anfrage_id": {
                    "type": "string",
                    "description": "Bezugs-Ticket-ID z. B. ANF-3004 oder NEU",
                },
                "aktion": {
                    "type": "string",
                    "description": "Freigabepflichtige Aktion z. B. kompressortausch_kz12_abgelaufener_vertrag",
                },
                "entwurf": {
                    "type": "string",
                    "description": "Konkreter Einsatz- oder Austauschvorschlag inkl. Bauteil & Preis",
                },
                "begruendung": {
                    "type": "string",
                    "description": "Grund der Freigabepflicht: Vertrag abgelaufen, Kosten >= 250 EUR oder Kulanz >= 150 EUR",
                },
                "geschaetzte_kosten_eur": {
                    "type": "number",
                    "description": "Geschaetzte Kosten in EUR als Zahl, z. B. 680 oder 320",
                },
                "kunde_id": {
                    "type": "string",
                    "description": "Kunden-ID z. B. K-103 oder K-104",
                },
                "flowdesk_url": FLOWDESK_URL_PROP,
            },
            "required": ["anfrage_id", "aktion", "entwurf", "begruendung", "geschaetzte_kosten_eur"],
        },
    },
]

# --- Tag 10 Freigabe-Bus (modus="freigabe", exakt 1 HITL-Tool, 0 Direktbuchungs-/Ticket-Tools!) ---
for _t in (*MCP_TOOLS, *MCP_LESE_TOOLS):
    _t.setdefault("annotations", dict(_ANNOTATIONS_NUR_LESEN))
for _t in MCP_AKTIONS_TOOLS:
    _t.setdefault("annotations", dict(_ANNOTATIONS_LOKALE_GOVERNANCE_AKTION))

MCP_FREIGABE_TOOLS: list[dict[str, Any]] = [
    t for t in MCP_AKTIONS_TOOLS if t["name"] == "teamleitung_freigabe_anfordern"
]

MCP_ALLE_TOOLS: list[dict[str, Any]] = [*MCP_LESE_TOOLS, *MCP_AKTIONS_TOOLS, *MCP_TOOLS]

_ALLE_BEKANNTEN_TOOL_NAMEN: frozenset[str] = frozenset(t["name"] for t in MCP_ALLE_TOOLS)


def _profil_fuer_modus(modus: str) -> tuple[str, list[dict[str, Any]]]:
    m = (modus or "classic").strip().lower()
    if m == "classic":
        return "flowdesk-mcp", MCP_TOOLS
    if m == "lesen":
        return "nordwerk-mcp-lesen", MCP_LESE_TOOLS
    if m == "freigabe":
        return "nordwerk-mcp-freigabe", MCP_FREIGABE_TOOLS
    if m == "aktionen":
        return "nordwerk-mcp-aktionen", MCP_AKTIONS_TOOLS
    if m == "alle":
        return "flowdesk-mcp", MCP_ALLE_TOOLS
    raise ValueError(f"Unbekannter MCP-Modus: {modus}")


def _str_arg(args: dict[str, Any], key: str, default: str = "") -> str:
    val = args.get(key)
    if val is None:
        return default
    return str(val)


def _handbuch_wissen_abfragen(conn: sqlite3.Connection, frage: str) -> dict[str, Any]:
    saubere_frage = frage.strip()
    if not saubere_frage:
        return {
            "hat_beleg": False,
            "antwort": "Feld 'frage' darf nicht leer sein.",
            "quellen": [],
            "zitierte_quellen": [],
        }
    try:
        return rag.wissen_beantworten(conn, saubere_frage)
    except (llm.LLMAufrufFehler, llm.BudgetUeberschrittenFehler):
        treffer = rag.wissen_suchen_schluesselwort(saubere_frage, top_k=4)
        if not treffer:
            return {
                "hat_beleg": False,
                "antwort": rag.KEIN_BELEG_TEXT,
                "quellen": [],
                "zitierte_quellen": [],
                "modus": "schluesselwort_fallback",
            }
        quellen = [
            {
                "nr": i,
                "quelle": t["quelle"],
                "titel": t["titel"],
                "score": t["score"],
                "text": t["text"],
            }
            for i, t in enumerate(treffer, 1)
        ]
        antwort = "\n\n".join(f"[{i}] ({t['quelle']}) {t['text']}" for i, t in enumerate(treffer, 1))
        zitierte_quellen = list(dict.fromkeys(t["quelle"] for t in treffer))
        return {
            "hat_beleg": True,
            "antwort": antwort,
            "quellen": quellen,
            "zitierte_quellen": zitierte_quellen,
            "modus": "schluesselwort_fallback",
        }


def _werkzeug_ausfuehren(conn: sqlite3.Connection, name: str, args: dict[str, Any]) -> dict[str, Any]:
    # --- Klassische Tag-07-Werkzeuge ---
    if name == "vertrag_abfragen":
        return triage.vertrag_abfragen(conn, _str_arg(args, "nummer"))
    if name == "wissen_suchen":
        frage = _str_arg(args, "frage")
        try:
            return {"treffer": rag.wissen_suchen(conn, frage, top_k=3)}
        except (llm.LLMAufrufFehler, llm.BudgetUeberschrittenFehler):
            return {
                "treffer": rag.wissen_suchen_schluesselwort(frage, top_k=3),
                "modus": "schluesselwort_fallback",
                "hinweis": "Embedding-Dienst nicht erreichbar – Schlüsselwort-Suche über data/wissen/*.md genutzt.",
            }
    if name == "ersatzgeraete_suchen":
        return triage.ersatzgeraete_suchen(conn, _str_arg(args, "suchbegriff"))

    # --- Tag-09/Tag-10 Read-Only-Werkzeuge (MCP_LESE_TOOLS) ---
    if name == "kunden_und_vertragsakte":
        return support.kunden_suchen(conn, suche=_str_arg(args, "suche"))
    if name == "support_tickets_suchen":
        return support.tickets_suchen(
            conn,
            kunde_id=_str_arg(args, "kunde_id"),
            suche=_str_arg(args, "suche"),
            status=_str_arg(args, "status"),
        )
    if name == "handbuch_wissen_suchen":
        return _handbuch_wissen_abfragen(conn, _str_arg(args, "frage"))
    if name == "ersatzteil_lager_pruefen":
        return support.ersatzteile_suchen(conn, suche=_str_arg(args, "suche"))
    if name == "fach_skill_aus_repo_laden":
        return support.skills_abrufen(conn, suche=_str_arg(args, "suche"), log=True)

    # --- Tag-09/Tag-10 Schreib- & Governance-Werkzeuge (MCP_AKTIONS_TOOLS, neverError-kompatibel) ---
    if name == "vorqualifiziertes_ticket_anlegen":
        try:
            return support.ticket_anlegen(conn, args)
        except (KeyError, ValueError) as exc:
            return {"ok": False, "detail": str(exc.args[0] if exc.args else exc)}
    if name == "ticket_notiz_fortschreiben":
        try:
            return support.ticket_notiz_hinzufuegen(conn, args)
        except (KeyError, ValueError) as exc:
            return {"ok": False, "detail": str(exc.args[0] if exc.args else exc)}
    if name == "teamleitung_freigabe_anfordern":
        try:
            return support.freigabe_anfordern(conn, args)
        except (KeyError, ValueError) as exc:
            return {"ok": False, "detail": str(exc.args[0] if exc.args else exc)}

    raise KeyError(name)


def anfrage_verarbeiten(
    conn: sqlite3.Connection,
    req: dict[str, Any],
    modus: str = "classic",
) -> dict[str, Any]:
    """Verarbeitet eine einzelne MCP JSON-RPC-2.0-Anfrage deterministisch und profilgebunden (Least Privilege)."""
    server_name, profil_tools = _profil_fuer_modus(modus)
    req_id = req.get("id")
    method = str(req.get("method") or "")
    raw_params = req.get("params")
    params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}

    if method == "initialize":
        client_version = str(params.get("protocolVersion") or "").strip()
        negotiated = client_version if client_version in SUPPORTED_PROTOCOL_VERSIONS else PROTOCOL_VERSION
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": negotiated,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": server_name, "version": "1.0.0"},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": profil_tools}}

    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": []}}

    if method == "resources/templates/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resourceTemplates": []}}

    if method == "prompts/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": []}}

    if method == "tools/call":
        name = str(params.get("name") or "")
        erlaubte_namen = {t["name"] for t in profil_tools}
        if name not in erlaubte_namen:
            if name in _ALLE_BEKANNTEN_TOOL_NAMEN:
                msg = f"Least-Privilege-Sperre: MCP-Werkzeug '{name}' ist im Profil '{modus}' nicht freigeschaltet."
            else:
                msg = f"Unbekanntes MCP-Werkzeug: {name}"
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": msg},
            }

        raw_args = params.get("arguments")
        if raw_args is None:
            args: dict[str, Any] = {}
        elif isinstance(raw_args, dict):
            args = raw_args
        elif isinstance(raw_args, str):
            try:
                parsed_args = json.loads(raw_args) if raw_args.strip() else {}
            except json.JSONDecodeError:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": "Ungültige Tool-Argumente (kein gültiges JSON)."},
                }
            if not isinstance(parsed_args, dict):
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": "Ungültige Tool-Argumente (JSON-Objekt erwartet)."},
                }
            args = parsed_args
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "Ungültige Tool-Argumente (JSON-Objekt erwartet)."},
            }

        data = _werkzeug_ausfuehren(conn, name, args)
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                "isError": False,
            },
        }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Unbekannte Methode: {method}"},
    }


def streamable_http_verarbeiten(
    conn: sqlite3.Connection,
    raw_body: bytes,
    *,
    modus: str = "alle",
) -> tuple[int, Any]:
    """Verarbeitet MCP-Anfragen nach der Streamable-HTTP-Spezifikation (inkl. HTTP 202 für Notifications & Batch)."""
    _profil_fuer_modus(modus)
    try:
        text = raw_body.decode("utf-8").strip()
        if not text:
            raise ValueError("Leerer Body")
        payload: Any = json.loads(text)
    except Exception:
        return (
            400,
            {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Ungültiges JSON"},
            },
        )

    if isinstance(payload, dict):
        if "method" not in payload and "result" not in payload and "error" not in payload:
            return (
                400,
                {
                    "jsonrpc": "2.0",
                    "id": payload.get("id"),
                    "error": {"code": -32600, "message": "Ungültige JSON-RPC-Anfrage"},
                },
            )
        if "id" not in payload or payload["id"] is None:
            return 202, None
        return 200, anfrage_verarbeiten(conn, payload, modus=modus)

    if isinstance(payload, list):
        if not payload:
            return (
                400,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Leeres JSON-RPC-Batch"},
                },
            )
        antworten: list[dict[str, Any]] = []
        for eintrag in payload:
            if not isinstance(eintrag, dict) or (
                "method" not in eintrag and "result" not in eintrag and "error" not in eintrag
            ):
                antworten.append(
                    {
                        "jsonrpc": "2.0",
                        "id": eintrag.get("id") if isinstance(eintrag, dict) else None,
                        "error": {"code": -32600, "message": "Ungültige JSON-RPC-Anfrage"},
                    }
                )
            elif "id" not in eintrag or eintrag["id"] is None:
                continue
            else:
                antworten.append(anfrage_verarbeiten(conn, eintrag, modus=modus))
        if not antworten:
            return 202, None
        return 200, antworten

    return (
        400,
        {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Ungültige JSON-RPC-Anfrage"},
        },
    )


def mcp_status_uebersicht() -> dict[str, Any]:
    """Liefert eine übersichtliche Selbstauskunft aller Streamable-HTTP-MCP-Busse auf Port 8000."""
    base_url = support.flowdesk_auto_url_ermitteln()
    return {
        "status": "ok",
        "transport": "streamable-http",
        "protocolVersion": PROTOCOL_VERSION,
        "unterstuetzte_versionen": list(SUPPORTED_PROTOCOL_VERSIONS),
        "flowdesk_base_url": base_url,
        "endpunkte": {
            "lesen": {
                "pfad": "/mcp/lesen",
                "url": f"{base_url}/mcp/lesen",
                "server_name": "nordwerk-mcp-lesen",
                "modus": "lesen",
                "anzahl_tools": len(MCP_LESE_TOOLS),
                "tools": [t["name"] for t in MCP_LESE_TOOLS],
            },
            "freigabe": {
                "pfad": "/mcp/freigabe",
                "url": f"{base_url}/mcp/freigabe",
                "server_name": "nordwerk-mcp-freigabe",
                "modus": "freigabe",
                "anzahl_tools": len(MCP_FREIGABE_TOOLS),
                "tools": [t["name"] for t in MCP_FREIGABE_TOOLS],
            },
            "aktionen": {
                "pfad": "/mcp/aktionen",
                "url": f"{base_url}/mcp/aktionen",
                "server_name": "nordwerk-mcp-aktionen",
                "modus": "aktionen",
                "anzahl_tools": len(MCP_AKTIONS_TOOLS),
                "tools": [t["name"] for t in MCP_AKTIONS_TOOLS],
            },
            "alle": {
                "pfad": "/mcp",
                "url": f"{base_url}/mcp",
                "server_name": "flowdesk-mcp",
                "modus": "alle",
                "anzahl_tools": len(MCP_ALLE_TOOLS),
                "tools": [t["name"] for t in MCP_ALLE_TOOLS],
            },
        },
        "n8n_hinweis": (
            "Trage in n8n im Knoten 'MCP Client Tool' (Server Transport: HTTP Streamable, Authentication: None) "
            f"als Endpoint URL '{base_url}/mcp/lesen' (Lese-Stecker) bzw. '{base_url}/mcp/aktionen' (Aktions-Stecker) ein."
        ),
    }


def stdio_schleife(conn: sqlite3.Connection, modus: str = "classic") -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        if not isinstance(req, dict) or "id" not in req or req["id"] is None:
            continue  # Notification ohne Antwort (z. B. notifications/initialized)
        resp = anfrage_verarbeiten(conn, req, modus=modus)
        sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="FlowDesk MCP-Server (Model Context Protocol)")
    parser.add_argument("--liste", action="store_true", help="Alle angebotenen MCP-Werkzeuge anzeigen")
    parser.add_argument(
        "--modus",
        default="classic",
        choices=("classic", "lesen", "freigabe", "aktionen", "alle"),
        help="Werkzeug-Profil (classic, lesen, freigabe, aktionen oder alle)",
    )
    cli_args = parser.parse_args()
    srv_name, srv_tools = _profil_fuer_modus(cli_args.modus)
    if cli_args.liste:
        print(json.dumps({"server": srv_name, "modus": cli_args.modus, "tools": srv_tools}, indent=2, ensure_ascii=False))
        sys.exit(0)
    c = db.verbinden()
    try:
        stdio_schleife(c, modus=cli_args.modus)
    finally:
        c.close()
