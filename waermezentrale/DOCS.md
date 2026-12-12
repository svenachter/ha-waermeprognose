# Wärmezentrale

Regelt die Umschichtung vom BHKW-Speicher in den WP-Speicher nach `SPEZIFIKATION.md` und setzt den
BHKW-Fahrplan von PROPENS über die BR18 um.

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

## BHKW (BR18)
PROPENS schreibt `input_boolean.propens_bhkw_anforderung` (Fahrplanblock) und
`input_number.propens_bhkw_sollwert` (50–100 %). Die App macht daraus einen der drei Befehle:

| Befehl | Steuerwort (Reg. 109) | Wann |
|---|---|---|
| `lokal` | 0 | Störung, kein Automatikbetrieb, PROPENS-Heartbeat > 5 min, keine Vorgabe, Kill-Switch, App beendet |
| `aus` | Bit 0 | kein Fahrplanblock, Mindestpause, Neustartverzögerung, Speicher voll |
| `ein` | Bit 0 + 2 (+ 6 + 7, Reg. 111 = % × 10 bei < 100 %) | Fahrplanblock, Mindestlaufzeit, Notstart oben < 55 °C bis ≥ 65 °C |

Unter Fernsteuerung (Bit 0) ist die Pufferlogik des Panels aus, deshalb liegt der Notstart in der App.

**betrieb**
- `schatten` (Standard): entscheidet aus den HA-Entitäten, keine Modbus-Verbindung.
- `aktiv`: liest jede Sekunde Reg. 0–108 und schreibt Reg. 109–119 mit dem Handshake-Echo.
  Voraussetzungen: BR18 in Modus 3 (Senden und Empfangen, Passwort-Level 3/4), Verhalten bei
  Störung 95 mit KW Energie geklärt, und der `modbus:`-Block `bhkw` in HA geprüft (zweiter Client).
