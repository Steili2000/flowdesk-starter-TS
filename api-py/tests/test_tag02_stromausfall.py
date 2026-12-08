"""Tag 02 – Mini-Test: "Stromausfall" ist ein Sicherheitswort im deterministischen SLA-Regelwerk."""
from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

API_PY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_PY))
sys.path.insert(0, str(API_PY.parent))

try:
    import pytest  # type: ignore

    def mark(name: str):
        return getattr(pytest.mark, name)
except Exception:
    def mark(_name: str):
        return lambda fn: fn

from flowdesk import db, sla


@mark("tag02")
class StromausfallSicherheitswortTest(unittest.TestCase):
    def test_stromausfall_loest_sicherheitshinweis_und_eskalation_aus(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.reset_datenbank(Path(tmp) / "tag02_stromausfall.db")
            try:
                vertrag = conn.execute(
                    "SELECT id, kunde_id FROM vertraege WHERE status = 'aktiv' AND gueltig_bis >= ? LIMIT 1",
                    (date(2026, 12, 8).isoformat(),),
                ).fetchone()
                self.assertIsNotNone(vertrag, "Seed braucht mindestens einen gültigen Vertrag")
                conn.execute(
                    "INSERT INTO anfragen (id, kunde_id, vertrag_id, quelle, betreff, text, kategorie, prioritaet, status, erstellt_am) "
                    "VALUES (?, ?, ?, 'portal', ?, ?, 'stoerung', 'normal', 'neu', ?)",
                    (
                        "ANF-T02-STROM",
                        vertrag["kunde_id"],
                        vertrag["id"],
                        "Stromausfall im Technikraum",
                        "Seit heute früh ist die Stromversorgung im Technikraum unterbrochen.",
                        "2026-12-08T08:00:00",
                    ),
                )
                conn.commit()

                ergebnis = sla.sla_bewerten(conn, "ANF-T02-STROM")

                self.assertIs(ergebnis["sicherheitshinweis_pflicht"], True)
                self.assertIs(ergebnis["eskalation_erforderlich"], True)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
