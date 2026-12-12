# HEMS-Modul „Umschichtung BHKW → WP-Speicher“

Stand: 09.12.2026 · Grundlage: Tests vom 30.11./04.12./08.12., manueller Betrieb 04.–08.12., Modulationsversuch 09.12. und Verbrauchsdaten 10.11.–08.12.2026

## 1. Ziel und Rollenverteilung

- **BHKW-Speicher (3000 l, bis 85 °C)** liefert Wärme an den WP-Speicher (Sailer 1050 l), und zwar in zwei Betriebsarten:
  - **Modus WW:** Warmwasserzone laden (Abschnitt 4).
  - **Modus HZ:** Heizzone auf konstanter Temperatur halten, im Parallelbetrieb mit der WP (Abschnitt 5).
- **Wärmepumpe (Lambda EU20L)** läuft **autonom auf ihrer eigenen Regelung** (Heizkurve, eigene Modulation, eigene Ein-/Ausschaltlogik). Das HEMS schreibt ihr keine Leistung vor; ihre Leistung wird nur **indirekt über die Umschichtpumpe** beeinflusst (Abschnitt 5, „Verhalten der Lambda“). Beim Warmwasser ist sie nur **Backup**.
- **HEMS** entscheidet über Modus, Start/Stopp und Förderstrom der Umschichtpumpe sowie über den WW-Sollwert der Lambda.
- **HEMS** plant außerdem die Laufzeiten des BHKW nach Strompreis und CO₂-Intensität (Abschnitt 6). Erzeugung (BHKW-Fahrplan) und Verteilung (Umschichtung) sind getrennte Regelebenen; der 3000-l-Speicher entkoppelt sie.
- **Home Assistant** enthält nur die unabhängige Absicherung (`automation.umschichtung_sicherheitsstopp`), siehe Abschnitt 8.

Beide Modi nutzen dieselbe Pumpe und denselben Einspeisepunkt (Anschluss 2, ca. 170 cm). Der Unterschied liegt nur im Regelziel: Im Modus HZ wird die Warmwasserzone automatisch mitgeladen.

## 2. Ein- und Ausgänge (Entity-IDs)

### Eingänge

| Größe | Entity | Hinweis |
|---|---|---|
| BHKW-Speicher oben | `sensor.bhkw_br18_puffer_oben` | Fühler der BR18 |
| BHKW-Speicher 4 Höhen | `sensor.puffer_oben`, `sensor.puffer_mitte_oben`, `sensor.puffer_mitte_unten`, `sensor.puffer_unten` | UVR16x2 |
| BHKW Motor läuft | `binary_sensor.bhkw_motor_lauft` | |
| BHKW Leistungsbegrenzung Rücklauf | `binary_sensor.bhkw_leistungsbegrenzung_rucklauf` | Speicher ist voll |
| Warmwasserzone | `sensor.eu20l_boil1_actual_high_temperature` | `…_low_temperature` liefert identische Werte (nur ein Fühler) |
| WW-Soll Lambda | `climate.eu20l_boil1_hot_water` (Attribut `temperature`) | 25–65 °C, Schritt 0,5 |
| Heizzone WP-Speicher | `sensor.eu20l_buff1_actual_high_temperature` | sitzt in der Heizzone, nicht oben im Speicher |
| WP-Rücklauf | `sensor.eu20l_hp1_return_line_temperature` | `sensor.eu20l_buff1_actual_low_temperature` ist **derselbe Messwert** |
| WP-Heizleistung | `sensor.eu20l_hp1_actual_heating_capacity` | kW, zur Erfolgskontrolle |
| HK-Vorlauf-Soll | `sensor.eu20l_hc1_target_temp_flow_line`, `…hc2…`, `…hc3…` | Soll aus Heizkurve (HK4 Lüftung aus) |
| HK-Vorlauf-Ist | `sensor.eu20l_hc1_flow_line_temperature`, `…hc2…`, `…hc3…` | |
| WP-Betrieb | `sensor.eu20l_hp1_operating_state` | `CH`, `DHW`, `DEFROST`, `STBY-FROST`, `TIME-BLOCK` … |
| WP-Fehler | `sensor.eu20l_hp1_error_number` | 0 = ok; 31 = Rücklauftemperatur außerhalb Grenzen; 72 = Meldung bei jedem Abtauen |
| Pumpe verbunden | `binary_sensor.technikraum_grundfos_gateway_verbunden` | |
| Pumpe Förderstrom | `sensor.technikraum_grundfos_gateway_forderstrom` | m³/h |
| Pumpe Wassertemperatur | `sensor.technikraum_grundfos_gateway_wassertemperatur` | = Einspeisetemperatur (BHKW-Wasser) |
| BHKW Ampel / Begründung | `sensor.bhkw_ampel`, `sensor.bhkw_ampel_begrundung` | Deckungsbeitrag-Bewertung, bereits vorhanden |
| BHKW bestes Startfenster | `sensor.bhkw_bestes_startfenster` | Vorschau `input_number.bhkw_vorschau` (12 h) |
| BHKW Leistung elektrisch | `sensor.bhkw_br18_leistung_elektrisch` | ca. 7,5 kW bei Volllast |
| BHKW Gasverbrauch | `sensor.bhkw_br18_kraftstoffverbrauch` | ca. 29 kWh/h bei Volllast |
| BHKW Störung / Neustartverzögerung | `binary_sensor.bhkw_storung`, `binary_sensor.bhkw_neustartverzogerung_aktiv` | |
| BHKW Anforderung steht an | `binary_sensor.bhkw_anforderung_steht_an` | Rückmeldung der externen Anforderung |
| BHKW Speicher Wärmeverlust | `sensor.bhkw_speicher_warmeverlust` | W |
| Netz-CO₂-Intensität | `sensor.aussenbereich_nw_electricity_maps_co2_intensitat` | g/kWh, Durchschnittswert |
| Strompreisprognose | `sensor.energy_price_forecast_eu_de_*` | Day-Ahead, Horizont 48 h |
| Außentemperatur | `sensor.eu20l_ambient_temperature_1h` | maßgeblich; BHKW-Fühler wird nicht verwendet |

### Ausgänge

| Stellgröße | Entity / Aktion |
|---|---|
| Pumpe Auto/Stopp | `switch.technikraum_grundfos_gateway_pumpe` (`switch.turn_on` / `switch.turn_off`) |
| Regelart (einmalig) | `select.technikraum_grundfos_gateway_regelart_einstellen` = `Konstanter Förderstrom` |
| Förderstrom-Soll | `number.technikraum_grundfos_gateway_sollwert_forderstrom` (0,1–3,5 m³/h, Schritt 0,1) |
| WW-Soll Lambda | `climate.set_temperature` auf `climate.eu20l_boil1_hot_water` |
| BHKW externe Anforderung | Modbus BR18 (HEMS direkt), BHKW im Automatikbetrieb |

## 3. WW-Vorrang (WW-Sollwert der Lambda)

> **Aktueller Betrieb bis Ende Februar 2027:** WP-Warmwasser steht auf manuell, Warmwasser kommt ausschließlich vom BHKW. Das BHKW startet derzeit automatisch, wenn sein Speicher oben unter 60 °C fällt (wird mit dem BHKW-Fahrplan auf Notstart < 55 °C umgestellt, Abschnitt 6). `automation.warmwasser_warnung_bhkw_ausfall` meldet BHKW-Störung oder BHKW-Speicher oben < 55 °C (30 min). Die folgende Sollwert-Logik gilt erst nach dem Versetzen des Lambda-Fühlers.

| Zustand | Bedingung | WW-Soll Lambda |
|---|---|---|
| **BHKW-Vorrang** | BHKW oben ≥ 57 °C | **45 °C** (WP nur Backup) |
| **WP-Normal** | BHKW oben < 54 °C, oder Pumpe nicht verbunden, oder Modul deaktiviert | **52 °C** |

- Nur bei Zustandswechsel schreiben (Hysterese 54/57 °C), nicht zyklisch.
- Beim Deaktivieren des Moduls, bei Kill-Switch und beim Heartbeat-Fallback immer **52 °C** zurückschreiben.
- Beobachtung: Die Lambda lädt WW zeitgesteuert (ca. 08:00 und 17:30). Mit 45 °C Soll entfallen diese Ladungen, solange die Umschichtung die Zone über 45 °C hält.

## 4. Modus WW – Warmwasserzone laden

Zykluszeit 30–60 s. **Modus WW hat Vorrang vor Modus HZ.**

### Gemeinsame Freigabe (gilt für beide Modi)

| Bedingung | Wert |
|---|---|
| Pumpe verbunden | `on` |
| WP lädt gerade kein Warmwasser | Betrieb ≠ `DHW` |
| WP ohne Fehler | Fehlernummer 0 oder 72 |
| Mindestpause seit letztem Stopp | 10 min (Modus WW) bzw. 5 min (Modus HZ) |

### Zusätzliche Freigabe Modus WW

| Bedingung | Wert |
|---|---|
| BHKW oben ausreichend warm | EIN ≥ 57 °C, AUS < 54 °C |
| PV-Überschuss für die WP | nicht vorhanden (Logik im HEMS vorhanden) |

### Start (eines erfüllt)

| Anlass | Bedingung |
|---|---|
| Warmwasser zu kalt | Warmwasserzone < 46 °C |
| Überlauf (BHKW-Speicher voll, BHKW läuft) | `bhkw_motor_lauft` = on **und** `bhkw_leistungsbegrenzung_rucklauf` = on |

Förderstrom-Soll im Modus WW: **0,3 m³/h** (= Mindestdrehzahl, siehe Abschnitt 7).

### Normaler Stopp (nach Mindestlaufzeit 10 min)

| Anlass | Bedingung |
|---|---|
| Warmwasser fertig | Warmwasserzone (Lambda-Fühler) ≥ 58 °C |
| Wärme rutscht in die Heizzone | Heizzone > 38 °C (nur Modus WW; danach darf Modus HZ übernehmen, sobald dessen Bedingungen erfüllt sind) |
| Freigabe entfällt | siehe oben |
| Maximale Laufzeit | 45 min |

## 5. Modus HZ – Heizzone konstant halten (Parallelbetrieb)

### Prinzip

Die Pumpe liefert an ihrer Mindestdrehzahl je nach Hydraulik **0,55–0,75 m³/h**, also bei ca. 55 °C Einspeisung und ca. 29 °C Heizzone rund **16–17 kW**. Das liegt über der aktuellen Heizlast. Ein stetiges Herunterregeln ist ohne Strangregulierventil nicht möglich (Versuch 09.12.: Soll 0,4 und 0,3 m³/h → Ist unverändert 0,55 m³/h bei 1650 U/min; siehe Abschnitt 7).

Die Regelung erfolgt daher als **Zweipunktregelung (Takten) auf den Heizzonen-Fühler**. Die WP folgt weiter ihrer Heizkurve und regelt bei warmer Heizzone selbst herunter (09.12.: 9,0 → 6,6 kW, COP stabil ≈ 5,6, alle Heizkreise am Soll).

### Sollwert Heizzone

```
HZ_Ziel  = max(Soll-VL HK1, HK2, HK3) − 3 K        (Parameter Offset, Default 3 K)
Pumpe EIN  wenn Heizzone < HZ_Ziel − 1 K
Pumpe AUS  wenn Heizzone > HZ_Ziel + 1 K
```

Beispiel 09.12.: max. Soll-VL 33,2 °C → HZ_Ziel 30,2 °C → EIN < 29,2 °C, AUS > 31,2 °C.
Begründung: Bei Heizzone 28,3–30,5 °C lagen alle Heizkreise am Soll. Den Offset nach einigen Tagen Betrieb anhand der Abweichung Ist/Soll-VL nachjustieren (Heizkreise unter Soll → Offset verkleinern).

### Zusätzliche Freigabe Modus HZ

| Bedingung | Wert | Zweck |
|---|---|---|
| WP im Heizbetrieb | Betrieb = `CH` (oder Standby mit aktiver Heizanforderung) | kein Laden im Sommer/bei Heizpause |
| BHKW-Reserve | `sensor.puffer_mitte_oben` EIN ≥ 58 °C, AUS < 55 °C | Speicher nicht leer fahren; WW-Reserve oben bleibt erhalten |
| Einspeisung lohnt | Pumpe Wassertemperatur − Heizzone ≥ 15 K (nach 6 min Laufzeit prüfen) | Kaltfront erreicht, Abbruch |
| PV-Überschuss für die WP | nicht vorhanden | PV-Strom hat Vorrang vor BHKW-Wärme |
| WP-Rücklauf | < 31 °C zum Start | |

### Stopp Modus HZ

| Anlass | Bedingung | Mindestlaufzeit |
|---|---|---|
| Heizzone erreicht | Heizzone > HZ_Ziel + 1 K | 10 min |
| WP-Rücklauf steigt | WP-Rücklauf > 32 °C | sofort |
| BHKW-Reserve erschöpft | `puffer_mitte_oben` < 55 °C | sofort |
| Freigabe entfällt | siehe oben | sofort |
| Laufzeit | 110 min durchgehend → 5 min Pause erzwingen | HA stoppt hart bei 120 min |

Förderstrom-Soll im Modus HZ: **0,3 m³/h** (Mindestdrehzahl).

### Hinweise zum Takten

- Transportverzug ca. 5–6 min: Die Heizzone reagiert erst nach dem Start. Deshalb Mindestlaufzeit 10 min und Mindestpause 5 min, sonst schwingt die Regelung.
- **Starts der WP beobachten** (Kennzahl pro Tag). Fällt die WP-Leistung im Parallelbetrieb unter ihre Mindestmodulation, geht sie in Standby. Das ist gewollt, solange daraus kein Kurztakten (< 10 min Laufzeit) wird. Andernfalls Offset um 1 K erhöhen.
- **BHKW-Nachladen:** Das BHKW startet erst bei oben < 60 °C. Im Modus HZ fällt die Kaltfront schnell (09.12.: Mitte unten 59,8 → 47,2 °C in 10 min). Die Reserve-Grenze an `puffer_mitte_oben` verhindert, dass oben die WW-Reserve aufgebraucht wird.
- **Wirtschaftlichkeit:** BHKW-Wärme ≈ 1,7 ct/kWh bei Eigenverbrauch des Stroms, WP-Wärme ≈ 4,2 ct/kWh (COP 5,6, 23,35 ct Strom). Der Modus HZ lohnt, solange der BHKW-Strom selbst verbraucht wird. Bei Netzeinspeisung (≈ 6–7 ct Wärme) nur fahren, wenn der BHKW-Speicher ohnehin voll ist (Überlauf).

### Verhalten der Lambda (indirekte Leistungsregelung)

Die Lambda bleibt vollständig in ihrer eigenen Regelung. Sie moduliert ihre Verdichterleistung nach Heizkurve und Rücklauftemperatur und kennt die Umschichtung nicht. Das HEMS greift **nicht** in Sollwerte, Sperrzeiten oder Leistungsvorgaben der Lambda ein. Die einzige Stellgröße ist die Umschichtpumpe: Sie hebt die Temperatur in der Heizzone und damit den WP-Rücklauf, worauf die Lambda von selbst herunterregelt.

**Beobachtung 09.12.2026 (Außentemperatur −0,7 °C, WW-Bereitung aus):**

| Zeit | Umschichtung | Heizzone | WP-Rücklauf | WP-Leistung therm. | WP el. | COP |
|---|---|---|---|---|---|---|
| vor 08:12 | aus | 27,3 °C | 30,2 °C | ≈ 9–10 kW (nach Abtauung) | – | – |
| 08:12–08:45 | 1,2 m³/h, ca. 57 °C | 26 → 28,7 °C | 26 → 27,8 °C | 9,3–9,7 kW (keine Reaktion) | 1,7 kW | ≈ 5,6 |
| 09:05–09:15 | 0,55 m³/h | 28,3 → 28,6 °C | 27,7 °C | 8,9 → 8,3 kW | 1,5 kW | ≈ 5,6 |
| 09:30–09:58 | 0,55 m³/h | 30,5 → 34,6 °C | 28,8 → 32,6 °C | 6,6 → **6,1–6,4 kW** (Untergrenze) | 1,2–1,25 kW | ≈ 5,0 |

Erkenntnisse:

1. **Verzögerung 10–30 min:** Die Lambda reagiert erst, wenn die Wärmefront die Heizzone und den WP-Rücklauf (Anschluss 9, ca. 40 cm) erreicht. Bei hohem Förderstrom landet die Wärme zunächst oben (Warmwasserzone), die WP-Leistung bleibt unverändert.
2. **Untergrenze ca. 6 kW:** Die Lambda moduliert bei ca. 0 °C nicht unter ca. 6 kW thermisch (ca. 1,2 kW el.). Darüber hinaus zugeführte BHKW-Wärme geht in den Speicher: Heizzone und WP-Rücklauf steigen, bis die Lambda selbst abschaltet.
3. **COP-Malus bei warmem Rücklauf:** Steigender Rücklauf hebt auch den WP-Vorlauf (33 → 36 °C). Der COP fiel dabei von ca. 5,6 auf ca. 5,0, also **ca. −2 % je Kelvin** Rücklaufanstieg.

**Heuristik für das HEMS (Prognose, nicht Stellgröße):**

```
P_Last(T_a)   ≈ 9,5 kW + 0,5 kW/K × (0 °C − T_a)          Heizlast ohne WW, T_a = Tagesmittel Lambda-Außentemperatur
P_min(T_a)    ≈ 6 kW thermisch (bei ca. 0 °C; bei Frost eher höher, zu verifizieren)
P_Ums         = V̇ × 1,163 × (T_Einspeisung − T_Heizzone)    ≈ 15–17 kW an der Mindestdrehzahl
P_Ums_mittel  = P_Ums × Einschaltanteil der Pumpe

P_WP ≈ P_Last − P_Ums_mittel               solange das ≥ P_min ist   (Teilentlastung, stabil)
P_WP ≈ P_min, Speicher wird aufgeladen      wenn P_Last − P_Ums_mittel < P_min
P_WP = 0 (Standby durch Lambda-Logik)       wenn Heizzone/Rücklauf über ihrer Abschaltschwelle liegen (Verdrängung)
Reaktionszeit: 10–30 min nach Pumpenstart bzw. -stopp
COP_WP ≈ COP_Basis × (1 − 0,02 × ΔT_Rücklauf)   ΔT_Rücklauf = Anstieg gegenüber Betrieb ohne Umschichtung
```

Beispiel 0 °C: P_Last ≈ 9,5 kW, P_min ≈ 6 kW → stabile Teilentlastung mit **ca. 3,5 kW** BHKW-Anteil (Pumpe ca. 20–25 % der Zeit an). Bei −4 °C: P_Last ≈ 11,5 kW → **ca. 5,5 kW** BHKW-Anteil (Pumpe ca. 35 % an).

**Zwei Betriebspunkte:**

| Betriebspunkt | WP | BHKW-Anteil Heizung | Bewertung |
|---|---|---|---|
| **A – Teilentlastung** | moduliert an der Untergrenze (ca. 6 kW), läuft durch | P_Last − P_min (3,5–5,5 kW, ≈ 85–130 kWh/d) | stabil, keine zusätzlichen WP-Starts, COP leicht reduziert. **Standard.** |
| **B – Verdrängung** | geht durch eigene Logik in Standby | ≈ 100 % | nur sinnvoll, wenn der BHKW-Speicher voll ist oder das BHKW gerade läuft (Fahrplanblock). Erfordert Heizzone über der Abschaltschwelle der Lambda; WP-Starts beobachten (Ziel: Laufzeit je Start ≥ 30 min). |

Folgerungen für die Regelung:

- Das Takten im Modus HZ (Hysterese HZ_Ziel ± 1 K, Stopp bei WP-Rücklauf > 32 °C) hält die Lambda im Betriebspunkt A.
- Betriebspunkt B wird freigegeben, wenn `bhkw_motor_lauft` = on **oder** `bhkw_leistungsbegrenzung_rucklauf` = on: Dann darf HZ_Ziel um 3 K angehoben und die WP-Rücklaufgrenze auf 35 °C erhöht werden (HA-Sicherheitsgrenze 50 °C bleibt).
- Die Heuristik dient der **Prognose** im BHKW-Fahrplan (Abschnitt 6) und der Plausibilisierung. Parameter (P_Last-Kennlinie, P_min) nach einigen Wochen aus den Lambda-Daten nachkalibrieren.

## 6. BHKW-Fahrplan (Erzeugung nach Markt und CO₂)

### Grundidee

Der BHKW-Speicher fasst zwischen 85 und 35 °C rund **175 kWh** (3000 l × 1,163 × 50 K). Das entspricht ca. 8 h BHKW-Volllast oder ca. 14 h Hausbedarf bei Frost. Das BHKW muss deshalb nicht laufen, *wenn* Wärme gebraucht wird, sondern kann innerhalb von ca. 12 h in die wertvollsten Stunden gelegt werden. Die Umschichtung (Abschnitte 4 und 5) verteilt die Wärme danach bedarfsgerecht.

Beide Ebenen wirken in dieselbe Richtung: Läuft das BHKW in teuren, CO₂-reichen Stunden, läuft gleichzeitig der Modus HZ und die WP regelt herunter. In der Spitze wird eingespeist statt WP-Strom bezogen; die WP verlagert sich in günstige, saubere Stunden.

### Kennzahlen (Stand 09.12.2026)

| Größe | Wert | Quelle |
|---|---|---|
| BHKW elektrisch | ca. 7,5 kW | `bhkw_br18_leistung_elektrisch` |
| BHKW Gas | ca. 29 kWh/h | Kraftstoffzähler / Betriebsstunden 05.–08.12. |
| BHKW thermisch | ca. 21 kW | `input_number.bhkw_warme_je_kwh_strom` × el. Leistung, gerundet |
| Wärmebedarf Tagesmittel < 0 °C | ca. 270–310 kWh/d (WP-Heizung 220–250 + WW 40) | Lambda-Zähler 23.11.–08.12. |
| Speicherverluste BHKW-Speicher | ca. 13–15 kWh/d | `sensor.bhkw_speicher_warmeverlust` |
| Historisch Starts / Laufzeit | 1.562 Starts / 17.721 h ≈ 11 h pro Start | BR18 |

Wärmelieferung der Umschichtung bei Tagesmittel < 0 °C:

| Betriebsweise | BHKW-Laufzeit | per Umschichtung | Anteil Bedarf |
|---|---|---|---|
| Bisher (Start bei oben < 60 °C) | 5–7 h | ca. 100–135 kWh/d | ca. 35–45 % |
| **Fahrplan, beste Stunden (Zielbild)** | **8–10 h** | **ca. 150–200 kWh/d** | **ca. 50–65 %** |
| Vollversorgung | 13–15 h | ca. 270–300 kWh/d | ≈ 100 % |

Die Pumpe ist nicht der Engpass (≥ 17 kW an der Mindestdrehzahl gegenüber 11–13 kW mittlerem Bedarf).

Hinweis: Ohne zeitweise Abschaltung der Lambda (Betriebspunkt B, Abschnitt 5) liegt die Grenze bei ca. 125–170 kWh/d (Heizung P_Last − P_min plus WW). Das Zielbild 150–200 kWh/d setzt also voraus, dass die Lambda während der Fahrplanblöcke zeitweise in Standby geht.

### Bewertung je Stunde

Für jede Stunde im Vorschaufenster (12–24 h) berechnet das HEMS:

```
Wert_h = Deckungsbeitrag_h [ct/kWh_el]  +  w_CO2 × (CO2_h − CO2_Schwelle) / 100
```

- **Deckungsbeitrag** aus der vorhandenen BHKW-Ampel-Logik. Wichtig: Die Wärmegutschrift muss mit den Kosten der verdrängten WP-Wärme rechnen, also `Strompreis / COP_aktuell` (z. B. 23,35 ct / 4,5 ≈ 5,2 ct/kWh_th; bei Frost und COP 3,5 ≈ 6,7 ct). Bei Kälte wird das BHKW dadurch attraktiver.
- **CO₂-Schwelle ca. 450 g/kWh** (Netz-Durchschnitt). Herleitung: 1 h BHKW = 29 kWh Gas × 0,201 kg/kWh ≈ 5,8 kg CO₂. Ohne BHKW kämen 7,5 kWh Strom plus 4,7–6,0 kWh WP-Strom für 21 kWh Wärme (COP 4,5–3,5) aus dem Netz → Break-even 430–480 g/kWh.
- Electricity Maps liefert Durchschnittswerte; die Grenzemission liegt in den typischen BHKW-Stunden (abends, Dunkelflaute) meist höher. Den CO₂-Wert deshalb zum **Reihen** der Stunden nutzen, nicht als harte Sperre. Gewicht `w_CO2` als Parameter (Default 1 ct je 100 g Abweichung).

### Start / Stopp

| Regel | Bedingung |
|---|---|
| **Fahrplan-Start** | Stunde gehört zu den besten Stunden im Fenster (Anzahl = benötigte Laufzeit, siehe unten) **und** `Wert_h > 0` **und** Speicher hat Platz: `puffer_unten` < 45 °C |
| **Benötigte Laufzeit** | `(prognostizierter Wärmebedarf der nächsten 24 h × Zielanteil − im Speicher verfügbare Wärme) / 21 kW`, Zielanteil Parameter (Default 60 %) |
| **Kein Start** | Spotpreis ≤ 0 ct (dann kein KWK-Zuschlag; meist PV-Überschuss) |
| **Mindestlaufzeit** | 2 h; Starts < 2 h nur als Notstart |
| **Mindestpause** | `input_number.bhkw_mindestpause` (2 h) |
| **Normaler Stopp** | Fahrplanblock zu Ende **oder** BHKW-Leistungsbegrenzung Rücklauf (Speicher voll) |
| **Notstart (Rückfallebene, ersetzt 60-°C-Regel)** | `sensor.bhkw_br18_puffer_oben` < **55 °C** → Start unabhängig vom Fahrplan, bis oben wieder ≥ 65 °C |
| **HEMS-Ausfall** | BHKW fällt auf eigene Regelung zurück (oben < 60 °C → Start). Der Fahrplan darf das BHKW nie dauerhaft sperren. |

Verfügbare Wärme im Speicher (für die Laufzeitberechnung), vereinfachend über die vier UVR-Fühler mit je 750 l:

```
Q_verfügbar [kWh] = Σ_i 750 l × 1,163 × max(0, T_i − 35 °C) / 1000
```

### Wechselwirkung mit der Umschichtung

- Die Reservegrenze des Modus HZ (`puffer_mitte_oben` < 55 °C → Stopp) sorgt dafür, dass die Umschichtung den Notstart (oben < 55 °C) nicht selbst auslöst. Wann das BHKW läuft, entscheidet allein der Fahrplan.
- Ist ein Fahrplan-Start in den nächsten 2 h geplant, darf der Modus HZ die Reservegrenze auf `puffer_mitte_oben` < 50 °C absenken, damit der Speicher Platz für die neue Ladung hat (rücklaufseitig kälter = besserer BHKW-Wirkungsgrad).
- Während das BHKW läuft, hat Modus HZ freie Hand (nur WP-Rücklauf und Heizzonen-Grenzen gelten).

### Förderrahmen (zur Einordnung, Stand 12/2026)

- Kein KWK-Zuschlag bei Spotpreis ≤ 0 (nach aktueller Rechtslage auch für Anlagen bis 50 kW).
- Jahresdeckel geförderter Vollbenutzungsstunden: 3.300 h (2026), 3.100 h (2027), sinkend. Im Winter nicht bindend (Dez.–Feb. bei 13 h/d ≈ 1.200 h), aber ein Grund, Stunden auf die wertvollsten Zeiten zu legen.
- KWKG-Novelle bis 2035 in Vorbereitung, mit Ziel stärkerer Ausrichtung auf Bedarfszeiten. Parameter (Zuschlag, Deckel) bei Inkrafttreten anpassen.
- Ob die Anlage noch im Förderzeitraum ist (30.000 Vollbenutzungsstunden ab Dauerbetrieb), ist zu prüfen; `input_number.bhkw_kwk_aufschlag` = 8 ct deutet darauf hin.

### Festlegungen zur Umsetzung

1. **Stellschnittstelle:** Das HEMS steuert das BHKW per **Modbus (BR18)**. Das BHKW bleibt im **Automatikbetrieb mit externer Anforderung**: Das HEMS setzt bzw. löscht nur die Anforderung; Start, Warmlauf, Abschaltung und alle Schutzfunktionen bleiben in der BHKW-Steuerung. Rückmeldung über `binary_sensor.bhkw_anforderung_steht_an` und `binary_sensor.bhkw_motor_lauft`.
   - Den Notstart (oben < 55 °C) und den Rückfall bei HEMS-Ausfall (eigene Regel oben < 60 °C) in der BHKW-Steuerung belassen bzw. so parametrieren, dass sie ohne externe Anforderung greifen.
   - Anforderung nur bei Zustandswechsel schreiben; bei `bhkw_storung` = on oder `bhkw_neustartverzogerung_aktiv` = on keine neue Anforderung setzen.
2. **Außentemperatur:** Für Bedarfsprognose und COP-Schätzung `sensor.eu20l_ambient_temperature_1h` (Lambda). Der BHKW-Fühler wird nicht verwendet.
3. **Wärmemenge BHKW:** Schätzung genügt: `Q_th = el. Arbeit × input_number.bhkw_warme_je_kwh_strom (3,0)`, alternativ Gas × 0,72. Speicherverlust aus `sensor.bhkw_speicher_warmeverlust` (aktuell ca. 0,56 kW ≈ 13 kWh/d).
4. **Bedarfsprognose:** zunächst lineare Regression Wärmebedarf [kWh/d] über Tagesmittel der Lambda-Außentemperatur aus den Lambda-Zählern (Heizen + WW) plus geschätzter BHKW-Wärme; nach einigen Wochen Fahrplanbetrieb neu kalibrieren.

## 7. Pumpeneinstellung und Wärmemenge

- Regelart **Konstanter Förderstrom**, Soll 0,3 m³/h. Die Pumpe läuft damit an ihrer **Mindestdrehzahl (≈ 1650 U/min)**. Gemessen: 0,70–0,75 m³/h bei 3,7–3,8 W (04.12.) bzw. 0,55 m³/h (09.12., andere Ventilstellung/Hydraulik). Weniger geht nur mit einem Strangregulierventil.
- **Optional:** Strangregulierventil im Umschichtkreis auf ca. 0,25–0,3 m³/h einstellen. Dann ist statt Takten eine stetige Regelung des Förderstroms möglich (PI-Regler auf Heizzone, Stellbereich bis 1,2 m³/h).
- Leistung für das Modell: `P [kW] = V̇ [m³/h] × 1,163 × (T_Einspeisung − T_Rücklauf)`, mit T_Einspeisung = Pumpe Wassertemperatur, T_Rücklauf ≈ Heizzone (Rücklauf der Umschichtung kommt aus 45 cm Höhe).
- Beispiele:
  - 04.12.: 0,74 m³/h × 1,163 × (63 − 24) K ≈ 33 kW; in rund 14 min ≈ 5 kWh, die WP lieferte im selben Zeitraum ≈ 2,3 kWh.
  - 09.12.: 0,55 m³/h × 1,163 × (55 − 29) K ≈ 17 kW.
- Transportverzug: ca. 5–6 min, bis BHKW-Wasser an der Pumpe ankommt, weitere ca. 5 min bis zur Reaktion am Speicherfühler. Starts kürzer als 10–15 min lohnen nicht.

## 8. Absicherung in Home Assistant (unabhängig vom HEMS)

`automation.umschichtung_sicherheitsstopp` schaltet die Pumpe auf Stopp und erzeugt eine Meldung bei:

- WP-Rücklauf > 50 °C (60 s)
- Warmwasserzone > 75 °C (Lambda-Fühler)
- Heizzone > 45 °C (60 s)
- WP-Fehler (außer 72 = Abtau-Meldung)
- Pumpe seit 120 min durchgehend auf Auto
- `sensor.propens_hems_heartbeat` seit 3 min unverändert (HEMS ausgefallen)
- Verbindung zur laufenden Pumpe seit 2 min weg → nur Meldung, Stopp per Bluetooth dann nicht möglich

Die HEMS-Schwellen liegen bewusst unterhalb der HA-Schwellen (WP-Rücklauf 32 statt 50 °C, Heizzone HZ_Ziel + 1 K statt 45 °C, Laufzeit 110 statt 120 min). HA greift nur, wenn das HEMS versagt.

Das HEMS soll den WW-Soll bei eigenem Ausfall nicht auf 45 °C stehen lassen: Der Heartbeat-Fallback des HEMS muss **52 °C** zurückschreiben.

## 9. Bekannte Einschränkungen

1. **Kein Mischer (bewusst):** Die Einspeisung erfolgt mit voller BHKW-Temperatur (gemessen bis 85,7 °C). Oben im WP-Speicher stehen dadurch zeitweise 70–85 °C. Laut Installateur ist das unkritisch:
   - Der Speicher ist bis 115 °C zugelassen.
   - Die Frischwasserstation begrenzt das Trinkwasser auf 50 °C.
   - Eine Entkalkungsanlage ist vorhanden.
2. **Kein hartes Abschalten:** Die Pumpe wird nur per Bluetooth auf Stopp gesetzt. Fällt das Gateway aus, läuft sie weiter. Abhilfe: Modbus-Relais in der Pumpen-Zuleitung plus Temperaturwächter (Öffner, ca. 65 °C).
3. **Rückschlagventile** fehlen noch in Vor- und Rücklauf der Umschichtung (Schwerkraftzirkulation im Stillstand).
4. **WW-Fühler der Lambda sitzt tief:**
   - Er sieht die heiße Schicht oben nicht. Nach Zapfungen fällt er auf 27–31 °C, obwohl oben 60–80 °C anstehen.
   - Als Einschaltkriterium für die WP ist er ungeeignet, solange er nicht nach oben versetzt ist.
   - Geplant für Frühjahr 2027: Fühler versetzen, dann Lambda-WW-Soll 48 °C mit Hysterese −6 K, und die Schwellen in diesem Dokument anpassen.
5. **Heizzone ist klein:** Die Heizzone liegt zwischen den Anschlüssen 6 (76 cm) und 8 (50 cm). Bei 1,2 m³/h erreichte die Wärmefront nach ca. 20 min den Speicherboden (Test 08.12.). Deshalb muss der Modus HZ mit Mindestförderstrom takten und darf nicht im Dauerbetrieb laufen.
6. **Mindestförderstrom hydraulikabhängig:** Mindestdrehzahl ergibt je nach Ventilstellung 0,55–0,75 m³/h. Das HEMS darf den Förderstrom-Soll nicht als Ist-Wert verwenden. Für die Leistungsberechnung immer `sensor.technikraum_grundfos_gateway_forderstrom` nutzen.
