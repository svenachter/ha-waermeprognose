# Changelog

## 0.1.0
- Umschichtung BHKW-Speicher → WP-Speicher nach `SPEZIFIKATION.md` (Stand 09.12.2026):
  Modus WW mit Vorrang, Modus HZ (Zweipunkt auf die Heizzone, Betriebspunkt A/B), Mindestlauf- und
  Pausenzeiten, 110-min-Grenze, PV-Vorrang, WW-Soll-Logik (§3, standardmäßig nicht geschrieben).
- Schattenbetrieb als Standard: rechnet alle 30 s, veröffentlicht `sensor.waermezentrale_umschichtung`
  und protokolliert, schaltet nichts. Vergleich Entscheidung ↔ Ist über 24 h im Sensor.
