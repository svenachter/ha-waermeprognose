# Wärmezentrale

Regelt die Umschichtung vom BHKW-Speicher in den WP-Speicher nach `SPEZIFIKATION.md`.
Später kommt die BHKW-Ansteuerung (BR18, Modbus mit Handshake) dazu.

## Betrieb
- **schatten** (Standard): rechnet alle 30 s, schaltet nichts. Der Sensor zeigt, was die App tun würde,
  und vergleicht das mit dem tatsächlichen Pumpenzustand (`vergleich_24h`).
- **aktiv**: schaltet `switch.technikraum_grundfos_gateway_pumpe`, stellt vor dem Start Regelart und
  Förderstrom (0,3 m³/h) ein. Beim Beenden der App: Pumpe Stopp (und WW-Soll 52 °C, falls aktiviert).
  Vor dem Umschalten in `automation.umschichtung_sicherheitsstopp` den Heartbeat
  `sensor.waermezentrale_heartbeat` überwachen lassen.

## Freigabe (von PROPENS)
`input_select.umschichtung_freigabe`: `Aus`, `Nur WW`, `WW + HZ`, `WW + HZ + Verdrängung`, `Manuell`
(App schaltet nichts). Fehlt die Entität, gilt die Option `freigabe_default`.
Optional: `bhkw_start_planned` (Fahrplan-Start in ≤ 2 h → Reservegrenze 50 °C), `kill_switch`,
`pv_surplus` (Signal von PROPENS statt der Ersatzlogik aus Netz-, Batterie- und PV-Leistung).

## Sensoren
- `sensor.waermezentrale_umschichtung`: `WW`, `HZ` oder `aus`; Attribute Grund, Betriebspunkt,
  HZ-Ziel, WW-Soll, Sperren, Laufzeit, Pause, Vergleich 24 h.
- `sensor.waermezentrale_heartbeat`

## Schwellen
Alle Werte aus der Spezifikation sind Vorgaben (`app/umschichtung.py`, Klasse `Params`) und lassen sich
unter `params` einzeln überschreiben, z. B. `hz_offset_k: 2`.
