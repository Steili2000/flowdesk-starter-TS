# Störungscodes Smart-Meter-Gateway SMG-4

## SM-12 – Keine Messwertübertragung (LED blinkt orange)
- **Priorität / Kategorie:** `hoch` / `stoerung`
- **Bedeutung:** Das LTE-Funkmodul verliert die Verbindung zum Messstellen-Server oder die SIM-Sitzung hängt.
- **Erstdiagnose per Fernwartung:** Ja, Fernwartung ist möglich, sofern die LAN-Diagnoseschnittstelle aktiv ist. Ein kontrollierter Remote-Neustart behebt 70 % der Fälle innerhalb von 10 Minuten.
- **Ersatzteil bei Hardwaredefekt:** `NW-SMG-MOD4` (LTE-Funkmodul für Smart-Meter-Gateway, 210 EUR).
- **Wichtig:** Zählergehäuse ist verplombt – Kundschaft darf die Plombe niemals selbst brechen!

## SM-27 – Zertifikatsablauf
- **Priorität / Kategorie:** `hoch` / `wartung`
- **Bedeutung:** TLS-Gerätezertifikat läuft in weniger als 14 Tagen ab. Erneuerung erfolgt automatisiert über das Nordwerk-Management-Portal im Wartungsfenster.

## So beschreiben Kunden es in Mails
- **Bei `SM-12`:** „Zähler blinkt orange“, „Im Energieportal fehlen seit gestern alle Werte / Portal bleibt leer“, „Unser Stromzähler im Technikraum sendet keine Zählerstände mehr“.
- **Bei `SM-27`:** „Warnung zu ablaufendem Sicherheitszertifikat am Gateway“, „Portal meldet fällige TLS-Zertifikatserneuerung“.

## Erste-Hilfe-Schritte (was der Kunde sofort sicher prüfen darf)
- Sichtprüfung von außen ohne das Gehäuse zu öffnen: LED-Farbe und Blinkmuster ablesen (orange blinkend = `SM-12`) und Anlagen-ID (z. B. `SMG-4-BS2`) durchgeben.
- Prüfen, ob das externe LAN-Diagnosekabel fest im Netzwerk-Switch steckt und der Technikraum stabil mit Strom versorgt ist, damit Nordwerk per Fernwartung zugreifen kann.
- Kurz prüfen, ob im Gebäude eine allgemeine Mobilfunk- oder Internetstörung vorliegt, und den Befund an das Service-Team melden.

## Streng verboten (Sicherheit)
- Die amtliche Plombe am Zählergehäuse darf **niemals** gebrochen, gelöst oder beschädigt werden (Verlust der Eichzulassung und Manipulationsalarm)!
- Keine eigenmächtige Demontage von SIM-Karte, LTE-Antenne oder Funkmodul `NW-SMG-MOD4`.
- Niemals die Zähler-Stromversorgung eigenständig abklemmen oder das verplombte Gehäuse aufschrauben.
