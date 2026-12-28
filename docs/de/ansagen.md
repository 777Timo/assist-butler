[← Zur Übersicht](../../README.md)

# Ansagen und Fragen für Automationen

## Ansagen

Unter **Konfigurieren → Ansagen** legst du Texte, Sprachgeräte und Ton fest. Jede Ansage bekommt eine feste Nummer, und deine Automation gibt nur diese an:

```yaml
- action: assist_butler.announce
  data:
    preset: 3
    values:
      fenster: Küche und Bad
```

In Node-RED nimmst du dieselbe Aktion, mit diesen Daten:

```json
{"preset": 3, "values": {"fenster": "Küche und Bad"}}
```

Die Seite der Ansage zeigt dir den fertigen Aufruf. **Jetzt ansagen** spricht sie zum Ausprobieren sofort.

<img src="https://raw.githubusercontent.com/777Timo/assist-butler/main/docs/images/ansage.png" width="420" alt="Eine Ansage mit Platzhalter und fertigem Aufruf">

- **Mehrere Texte** wechseln sich ab.
- **Platzhalter:** `values` füllt `{fenster}` in „Bitte {fenster} schließen“. Fehlt ein Wert, meldet die Aktion einen Fehler und sagt nichts.
- **Abläufe** sprechen mehrere Ansagen hintereinander oder zufällig eine davon. Sie haben eine eigene Nummer.
- **Spruch anhängen** ergänzt einen Spruch, der zum gewählten Stil passt.
- **Andere Sprachgeräte** als im Butler festgelegt gibst du mit `entity_id` an.

### Wann er wartet oder schweigt

- **Es wird gerade gesprochen:** Der Butler wartet bis zu einer Minute auf das Ende des Gesprächs, statt es abzuschneiden. Danach entfällt die Ansage.
- **Zweimal dasselbe:** Dieselbe Ansage mit denselben Werten kommt innerhalb von 30 Sekunden nur einmal.
- **Ruhezeit:** Unter **Konfigurieren → Ansagen → Ruhezeit** stellst du sie ein. Dann kommen nur Ansagen mit **Auch in der Ruhezeit**, die anderen entfallen.

### Rückmeldung

Mit `response_variable` erfährst du den Text und für jedes Gerät, was passiert ist: `spoken` (gesprochen), `quiet_hours` (Ruhezeit), `repeated` (doppelt), `busy` (belegt), `unavailable` (nicht erreichbar) oder `failed` (Fehler). Fragst du sie nicht ab und ein Gerät ist belegt, wartet der Butler im Hintergrund, und deine Automation läuft weiter.

Verlass dich bei Rauch, Wasser oder Einbruch nicht allein darauf.

## Ja-Nein-Fragen

`assist_butler.ask_yes_no` stellt eine Frage und versteht auch „jup“ oder „lass mal“. Ist die Antwort unklar, fragt er einmal nach. Eine KI ist nicht beteiligt.

```yaml
- action: assist_butler.ask_yes_no
  data:
    entity_id: assist_satellite.wohnzimmer
    question: "Ein Film läuft. Soll ich das Licht dimmen?"
  response_variable: antwort
- if: "{{ antwort.answer == 'yes' }}"
  then:
    - action: scene.turn_on
      target:
        entity_id: scene.film
```

`answer` ist `yes`, `no`, `unclear` oder `none`, wenn niemand geantwortet hat. In `sentence` steht, was verstanden wurde. Nimm das nicht für etwas, das nie versehentlich passieren darf: Auch ein „Ja“ aus dem Fernseher zählt.
