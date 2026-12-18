# Mein Projekt-Backlog (wächst ab Tag 01 mit)

Sammle hier ab Tag 01 drei realistische Ideen für dein eigenes Abschlussprojekt in Woche 4. Ergänze die Spalten an den jeweiligen Kurstagen!

| # | Idee & reales Problem | Zielgruppe / Rollen | KI-Aufgabe & Wissen (ab Tag 04/06) | Kontrollpunkte & Risiko (ab Tag 08/14) |
|---|---|---|---|---|
| 1 | *(Korrektur-Assistent für die Verlagsproduktion):* Sortiert und prüft Autoren- und Redaktionskorrekturen für Schulbücher und bereitet sie zur Umsetzung vor. |  Mediengestalter:in / Setzer:in, Redaktion / Lektorat, Autor:in, Herstellung / Projektleitung | Die KI liest eingehende Korrekturen aus, ordnet jede einer Kategorie zu (Tippfehler, Zeichensetzung, inhaltliche Änderung, Formel, Bild/Grafik) und prüft sie per RAG gegen die Haus- und Satzregeln des Verlags. Einfache Korrekturen bekommen einen konkreten Umsetzungsvorschlag, inhaltliche oder unklare Änderungen gehen zur Freigabe an die Redaktion. n8n verteilt die Aufgaben und protokolliert den Status. | |
| 2 | *(Druckfreigabe-Agent):* Prüft Druckdaten (z. B. Flyer-PDFs) technisch und inhaltlich, bevor sie in die Druckerei gehen. | Gestalter:in / Agentur, Kund:in / Auftraggeber, Druckerei / Druckvorstufe | Der Code prüft die technischen Werte (Beschnitt, Auflösung, Farbraum, eingebettete Schriften). Die KI prüft den Inhalt: Rechtschreibung, Pflichtangaben wie Impressum oder Grundpreis und den Abgleich mit den Vorgaben der Druckerei per RAG. Das Ergebnis ist ein Ampel-Bericht mit markierten Problemstellen. Erst nach menschlicher Freigabe ("Druck freigeben") leitet n8n die Daten an die Druckerei weiter. | |
| 3 | *(Rufbus Disposition):* Nimmt Fahrtwünsche für einen Rufbus entgegen, prüft sie gegen die Betriebsregeln und bereitet die Disposition vor. | Kleine Verkehrsbetriebe und Gemeinden mit On-Demand-Angebot, deren Disponent:innen und Fahrgäste. | Die KI liest aus dem freien Text Abholort, Ziel, Wunschzeit und Personenzahl aus und prüft die Fahrt gegen die Regeln (Bedienzeit, Bediengebiet, freie Plätze). Fragen von Fahrgästen zu Fahrplan, Preisen und Ablauf beantwortet sie per RAG über die Betriebsinfos mit Quellenangabe. Passt alles, wird die Fahrt vorgeschlagen; Grenzfälle (außerhalb des Gebiets, ausgebucht, unklare Angaben) gehen zur Freigabe an die Disposition. n8n verschickt Bestätigungen und informiert die Fahrer:innen. | |

# Mein Abschlussprojekt-Steckbrief (Stand Woche 2 · stand/woche2)

## 1. Gewählte Richtung & Problemkern in 2 Sätzen
- **Option:** [x] Eigene Praxis-Idee  |  [ ] FlowDesk-Ausbau  |  [ ] Referenz-Blueprint
- **Arbeitstitel:** WEARABLE ART – vom Bildordner zum freigegebenen Shirt
- **Welchen konkreten Ablauf erleichtert mein Projekt?** In meinem Bildordner liegen Entwürfe, freigestellte Grafiken und Shirt-Fotos, die ich nur über Dateinamen wiederfinde. Ein lokaler KI-Agent beschreibt Motive und übersetzt freie Suchfragen („Wo sehe ich Krabben?“) in Filter, damit ich die richtige Druckvorlage schnell finde und freigebe.
- **Sichtbarer Durchstich:**
  - **Eingang (vorne rein):** Bilder oder Ordner in der Galerie auswählen (PNG/JPEG)
  - **Ausgang (hinten sichtbar raus):** Motiv mit WA-ID und Merkmalen im SQLite-Katalog, Treffer in der internen Galerie, freigegebenes Shirt in der Shop-Demo

## 2. Mein Haustyp (Architektur-Wahl nach Aufgabenkomplexität)
- [ ] **Holz-Almhütte:** nur für den Import (feste Regeln, SHA-256, keine KI-Kosten)
- [x] **Stein-Bungalow (1 Agent mit lokalem Modell über Ollama):** Ein Agent mit zwei Aufgaben – Titel/Merkmale zur Vorschau vorschlagen und Suchfragen in Filter übersetzen. n8n steuert die lokalen Dienste und prüft die KI-Antworten.
- [ ] **Bauernhof:** erst sinnvoll, wenn ein zweiter Agent falsche Zuordnungen unabhängig erkennt und die Nacharbeit messbar verkürzt – für den Kurs nicht nötig.

## 3. Mein Sicherungskasten & Haustürschloss (Defense in Depth)
- **Geplante Schutzschichten in meinem Haus:**
  - [x] **Schicht 1 (Eingangsprüfung):** Importdienst prüft PNG/JPEG, erkennt Duplikate per SHA-256, prüft jede Kopie; bei abweichender Prüfsumme stoppt der Import für diese Datei.
  - [x] **Schicht 2 (Least Privilege):** Originalordner bleibt schreibgeschützt; der Agent erhält nur eine Vorschau; direkte Filter greifen ohne KI auf SQLite zu; Shop-Besucher haben keinen Zugriff auf Import oder Bildarchiv.
  - [ ] **Schicht 3 (Isolierter Vier-Augen-Critic):** nicht geplant (siehe Haustyp)
  - [x] **Schicht 4 (Schema-Wächter):** n8n prüft das Antwortformat des Agenten; nach zwei weiteren Fehlversuchen bleibt die Analyse offen; die Katalog-API prüft Anfragen, bevor sie speichert.
- **Mein Haustürschloss (Menschliche Freigabe / HITL):** Nur ich gebe jede Version einzeln für den Shop frei (Rechte, Druckvorlage, Mockup). Ein Favorit allein bleibt intern. Fehlt der geprüfte Druckmaster oder sind Rechte offen, bleibt das Shirt gesperrt. Neue Merkmalsbegriffe bestätige ich vor der Übernahme.
- **Meine Rauchmelder (Observability):** 
  - Spans (Vorschlag): 1_import → 2_agent_analyse → 3_katalog_speichern → 4_suche → 5_freigabe
  - Gold-Testfälle (Vorschlag): „Wo sehe ich Krabben?“ findet „Future Crab“ · identische Datei wird als Duplikat erkannt · Shirt ohne Druckmaster bleibt gesperrt

## 4. Meine 3 schlanken Ausbaustufen für Woche 3 & Woche 4
1. **Durchstich v0 (klein & lauffähig):** Ordner auswählen → Importdienst mit SHA-256 → geprüfte Kopie im Arbeitsarchiv + Eintrag mit WA-ID in SQLite → sichtbar in der internen Galerie.
2. **Kernnutzen v1 (Wissen / Werkzeuge):** Agent über Ollama schlägt Titel und Merkmale vor; Merkmalskatalog mit Synonymen („Crab“ = „Krabbe“); freie Suchfragen werden in Filter übersetzt.
3. **Härtung v2/v3 (Sicherungskasten & Gate):** Freigabe je Version + Sperrregeln, Shop-Demo nur mit freigegebenen Produkten, optional ComfyUI/BiRefNet-Masken (Kantenprüfung auf Weiß und Schwarz), kleines Qualitäts-Gate mit den Gold-Testfällen.