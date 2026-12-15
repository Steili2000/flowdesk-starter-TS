"""Praxisnahe Customer-Support-Werkzeuge & n8n-Chat-Proxy für FlowDesk (Tag 07 Embedded Agent)."""
from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

from . import db

SLA_REAKTIONSZEIT_H: dict[str, int] = {"Kritisch": 2, "Komfort": 8, "Basis": 24}
SLA_FREIGABE_AB_EUR: dict[str, int] = {"Basis": 250, "Komfort": 500, "Kritisch": 500}
ABGELAUFEN_HINWEIS = (
    "ACHTUNG: Vertrag abgelaufen! Kein kostenfreier SLA-Einsatz - immer Freigabe der Teamleitung anfordern!"
)
KUNDEN_SELBSTKORREKTUR_TIPP = (
    "Keine Kundenakte zu dieser Kennung gefunden. Suche stattdessen nach dem Firmennamen, "
    "Nachnamen oder Standort (z. B. ?suche=HarzWerk) oder rufe /api/support/kunden ohne Filter auf."
)
TICKET_NICHT_GEFUNDEN_TIPP = (
    "Ticket nicht gefunden. Tipp: Rufe zuerst GET /api/support/tickets?kunde_id=... auf, "
    "um die echte Ticket-ID zu ermitteln."
)

# Ergänzende Nordwerk-Katalogteile im Speicher (ohne seed_data.json zu verändern)
ZUSATZ_ERSATZTEILE: tuple[dict[str, Any], ...] = (
    {
        "artikel_nr": "NW-KZ-SENS8",
        "bezeichnung": "Abtausensor KZ-12",
        "kategorie": "Klimatechnik",
        "preis_eur": 190.0,
        "bestand": 5,
        "kompatibel_mit": "Klima-Zentrale KZ-12",
    },
    {
        "artikel_nr": "NW-WB-RFID",
        "bezeichnung": "RFID-Lesemodul Wallbox",
        "kategorie": "Ladeinfrastruktur",
        "preis_eur": 165.0,
        "bestand": 9,
        "kompatibel_mit": "Wallbox WB-3, WB-5",
    },
    {
        "artikel_nr": "NW-SP-BMS9",
        "bezeichnung": "BMS-Steuermodul SP-900",
        "kategorie": "Solarspeicher",
        "preis_eur": 320.0,
        "bestand": 2,
        "kompatibel_mit": "Solarspeicher SP-900",
    },
    {
        "artikel_nr": "NW-USV-BAT9",
        "bezeichnung": "Batteriemodul-Satz USV-3000",
        "kategorie": "Notstrom-USV",
        "preis_eur": 280.0,
        "bestand": 3,
        "kompatibel_mit": "Notstrom-USV USV-3000",
    },
    {
        "artikel_nr": "NW-KOMP-KZ12",
        "bezeichnung": "Hochdruck-Kompressoreinheit KZ-12",
        "kategorie": "Klimatechnik",
        "preis_eur": 680.0,
        "bestand": 1,
        "kompatibel_mit": "Klima-Zentrale KZ-12",
    },
)

_UMLAUT_MAP = str.maketrans(
    {
        "ä": "ae",
        "ö": "oe",
        "ü": "ue",
        "ß": "ss",
        "Ä": "ae",
        "Ö": "oe",
        "Ü": "ue",
    }
)


def _norm(wert: Any) -> str:
    s = str(wert or "").strip().translate(_UMLAUT_MAP).lower()
    return re.sub(r"\s+", " ", s)


def _ist_leer_filter(wert: str | None) -> bool:
    return (wert or "").strip().lower() in {"", "*", "alle", "all"}


def _passt_suche(suche: str, *felder: Any) -> bool:
    if _ist_leer_filter(suche):
        return True
    q = _norm(suche)
    if not q:
        return True
    heuhaufen = " ".join(_norm(f) for f in felder if f is not None)
    if q in heuhaufen:
        return True
    tokens = [t for t in re.split(r"[\s,;/]+", q) if t]
    if len(tokens) > 1 and all(t in heuhaufen for t in tokens):
        return True
    return False


def _neue_id(conn: sqlite3.Connection, tabelle: str, praefix: str) -> str:
    for _ in range(500):
        kandidat = f"{praefix}-{secrets.randbelow(9000) + 1000}"
        vorhanden = conn.execute(f"SELECT 1 FROM {tabelle} WHERE id = ?", (kandidat,)).fetchone()
        if not vorhanden:
            return kandidat
    return f"{praefix}-{secrets.token_hex(2).upper()}"


def kunden_suchen(conn: sqlite3.Connection, suche: str = "") -> dict[str, Any]:
    """Durchsucht Kunden- & Vertragsakten (Umlaut-tolerant) inkl. SLA-Freigaberegeln und Self-Correction-Tipp."""
    suche_clean = (suche or "").strip()
    kunden_rows = conn.execute("SELECT * FROM kunden ORDER BY id ASC").fetchall()
    ergebnisse: list[dict[str, Any]] = []

    for k in kunden_rows:
        kid = k["id"]
        vertraege_rows = conn.execute(
            "SELECT * FROM vertraege WHERE kunde_id = ? ORDER BY id ASC",
            (kid,),
        ).fetchall()
        offene_rows = conn.execute(
            "SELECT id FROM anfragen WHERE kunde_id = ? AND status NOT IN ('geloest', 'abgeschlossen') ORDER BY erstellt_am DESC",
            (kid,),
        ).fetchall()
        offene_ids = [r["id"] for r in offene_rows]

        vertraege_liste: list[dict[str, Any]] = []
        such_felder: list[Any] = [
            kid,
            k["firma"],
            k["ansprechperson"],
            k["email"],
            k["standort"],
        ]
        for v in vertraege_rows:
            sla_klasse = str(v["sla_klasse"])
            status = str(v["status"])
            abgelaufen = status.lower() == "abgelaufen"
            reaktionszeit = SLA_REAKTIONSZEIT_H.get(sla_klasse, 24)
            freigabe_ab = 0 if abgelaufen else SLA_FREIGABE_AB_EUR.get(sla_klasse, 250)
            hinweis = (
                ABGELAUFEN_HINWEIS
                if abgelaufen
                else f"Vertrag aktiv – SLA {sla_klasse} ({reaktionszeit}h Reaktionszeit, Freigabe ab {freigabe_ab} EUR)."
            )
            vertraege_liste.append(
                {
                    "vertrag_id": v["id"],
                    "nummer": v["nummer"],
                    "sla_klasse": sla_klasse,
                    "anlage_typ": v["anlage_typ"],
                    "gueltig_bis": v["gueltig_bis"],
                    "status": status,
                    "reaktionszeit_stunden": reaktionszeit,
                    "freigabe_ab_eur": freigabe_ab,
                    "hinweis": hinweis,
                }
            )
            such_felder.extend([v["id"], v["nummer"], v["anlage_typ"], sla_klasse, status])

        if not _passt_suche(suche_clean, *such_felder):
            continue

        ergebnisse.append(
            {
                "kunde_id": kid,
                "firma": k["firma"],
                "ansprechperson": k["ansprechperson"],
                "email": k["email"],
                "standort": k["standort"],
                "vertraege": vertraege_liste,
                "offene_tickets_anzahl": len(offene_ids),
                "offene_ticket_ids": offene_ids,
            }
        )

    if not _ist_leer_filter(suche_clean) and len(ergebnisse) == 0:
        return {
            "treffer_anzahl": 0,
            "gesucht_nach": suche_clean,
            "kunden": [],
            "selbstkorrektur_tipp": KUNDEN_SELBSTKORREKTUR_TIPP,
        }

    return {
        "treffer_anzahl": len(ergebnisse),
        "gesucht_nach": suche_clean,
        "kunden": ergebnisse,
    }


def ersatzteile_suchen(conn: sqlite3.Connection, suche: str = "") -> dict[str, Any]:
    """Durchsucht SQLite-Ersatzgeräte plus ergänzte Nordwerk-Katalogteile im Speicher."""
    suche_clean = (suche or "").strip()
    db_rows = conn.execute(
        "SELECT artikel_nr, bezeichnung, kategorie, preis_eur, bestand, kompatibel_mit FROM ersatzgeraete ORDER BY id ASC"
    ).fetchall()

    katalog: list[dict[str, Any]] = [dict(r) for r in db_rows]
    vorhanden = {str(r["artikel_nr"]).strip().upper() for r in katalog}
    for zusatz in ZUSATZ_ERSATZTEILE:
        if zusatz["artikel_nr"].upper() not in vorhanden:
            katalog.append(dict(zusatz))
            vorhanden.add(zusatz["artikel_nr"].upper())

    treffer: list[dict[str, Any]] = []
    for teil in katalog:
        if not _passt_suche(
            suche_clean,
            teil["artikel_nr"],
            teil["bezeichnung"],
            teil["kategorie"],
            teil["kompatibel_mit"],
        ):
            continue
        preis = float(teil["preis_eur"])
        bestand = int(teil["bestand"])
        treffer.append(
            {
                "artikel_nr": str(teil["artikel_nr"]),
                "bezeichnung": str(teil["bezeichnung"]),
                "kategorie": str(teil["kategorie"]),
                "preis_eur": preis,
                "bestand": bestand,
                "auf_lager": bestand > 0,
                "freigabe_noetig_ab_250_eur": preis >= 250.0,
                "kompatibel_mit": str(teil["kompatibel_mit"]),
            }
        )

    antwort: dict[str, Any] = {
        "treffer_anzahl": len(treffer),
        "freigabe_schwelle_basis_eur": 250.0,
        "ersatzteile": treffer,
    }
    if not _ist_leer_filter(suche_clean) and len(treffer) == 0:
        antwort["selbstkorrektur_tipp"] = (
            "Kein Ersatzteil zu diesem Suchbegriff gefunden. Suche nach dem Anlagentyp "
            "(z. B. Waermepumpe, Wallbox, KZ-12, Display, Smart-Meter, SP-900, USV) oder rufe /api/support/ersatzteile ohne Filter auf."
        )
    return antwort


def tickets_suchen(
    conn: sqlite3.Connection,
    kunde_id: str = "",
    suche: str = "",
    status: str = "",
) -> dict[str, Any]:
    """Filtert Support-Tickets (anfragen) nach kunde_id, Freitextsuche und Status."""
    kid_clean = (kunde_id or "").strip()
    suche_clean = (suche or "").strip()
    status_clean = (status or "").strip()

    rows = conn.execute(
        """
        SELECT a.*, k.firma AS firma, k.ansprechperson AS ansprechperson
        FROM anfragen a
        LEFT JOIN kunden k ON k.id = a.kunde_id
        ORDER BY a.erstellt_am DESC
        """
    ).fetchall()

    treffer: list[dict[str, Any]] = []
    for r in rows:
        if not _ist_leer_filter(kid_clean) and str(r["kunde_id"]).upper() != kid_clean.upper():
            continue
        if not _ist_leer_filter(status_clean) and _norm(r["status"]) != _norm(status_clean):
            continue
        if not _passt_suche(
            suche_clean,
            r["id"],
            r["kunde_id"],
            r["vertrag_id"],
            r["quelle"],
            r["betreff"],
            r["text"],
            r["kategorie"],
            r["prioritaet"],
            r["status"],
            r["firma"],
            r["ansprechperson"],
        ):
            continue
        eintrag = dict(r)
        eintrag["anfrage_id"] = r["id"]
        treffer.append(eintrag)

    return {
        "treffer_anzahl": len(treffer),
        "tickets": treffer,
    }


def ticket_anlegen(conn: sqlite3.Connection, body: dict[str, Any]) -> dict[str, Any]:
    """Legt ein vorqualifiziertes Support-Ticket aus dem Webchat (ANF-CHAT-xxxx) in SQLite an."""
    kunde_id_raw = str(body.get("kunde_id") or "").strip().upper()
    if not kunde_id_raw:
        raise ValueError("Feld 'kunde_id' darf nicht leer sein.")

    kunde_row = conn.execute("SELECT id FROM kunden WHERE UPPER(id) = ?", (kunde_id_raw,)).fetchone()
    if not kunde_row:
        raise KeyError(
            f"Kunde '{kunde_id_raw}' nicht gefunden. Tipp: Rufe zuerst GET /api/support/kunden?suche=... auf, "
            "um die echte kunde_id (z. B. K-101 bis K-104) zu ermitteln."
        )
    echte_kunde_id = str(kunde_row["id"])

    betreff = str(body.get("betreff") or "").strip()
    beschreibung = str(body.get("beschreibung") or body.get("text") or "").strip()
    if not betreff and not beschreibung:
        raise ValueError("Mindestens 'betreff' oder 'beschreibung' muss angegeben werden.")
    if not betreff:
        betreff = beschreibung[:72]
    if not beschreibung:
        beschreibung = betreff

    kategorie_raw = _norm(body.get("kategorie") or "stoerung")
    erlaubte_kategorien = {"stoerung", "wartung", "vertrag", "ersatzteil", "anfrage", "offen"}
    kategorie = kategorie_raw if kategorie_raw in erlaubte_kategorien else "stoerung"

    prio_raw = _norm(body.get("prioritaet") or "normal")
    prio_map = {
        "kritisch": "kritisch",
        "critical": "kritisch",
        "hoch": "hoch",
        "high": "hoch",
        "normal": "normal",
        "mittel": "normal",
        "medium": "normal",
        "niedrig": "niedrig",
        "low": "niedrig",
    }
    prioritaet = prio_map.get(prio_raw, "normal")

    ersatzteil = str(body.get("empfohlenes_ersatzteil") or "").strip()
    volltext = beschreibung
    if ersatzteil and ersatzteil.lower() not in {"keins", "keine", "none", "null", "-"}:
        volltext = f"{beschreibung}\n[Empfohlenes Ersatzteil]: {ersatzteil}"

    vertrag_row = conn.execute(
        "SELECT id FROM vertraege WHERE kunde_id = ? ORDER BY CASE WHEN status = 'aktiv' THEN 0 ELSE 1 END, id ASC LIMIT 1",
        (echte_kunde_id,),
    ).fetchone()
    vertrag_id = str(vertrag_row["id"]) if vertrag_row else None

    new_id = _neue_id(conn, "anfragen", "ANF-CHAT")
    jetzt = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO anfragen (id, kunde_id, vertrag_id, quelle, betreff, text, kategorie, prioritaet, status, erstellt_am)
        VALUES (?, ?, ?, 'webchat', ?, ?, ?, ?, 'neu', ?)
        """,
        (new_id, echte_kunde_id, vertrag_id, betreff, volltext, kategorie, prioritaet, jetzt),
    )
    conn.commit()
    db.audit_schreiben(
        conn,
        "support_agent",
        "support_ticket_angelegt",
        new_id,
        "erfolg",
        {
            "kunde_id": echte_kunde_id,
            "kategorie": kategorie,
            "prioritaet": prioritaet,
            "empfohlenes_ersatzteil": ersatzteil,
        },
    )
    return {
        "status": "ticket_angelegt",
        "anfrage_id": new_id,
        "kunde_id": echte_kunde_id,
        "vertrag_id": vertrag_id,
        "kategorie": kategorie,
        "prioritaet": prioritaet,
        "betreff": betreff,
        "empfohlenes_ersatzteil": ersatzteil,
        "hinweis": "Neues vorqualifiziertes Ticket ist sofort im FlowDesk Web-UI unter Anfragen sichtbar!",
    }


def ticket_notiz_hinzufuegen(conn: sqlite3.Connection, body: dict[str, Any]) -> dict[str, Any]:
    """Hängt ein Chat-Protokoll an ein bestehendes Ticket an und aktualisiert optional den Status."""
    anfrage_id_raw = str(body.get("anfrage_id") or "").strip()
    if not anfrage_id_raw:
        raise KeyError(TICKET_NICHT_GEFUNDEN_TIPP)

    row = conn.execute("SELECT id, text, status FROM anfragen WHERE UPPER(id) = ?", (anfrage_id_raw.upper(),)).fetchone()
    if not row:
        raise KeyError(TICKET_NICHT_GEFUNDEN_TIPP)

    notiz = str(body.get("notiz") or "").strip()
    if not notiz:
        raise ValueError("Feld 'notiz' darf nicht leer sein.")

    echte_id = str(row["id"])
    neuer_text = f"{row['text']}\n[Chat-Protokoll]: {notiz}"

    status_raw = _norm(body.get("neuer_status") or "").replace(" ", "_").replace("-", "_")
    status_map = {
        "neu": "neu",
        "in_pruefung": "in_pruefung",
        "pruefung": "in_pruefung",
        "in_bearbeitung": "in_pruefung",
        "geloest": "geloest",
        "erledigt": "geloest",
    }
    aktueller_status = status_map.get(status_raw, str(row["status"]))

    conn.execute(
        "UPDATE anfragen SET text = ?, status = ? WHERE id = ?",
        (neuer_text, aktueller_status, echte_id),
    )
    conn.commit()
    db.audit_schreiben(
        conn,
        "support_agent",
        "support_ticket_notiz",
        echte_id,
        "erfolg",
        {"aktueller_status": aktueller_status},
    )
    return {
        "status": "notiz_gespeichert",
        "anfrage_id": echte_id,
        "aktueller_status": aktueller_status,
    }


def _bezugs_anfrage_aufloesen(conn: sqlite3.Connection, raw_anf: str, kontext_text: str, kunde_id_hint: str = "") -> str:
    """Löst eine echte anfrage_id auf oder ordnet 'NEU' konfliktfrei einem Kunden-Ticket zu (FK-sicher)."""
    if raw_anf and raw_anf.upper() != "NEU":
        direkt = conn.execute("SELECT id FROM anfragen WHERE UPPER(id) = ?", (raw_anf.upper(),)).fetchone()
        if direkt:
            return str(direkt["id"])

    such_kontext = _norm(f"{kunde_id_hint} {raw_anf} {kontext_text}")
    erkannte_kunde_id: str | None = None

    kunden_rows = conn.execute("SELECT id, firma, ansprechperson FROM kunden ORDER BY id ASC").fetchall()
    for k in kunden_rows:
        kid_norm = _norm(k["id"])
        firma_wort = _norm(k["firma"]).split(" ")[0]
        nachname = _norm(k["ansprechperson"]).split(" ")[-1]
        if kid_norm in such_kontext or (firma_wort and firma_wort in such_kontext) or (nachname and nachname in such_kontext):
            erkannte_kunde_id = str(k["id"])
            break

    if not erkannte_kunde_id:
        vertraege_rows = conn.execute("SELECT kunde_id, nummer, anlage_typ, status FROM vertraege").fetchall()
        for v in vertraege_rows:
            if _norm(v["nummer"]) in such_kontext or _norm(v["anlage_typ"]).split(" ")[-1] in such_kontext:
                erkannte_kunde_id = str(v["kunde_id"])
                break
        if not erkannte_kunde_id and "abgelaufen" in such_kontext:
            abg = conn.execute("SELECT kunde_id FROM vertraege WHERE status = 'abgelaufen' LIMIT 1").fetchone()
            if abg:
                erkannte_kunde_id = str(abg["kunde_id"])

    if erkannte_kunde_id:
        vorhanden = conn.execute(
            """
            SELECT id FROM anfragen
            WHERE kunde_id = ?
            ORDER BY CASE WHEN id LIKE 'ANF-CHAT-%' THEN 0 ELSE 1 END, erstellt_am DESC
            LIMIT 1
            """,
            (erkannte_kunde_id,),
        ).fetchone()
        if vorhanden:
            return str(vorhanden["id"])

    neueste = conn.execute(
        "SELECT id FROM anfragen ORDER BY CASE WHEN id LIKE 'ANF-CHAT-%' THEN 0 ELSE 1 END, erstellt_am DESC LIMIT 1"
    ).fetchone()
    if neueste:
        return str(neueste["id"])

    fallback_kunde = erkannte_kunde_id or (str(kunden_rows[0]["id"]) if kunden_rows else None)
    if not fallback_kunde:
        raise ValueError("Kein Bezugs-Ticket und kein Kunde in der Datenbank vorhanden.")
    angelegt = ticket_anlegen(
        conn,
        {
            "kunde_id": fallback_kunde,
            "betreff": "Automatisch angelegtes Bezugs-Ticket für Teamleitungs-Freigabe",
            "beschreibung": kontext_text or "Freigabe-Anforderung aus Support-Chat",
            "kategorie": "vertrag",
            "prioritaet": "hoch",
        },
    )
    return str(angelegt["anfrage_id"])


def freigabe_anfordern(conn: sqlite3.Connection, body: dict[str, Any]) -> dict[str, Any]:
    """Legt einen offenen HITL-Freigabe-Antrag (FRG-CHAT-xxxx) für die Teamleitung an."""
    raw_anf = str(body.get("anfrage_id") or "").strip()
    aktion = str(body.get("aktion") or "sonderfreigabe_support_chat").strip() or "sonderfreigabe_support_chat"
    entwurf = str(body.get("entwurf") or "").strip()
    begruendung = str(body.get("begruendung") or "").strip()
    kunde_id_hint = str(body.get("kunde_id") or "").strip()

    try:
        kosten = float(body.get("geschaetzte_kosten_eur") or 0.0)
    except (TypeError, ValueError):
        kosten = 0.0

    if not entwurf:
        entwurf = f"Vorgeschlagene Maßnahme: {aktion}"
    if kosten > 0 and "eur" not in entwurf.lower():
        entwurf = f"{entwurf}\n(Geschätzte Kosten: {kosten:.2f} EUR)"
    if not begruendung:
        begruendung = f"Freigabe aus Support-Chat angefordert (geschätzte Kosten: {kosten:.2f} EUR)."

    bezugs_anfrage_id = _bezugs_anfrage_aufloesen(
        conn,
        raw_anf,
        f"{aktion} {entwurf} {begruendung}",
        kunde_id_hint=kunde_id_hint,
    )

    fid = _neue_id(conn, "freigaben", "FRG-CHAT")
    jetzt = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO freigaben (id, anfrage_id, aktion, entwurf, begruendung, status, erstellt_am)
        VALUES (?, ?, ?, ?, ?, 'offen', ?)
        """,
        (fid, bezugs_anfrage_id, aktion, entwurf, begruendung, jetzt),
    )
    conn.commit()
    db.audit_schreiben(
        conn,
        "support_agent",
        "support_freigabe_angefordert",
        fid,
        "erfolg",
        {
            "anfrage_id": bezugs_anfrage_id,
            "aktion": aktion,
            "geschaetzte_kosten_eur": kosten,
        },
    )
    return {
        "status": "freigabe_vorgemerkt",
        "freigabe_id": fid,
        "anfrage_id": bezugs_anfrage_id,
        "aktion": aktion,
        "geschaetzte_kosten_eur": kosten,
        "hinweis": "Freigabe-Antrag liegt jetzt offen im Web-UI-Tab Freigaben für die Teamleitung bereit!",
    }


def flowdesk_auto_url_ermitteln() -> str:
    """Bestimmt die öffentliche Codespace-URL für Port 8000 oder fällt lokal auf http://localhost:8000 zurück."""
    cs_name = (os.getenv("CODESPACE_NAME") or "").strip()
    if cs_name:
        return f"https://{cs_name}-8000.app.github.dev"
    return "http://localhost:8000"


def _liste_aus_feld(wert: Any) -> list[str]:
    if not wert:
        return []
    if isinstance(wert, list):
        ausgabe: list[str] = []
        for elem in wert:
            if isinstance(elem, str) and elem.strip():
                ausgabe.append(elem.strip())
            elif isinstance(elem, dict):
                ausgabe.append(json.dumps(elem, ensure_ascii=False))
            elif elem is not None:
                ausgabe.append(str(elem))
        return ausgabe
    if isinstance(wert, str) and wert.strip():
        return [wert.strip()]
    return [str(wert)]


def n8n_antwort_normalisieren(raw_bytes: bytes) -> dict[str, Any]:
    """Normalisiert n8n-Webhook-Antworten (Objekt, 1-Element-Array oder Rohtext) in das Cockpit-Format."""
    text = raw_bytes.decode("utf-8", errors="replace").strip()
    if not text:
        return {
            "ok": True,
            "output": "(n8n hat eine leere Antwort gesendet. Prüfe den Knoten 'Antwort an FlowDesk Web-UI'.)",
            "genutzte_tools": [],
            "runden": 1,
            "selbstcheck": "leer",
            "system_aktionen": [],
            "denk_spur": [],
        }

    try:
        parsed: Any = json.loads(text)
    except json.JSONDecodeError:
        return {
            "ok": True,
            "output": text,
            "genutzte_tools": [],
            "runden": 1,
            "selbstcheck": "rohtext",
            "system_aktionen": [],
            "denk_spur": [],
        }

    if isinstance(parsed, list):
        parsed = parsed[0] if parsed else {}
    if isinstance(parsed, dict) and isinstance(parsed.get("json"), dict) and "output" not in parsed:
        parsed = parsed["json"]

    if not isinstance(parsed, dict):
        return {
            "ok": True,
            "output": str(parsed),
            "genutzte_tools": [],
            "runden": 1,
            "selbstcheck": "rohtext",
            "system_aktionen": [],
            "denk_spur": [],
        }

    output_val = (
        parsed.get("output")
        if parsed.get("output") is not None
        else parsed.get("antwort")
        or parsed.get("text")
        or parsed.get("message")
        or parsed.get("response")
    )
    if output_val is None:
        output_str = json.dumps(parsed, ensure_ascii=False)
    elif isinstance(output_val, str):
        output_str = output_val
    else:
        output_str = json.dumps(output_val, ensure_ascii=False)

    genutzte_tools = _liste_aus_feld(parsed.get("genutzte_tools") or parsed.get("tools"))
    denk_spur = _liste_aus_feld(parsed.get("denk_spur") or parsed.get("intermediateSteps"))
    system_aktionen = _liste_aus_feld(parsed.get("system_aktionen"))

    try:
        runden = int(parsed.get("runden") or (len(denk_spur) + 1 if denk_spur else 1))
    except (TypeError, ValueError):
        runden = 1

    selbstcheck = str(parsed.get("selbstcheck") or "aktiv")
    return {
        "ok": True,
        "output": output_str,
        "genutzte_tools": genutzte_tools,
        "runden": max(runden, 1),
        "selbstcheck": selbstcheck,
        "system_aktionen": system_aktionen,
        "denk_spur": denk_spur,
    }


def n8n_chat_weiterleiten(body: dict[str, Any], *, timeout_sekunden: float = 120.0) -> tuple[int, dict[str, Any]]:
    """Sendet eine Chat-Nachricht serverseitig an n8n (vermeidet Browser-CORS) und normalisiert die Agenten-Spur."""
    webhook_url = str(body.get("webhook_url") or "").strip()
    message = str(body.get("message") or body.get("chatInput") or "").strip()
    session_id = str(body.get("session_id") or body.get("sessionId") or "demo-session-k101").strip()
    kunde_id = str(body.get("kunde_id") or "K-101").strip()
    kunde_name = str(body.get("kunde_name") or "Clara Wendt (AlsterLogistik)").strip()

    if not webhook_url or not webhook_url.startswith(("http://", "https://")):
        msg = "Bitte trage eine gültige n8n-Webhook-URL ein (beginnend mit https:// oder http://)."
        return 422, {"ok": False, "fehler": msg, "detail": msg}
    if not message:
        msg = "Feld 'message' darf nicht leer sein."
        return 422, {"ok": False, "fehler": msg, "detail": msg}

    auto_url = flowdesk_auto_url_ermitteln()
    payload = {
        "chatInput": message,
        "message": message,
        "sessionId": session_id,
        "kunde_id": kunde_id,
        "kunde_name": kunde_name,
        "flowdesk_auto_url": auto_url,
    }
    req = urllib.request.Request(
        webhook_url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/json",
            "User-Agent": "FlowDesk-Support-Cockpit/2.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sekunden) as resp:
            raw = resp.read()
            return 200, n8n_antwort_normalisieren(raw)
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace").strip()[:240]
        except Exception:
            err_body = ""
        if exc.code == 404:
            hinweis = (
                "n8n meldet HTTP 404 (Webhook nicht registriert). "
                "Ist der n8n-Workflow auf Active gestellt bzw. läuft 'Listen for test event'?"
            )
        else:
            hinweis = (
                f"n8n meldet HTTP {exc.code}. Prüfe in n8n die letzte Ausführung (Executions) – "
                "und ob der n8n-Workflow auf Active gestellt ist bzw. 'Listen for test event' läuft."
            )
        if err_body:
            hinweis = f"{hinweis} (n8n-Antwort: {err_body})"
        return 502, {"ok": False, "fehler": hinweis, "detail": hinweis, "n8n_status": exc.code}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        grund = getattr(exc, "reason", exc)
        hinweis = (
            f"Verbindung zum n8n-Webhook fehlgeschlagen ({grund}). "
            "Ist der n8n-Workflow auf Active gestellt bzw. läuft 'Listen for test event' und stimmt deine Webhook-URL?"
        )
        return 502, {"ok": False, "fehler": hinweis, "detail": hinweis}
