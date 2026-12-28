[← Zur Übersicht](../../README.md)

# Was ist neu?

## 0.9.2

Die bisher größte Version: Licht, Rollläden, Musik und Heizung laufen ohne KI, und der Butler hat Charakter.

### Nach dem Update

- Starte Home Assistant neu. Deine Einstellungen, eigenen Sätze und eigenen Antworten bleiben.
- Zu den Antworten kommt jetzt manchmal ein Spruch. Zu viel? Stell unter **Konfigurieren → Stil und KI → Stil und Verhalten** die Sprüche auf 0 %.
- Unter **Testen und verbessern → Zuhause prüfen** siehst du, welchen Geräten noch ein Bereich fehlt.

### Charakter

- **Acht Charaktere** auf Deutsch: Harald, Henry, Theo, Robo, Eddi, Mutti, Sam und Trixi
- **Eigene Stile**, von einer KI oder dir geschrieben, als Datei zum Weitergeben
- Umschalten per Sprache: „Sprich wie Harald“, „Rede wieder normal“
- **Sprüche und Nachfragen**, von 0 bis 100 % einstellbar
- Alle Texte kommen gleich oft dran

Mehr dazu: [Stile und Antworten](stile.md)

### Licht

- „Deckenlicht an“ meint das in deinem Raum. Sonst fragt der Butler nach
- **„Heller“, „Dunkler“ und Prozentwerte** für eine Lampe oder den Raum, mit Rückfrage bei mehreren
- „Zu hell“, „Wieder aus“ und „Rückgängig“ beziehen sich auf das, was du gerade geschaltet hast
- **Mehrere Räume:** „Bürolicht aus“, „Licht im Büro und in der Küche aus“, „Licht im ganzen Haus aus“
- **Fragen:** „Ist das Deckenlicht an?“, „Sind alle Lichter aus?“

### Rollläden

- „Rollladen Büro schließen“, „auf 30 Prozent“, „ein bisschen hoch“, „stopp“, „Alle Rollläden runter“
- **Fragen:** „Sind die Rollläden zu?“, „Wie weit ist der Rollladen offen?“
- Sagst du am Tag „heller“, bietet er zuerst an, einen geschlossenen Rollladen zu öffnen. Das lässt sich abschalten
- Geht es um einen anderen Raum, sagt er ihn dazu
- Solange ein Rollladen fährt, reicht ein bloßes „Stopp“

Mehr dazu: [Licht und Rollläden](licht-und-rolllaeden.md)

### Szenen, Musik, Heizung und Ansagen

- **Auswahllisten ohne Einrichtung:** „Büroszene Zocken“ stellt die Liste „Raumszene Büro“ um, „Welche Szene läuft im Büro?“ nennt sie. [Mehr](eigene-saetze.md)
- **Musik und Radio:** „Spiele Nena“, „Radio an“, „leiser“, „Musik aus“, sobald du Lautsprecher ausgesucht hast. [Mehr](musik.md)
- **Heizung und Klima:** „Stell die Garage auf 21,5 Grad“ schaltet das Gerät auch ein. [Mehr](heizung-und-klima.md)
- **Ansagen mit Nummer** für Automationen und Node-RED, mit Ton und Ruhezeiten. [Mehr](ansagen.md)

### Gespräch

- War etwas schon an, aus, offen oder zu, sagt er das, statt so zu tun, als hätte er etwas getan
- Nach „Wie bitte?“ hört er weiter zu, und die Frage davor bleibt offen
- Schlecht verstandene Antworten und anders geschriebene Namen ordnet er zu: „Hexabon“ ist „Hexagon“
- Kommt nach einer Rückfrage etwas ganz anderes an, fragt er erst nach
- Eine Zahl allein, etwa „30“ aus dem Fernseher, verstellt nicht mehr die Heizung

## Ältere Versionen

Die stehen auf Englisch in der [Liste aller Änderungen](../../CHANGELOG.md).
