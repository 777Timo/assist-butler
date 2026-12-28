# Assist Butler

**Deutsch** · [English](https://github.com/777Timo/assist-butler/blob/main/README.en.md)

Mach aus dem Sprachassistenten von Home Assistant einen, mit dem man gern spricht: mit Charakter, mit Rückfragen statt Raten, und still, wenn niemand etwas wollte.

> **Frühe Version.** Es gibt viele automatische Tests, aber noch wenig Erfahrung in fremden Haushalten. Installation und Nutzung auf eigene Gefahr, ohne Gewährleistung (siehe [LICENSE](https://github.com/777Timo/assist-butler/blob/main/LICENSE)). Mach vorher ein Backup.

## So klingt das

| Du sagst | Was passiert |
|---|---|
| „Deckenlicht an“ | Schaltet das Deckenlicht in dem Raum, in dem du sprichst |
| „Dunkler“ | Dimmt, was du zuletzt geschaltet hast. Sonst fragt er: „Deckenlicht, Stehlampe oder alle?“ |
| „Es ist zu dunkel“ | Bietet am Tag zuerst an, den geschlossenen Rollladen zu öffnen |
| „Rollladen Küche auf 30 Prozent“ | Fährt ihn auf 30 Prozent |
| „Sind alle Rollläden zu?“ | Antwortet sofort und nennt die, die noch offen sind |
| „Büroszene Zocken“ | Stellt deine Auswahlliste „Raumszene Büro“ um, ganz ohne Einrichtung |
| „Wieder aus“ | Macht aus, was du gerade eingeschaltet hast |
| „Spiele Nena“ | Spielt Musik im selben Raum |
| „Stell das Bad auf 21,5 Grad“ | Stellt die Heizung ein |
| „Sprich wie Harald“ | Wechselt den Charakter |
| „Wir gehen ins Bett“ | Tut, was du dafür ausgesucht hast |
| (Gerede aus dem Fernseher) | Bleibt meistens still |

Dafür ist keine KI nötig. Für Musik, Heizung und eigene Sätze wählst du vorher Geräte oder Aktionen aus. Der Charakter Harald ist nur bei deutscher Spracheinstellung dabei.

## Was er kann

- **[Licht und Rollläden](https://github.com/777Timo/assist-butler/blob/main/docs/de/licht-und-rolllaeden.md):** kurze Namen, heller und dunkler, mehrere Räume, Fragen, Anschlusssätze
- **[Musik und Fernseher](https://github.com/777Timo/assist-butler/blob/main/docs/de/musik.md):** Musik und Radio per Sprache, und leiser, solange du sprichst
- **[Heizung und Klima](https://github.com/777Timo/assist-butler/blob/main/docs/de/heizung-und-klima.md):** Temperatur, Kühlen, Ausschalten
- **[Stile und Antworten](https://github.com/777Timo/assist-butler/blob/main/docs/de/stile.md):** drei Grundstile, acht Charaktere, eigene Stile und Texte
- **[Eigene Sätze und Szenen](https://github.com/777Timo/assist-butler/blob/main/docs/de/eigene-saetze.md):** Auswahllisten von selbst, Routinen aus Bausteinen, ohne YAML
- **[Ansagen und Fragen](https://github.com/777Timo/assist-butler/blob/main/docs/de/ansagen.md):** für Automationen und Node-RED, per Nummer
- **[KI, wenn du willst](https://github.com/777Timo/assist-butler/blob/main/docs/de/ki.md):** versteht freie Sätze und beantwortet Fragen zu deinem Zuhause
- **[Freigaben und Labels](https://github.com/777Timo/assist-butler/blob/main/docs/de/freigaben.md):** was er lesen, anbieten und nie anfassen darf

**Home Assistant behält die Kontrolle:** Der Butler schaltet nur über Home Assistant und meldet Erfolg nur, wenn es Erfolg meldet. **Ab Werk bleibt alles lokal:** Ohne KI oder Agenten aus dem Internet verlässt durch den Butler nichts dein Zuhause.

## Installation

Du brauchst Home Assistant ab 2026.10 und einen eingerichteten Sprachassistenten.

1. Füge in HACS oder im Marketplace `https://github.com/777Timo/assist-butler` als eigenes Repository vom Typ *Integration* hinzu, lade es herunter und starte Home Assistant neu.
2. Öffne **Einstellungen → Geräte & Dienste → Integration hinzufügen → Assist Butler**.
3. Bestätige bis zu drei Antworten: Sprachassistent, Stil und ob eine KI helfen darf. Probier danach die Beispielsätze aus, die er dir zeigt.

<img src="https://raw.githubusercontent.com/777Timo/assist-butler/main/docs/images/einrichtung.png" width="420" alt="Einrichtung mit Sprachassistent, Stil und KI">

**Was sich dabei ändert:** Der Butler wird in den gewählten Assistenten als Gesprächsagent eingetragen, und *Befehle bevorzugt lokal verarbeiten* wird ausgeschaltet. Sonst würde Home Assistant antworten, bevor er es kann. Befehle laufen weiterhin lokal. Entfernst du den Haken oder die Integration, kommen die alten Einstellungen zurück.

**Du nutzt dort schon eine KI?** Sie ist vorausgewählt, und alles bleibt wie gewohnt: erst Home Assistant, dann die KI. Nutzt sie einen Internetdienst, verlassen die weitergegebenen Sätze wie bisher dein Zuhause.

## Damit er deine Geräte kennt

Der Butler nimmt alles aus Home Assistant und braucht keine eigene Geräteliste:

1. **Freigeben:** Einstellungen → Sprachassistenten → Freigeben.
2. **Bereich zuweisen:** jedem Gerät **und dem Sprachgerät selbst**. Nur dann weiß er, welcher Raum gemeint ist.
3. **Eindeutig benennen:** Im selben Bereich sollte kein Name zweimal vorkommen. Weitere Namen wie „Deckenlicht“ trägst du als Alias ein.

**Konfigurieren → Testen und verbessern → Zuhause prüfen** zeigt dir, was noch fehlt.

## Einstellungen

Alles liegt unter **Konfigurieren**. Zum Loslegen brauchst du nichts davon.

<img src="https://raw.githubusercontent.com/777Timo/assist-butler/main/docs/images/menue.png" width="420" alt="Menü mit fünf Punkten">

| Punkt | Was du dort findest |
|---|---|
| Eigene Sätze | Was du sagst, und was dann passiert |
| Ansagen | Durchsagen für Automationen und Node-RED |
| Geräte | Musik, Heizung, Freigaben und Labels |
| Stil und KI | Wie er klingt, und wer ihm hilft |
| Testen und verbessern | Nicht verstandene Sätze, Satz testen, Zuhause prüfen |

## Hilfe

- **[Etwas klappt nicht?](https://github.com/777Timo/assist-butler/blob/main/docs/de/fehlersuche.md)** Die häufigsten Gründe, und wie du sie findest
- **[Mit einer KI einrichten](https://github.com/777Timo/assist-butler/blob/main/docs/de/ki-anleitung.md):** Übergabe zum Einfügen in einen KI-Chat deiner Wahl
- **[Beitrag im simon42-Forum](https://community.simon42.com/t/assist-butler-mittester-fuer-eine-assist-integration-gesucht/98797)** für Fragen und Erfahrungen
- **[Fehler melden](https://github.com/777Timo/assist-butler/issues/new/choose)**, gern auf Deutsch. Meldungen sind öffentlich, also bitte keine Passwörter, Adressen oder Namen von Personen.
- **[Was ist neu?](https://github.com/777Timo/assist-butler/blob/main/docs/de/neu.md)**

## Lizenz

MIT. Installation und Nutzung auf eigene Gefahr, ohne Gewährleistung.
