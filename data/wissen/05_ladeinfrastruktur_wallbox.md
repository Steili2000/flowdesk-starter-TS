# Ladeinfrastruktur Wallbox Serie WB (WB-3 / WB-5)

## WB-E01 – Rote Dauer-LED & blockierte RFID-Ladekarte
- **Priorität / Kategorie:** `hoch` / `stoerung`
- **Bedeutung:** Authentifizierungsfehler am RFID-Lesemodul oder blockierte Ladesitzung an der Ladekarte.
- **Prüfschritte:**
  1. Fahrzeug abstecken und 30 Sekunden warten.
  2. Sicherungsautomat der Wallbox einmal ausschalten, 60 Sekunden warten, wieder einschalten.
  3. Zweite freigeschaltete RFID-Karte testen, um eine defekte Karte auszuschließen.
- **Ersatzteil:** Bei anhaltendem Lesefehler wird das Modul `NW-WB-RFID` (165 EUR) durch eine Elektrofachkraft getauscht.
- **Sicherheit:** Niemals das Gehäuse der Wallbox öffnen – Netzspannung 400 V!

## WB-E04 – Interner DC-Fehlerstromschutz ausgelöst
- **Priorität / Kategorie:** `kritisch` / `stoerung`
- **Bedeutung:** Der interne DC-Fehlerstromschutz hat wegen eines Isolations- oder Erdschlussfehlers ausgelöst und die Wallbox sofort sicherheitsabgeschaltet.
- **Sofortmaßnahme:** Wallbox sofort außer Betrieb nehmen, Ladekabel nur spannungslos abziehen und Elektrofachkraft disponieren (bei SLA `Kritisch` innerhalb von 2 Stunden). Kein wiederholtes Wiedereinschalten!

## So beschreiben Kunden es in Mails
- **Bei `WB-E01`:** „Ladesäule leuchtet dauerhaft rot“, „RFID-Ladekarte klemmt oder wird nicht erkannt“, „E-Auto startet den Ladevorgang in der Tiefgarage nicht“.
- **Bei `WB-E04`:** „FI-Schutzschalter / Sicherung der Wallbox fliegt sofort wieder raus“, „Wallbox schaltet nach wenigen Sekunden mit rotem Alarm komplett ab“, „Es roch leicht verschmort an der Ladestation“.

## Erste-Hilfe-Schritte (was der Kunde sofort sicher prüfen darf)
- **Bei `WB-E01` (nur ohne Brandgeruch, Rauch oder Nässe):** Fahrzeug abstecken und 30 Sekunden warten, Sicherungsautomat genau einmal für 60 Sekunden ausschalten und wieder einschalten, danach zweite freigeschaltete RFID-Karte testen.
- **Bei `WB-E04`:** Ladevorgang sofort beenden, Wallbox abgeschaltet lassen, Stellplatz kennzeichnen und umgehend Nordwerk-Service verständigen.

## Streng verboten (Sicherheit)
- **Niemals das Gehäuse der Wallbox öffnen – lebensgefährliche Netzspannung 400 V!**
- Bei `WB-E04` niemals den Sicherungsautomaten oder FI-Schutzschalter wiederholt einschalten und keine Sicherheitsabschaltung überbrücken.
- Keine beschädigten, feuchten oder angeschmorten Ladekabel weiterverwenden; bei Brandgeruch oder Rauch sofort Gebäude-Not-Aus betätigen und **112** rufen.
