"""Tag 03: Signierter Störungs-Webhook mit Schema-Validierung, HMAC-Signatur & Idempotenz."""
from __future__ import annotations

import hashlib
import hmac
import os
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from .db import audit_schreiben

PFLICHTFELDER = ("kunde_id", "anlage_id", "stoerungscode", "meldung", "zeitstempel")


class WebhookAuthFehler(PermissionError):
    pass


class WebhookValidierungsFehler(ValueError):
    pass


def webhook_secret() -> str:
    return os.environ.get("WEBHOOK_SECRET", "nordwerk-demo-webhook-secret")


def hmac_signatur_berechnen(raw_body: bytes, secret: str | None = None) -> str:
    s = (secret or webhook_secret()).encode("utf-8")
    return "sha256=" + hmac.new(s, raw_body, hashlib.sha256).hexdigest()


ERLAUBTE_KATEGORIEN = {"stoerung", "wartung", "vertrag", "ersatzteil", "sonstiges"}
ERLAUBTE_PRIORITAETEN = {"kritisch", "hoch", "normal", "niedrig"}


def stoerung_klassifizieren(code: str, payload: dict[str, Any]) -> tuple[str, str]:
    """Übernimmt validierte KI-Werte (n8n); nur ohne Angabe greift die Code-Regel als Fallback."""
    kat = str(payload.get("kategorie") or "").strip().lower()
    prio = str(payload.get("prioritaet") or "").strip().lower()
    if kat and kat not in ERLAUBTE_KATEGORIEN:
        raise WebhookValidierungsFehler(f"Ungültige kategorie: {kat}")
    if prio and prio not in ERLAUBTE_PRIORITAETEN:
        raise WebhookValidierungsFehler(f"Ungültige prioritaet: {prio}")
    return kat or "stoerung", prio or ("kritisch" if code in {"WP-E04", "NOT-AUS"} else "hoch")


def stoerung_webhook_verarbeiten(
    conn: sqlite3.Connection,
    payload: dict[str, Any],
    *,
    secret_header: str | None = None,
    signature_header: str | None = None,
    raw_body: bytes | None = None,
    idempotency_key: str | None = None,
    max_alter_sekunden: int | None = None,
) -> tuple[int, dict[str, Any]]:
    expected = webhook_secret()

    # 1. Authentifizierung (einfacher Secret-Header ODER HMAC-SHA256-Signatur)
    auth_ok = False
    if secret_header and hmac.compare_digest(secret_header, expected):
        auth_ok = True
    elif signature_header and raw_body is not None:
        calc = hmac_signatur_berechnen(raw_body, expected)
        auth_ok = hmac.compare_digest(signature_header, calc)

    if not auth_ok:
        audit_schreiben(conn, "webhook", "stoerung_empfangen", "api/webhooks/stoerung", "abgelehnt_401")
        raise WebhookAuthFehler("Ungültiges oder fehlendes Webhook-Secret / Signatur.")

    # 2. Schema-Validierung
    fehlend = [f for f in PFLICHTFELDER if not str(payload.get(f, "")).strip()]
    if fehlend:
        raise WebhookValidierungsFehler(f"Fehlende Pflichtfelder: {', '.join(fehlend)}")

    # Optionaler Replay-Schutz über Zeitstempel-Fenster (Tag 03 Pro)
    if max_alter_sekunden is not None:
        try:
            ts = datetime.fromisoformat(str(payload["zeitstempel"]).replace("Z", "+00:00"))
            diff = abs(time.time() - ts.timestamp())
            if diff > max_alter_sekunden:
                raise WebhookValidierungsFehler("Zeitstempel außerhalb des erlaubten Replay-Fensters.")
        except ValueError as exc:
            raise WebhookValidierungsFehler("Ungültiges ISO-Zeitstempelformat.") from exc

    # 3. Idempotenz-Schutz (Tag 03 Pro)
    if idempotency_key:
        existing = conn.execute("SELECT id, status FROM anfragen WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
        if existing:
            return 200, {
                "anfrage_id": existing["id"],
                "status": existing["status"],
                "duplikat": True,
                "hinweis": "Bereits verarbeitet (Idempotency-Key erkannt).",
            }

    kunde = conn.execute("SELECT id FROM kunden WHERE id = ?", (payload["kunde_id"],)).fetchone()
    if not kunde:
        raise WebhookValidierungsFehler(f"Unbekannte kunde_id: {payload['kunde_id']}")

    vertrag = conn.execute("SELECT id FROM vertraege WHERE kunde_id = ? LIMIT 1", (payload["kunde_id"],)).fetchone()
    anfrage_id = f"ANF-WH-{uuid.uuid4().hex[:6].upper()}"
    code = str(payload["stoerungscode"]).upper()
    kategorie, prioritaet = stoerung_klassifizieren(code, payload)
    betreff = f"Webhook-Störung {code} ({payload['anlage_id']})"

    conn.execute(
        "INSERT INTO anfragen (id, kunde_id, vertrag_id, quelle, betreff, text, kategorie, prioritaet, status, idempotency_key, erstellt_am) "
        "VALUES (?, ?, ?, 'webhook', ?, ?, ?, ?, 'neu', ?, ?)",
        (
            anfrage_id,
            payload["kunde_id"],
            vertrag["id"] if vertrag else None,
            betreff,
            str(payload["meldung"]),
            kategorie,
            prioritaet,
            idempotency_key,
            datetime.now(timezone.utc).isoformat(),
        ),
    )
    conn.commit()
    audit_schreiben(conn, "webhook", "stoerung_angelegt", anfrage_id, "erfolg", {"code": code})
    return 201, {
        "anfrage_id": anfrage_id,
        "status": "neu",
        "prioritaet": prioritaet,
        "duplikat": False,
    }
