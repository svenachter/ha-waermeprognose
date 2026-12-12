# Changelog

## 0.2.0
- BHKW-Ansteuerung über die BR18 (Spezifikation Abschnitt 6, BR06-Modbus-Handbuch Kap. 2.6/4.5):
  Befehle LOKAL (Panelbetrieb), AUS (Fernsteuerung ohne Anforderung), EIN (Startanforderung,
  bei Sollwert < 100 % Gleitwert über Bus). Notstart Puffer oben < 55 °C bis ≥ 65 °C, Mindestlauf-
  und Mindestpause, Stopp bei vollem Speicher, Rückfall auf LOKAL bei Störung, fehlendem
  Automatikbetrieb, PROPENS-Ausfall und Kill-Switch. Fehler werden nie quittiert, Automatikbetrieb
  wird nie per Bus eingeschaltet.
- Modbus-Treiber mit Handshake-Echo im Sekundentakt (Reg. 108 → 119, Funktion 16 auf 109–119);
  beim Beenden dreimal LOKAL. Getestet gegen einen simulierten BR18-Slave.
- Standard: Schattenbetrieb (`sensor.waermezentrale_bhkw`), keine Modbus-Verbindung.

## 0.1.0
- Umschichtung BHKW-Speicher → WP-Speicher nach `SPEZIFIKATION.md` (Stand 09.12.2026):
  Modus WW mit Vorrang, Modus HZ (Zweipunkt auf die Heizzone, Betriebspunkt A/B), Mindestlauf- und
  Pausenzeiten, 110-min-Grenze, PV-Vorrang, WW-Soll-Logik (§3, standardmäßig nicht geschrieben).
- Schattenbetrieb als Standard: rechnet alle 30 s, veröffentlicht `sensor.waermezentrale_umschichtung`
  und protokolliert, schaltet nichts. Vergleich Entscheidung ↔ Ist über 24 h im Sensor.
