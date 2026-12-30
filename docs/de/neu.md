[← Zur Übersicht](../../README.md)

# Was ist neu?

## 0.12.0

Schreibt auf Wunsch nachts neue Sprüche und bittet um einen Tipp, statt eine unpassende Antwort zu geben. Starte Home Assistant nach dem Update neu.

- **Neue Sprüche über Nacht:** Eine KI schreibt nachts einige neue für die Anlässe, die du am häufigsten hörst, passend zum gewählten Stil, dazu neue Füllsätze fürs Nachdenken. Ab Werk aus, weil eine KI etwas kosten kann. Zu finden unter **Stil und KI → Neue Sprüche über Nacht**
- **Zweifel:** Passt eine Antwort wohl nicht zur Frage oder findet er keine, bittet er dich um einen Tipp („Schau auf die Steckdose im Keller“), versucht es noch einmal und merkt sich den Tipp, wenn du die Antwort bestätigst. Abschalten unter **Stil und KI → KI**
- Gibt es etwas Passendes, das er nicht lesen darf, sagt er das
- „Auf wie viel Grad war die Heizung gestern eingestellt?“ beantwortet er aus dem Verlauf des Thermostats
- Auch Zahlen ohne Statistik haben jetzt einen Verlauf
- Nach „In welchem Raum?“ sind alle Lampen des Raums gemeint, nicht nur die mit passendem Namen

## 0.11.1

Behebt eigene Sätze, die nach einem Neustart fehlschlugen, und macht den letzten Befehl auf Wunsch rückgängig. Starte Home Assistant nach dem Update neu.

- **Behoben:** Eigene Sätze mit mehreren Variablen in einem Schritt schlugen nach einem Neustart fehl, wenn eine die andere brauchte. Hast du so einen Satz, bring die Variablen wieder in die richtige Reihenfolge und speichere ihn
- „Zurück“ oder „Mach's rückgängig“: Er bietet den Zustand davor an („Soll ich das Deckenlicht wieder ausschalten?“) und stellt ihn bei „Ja“ wieder her, auch bei eigenen Sätzen und Skripten. Schlösser, Alarmanlage und Garagentore sind ausgenommen
- „Nochmal“ oder „Mach's nochmal“: Er fragt, ob er den letzten Befehl wiederholen soll
- „Abbrechen“ wirkt wie „Stopp“
- Ein einzelnes „Zurück“ oder „Ja“ gilt nicht mehr als Frage nach Neuigkeiten

## 0.11.0

Der Butler weiß, wer schreibt, rechnet Zeiten selbst aus, statt sie einer kleinen KI zu überlassen, und kann deine Automationen mit Satz-Auslöser übernehmen.

### Nach dem Update

- Starte Home Assistant neu. Deine Einstellungen, eigenen Sätze und eigenen Antworten bleiben.
- Im Chat nennt er ab und zu deinen Namen. Abschalten lässt sich das unter **Personen**.

### Datenschutz

- **Namen bleiben zu Hause:** Namen von Personen aus früheren Antworten sind für eine KI außerhalb deines Zuhauses jetzt verdeckt. Bisher konnte sie die im Gesprächsverlauf mitlesen. Was du selbst schreibst, geht wie bisher weiter

### Im Chat

- **Weiß, wer schreibt:** Er versteht „ich“ und „mein“ und hat auf Wunsch einen eigenen Stil für jede Person. Dafür braucht es ein Benutzerkonto, das mit einer Person verknüpft ist
- **Während du weg warst:** „Gab es Vorkommnisse, während ich weg war?“ gilt genau für diese Zeit
- **„War ich um 11 Uhr zu Hause?“:** Wird aus den Zeiten berechnet, auch bei „Und um 12?“ und „Prüfe, ob ich da zu Hause war“
- **Sieht noch einmal nach:** Widersprichst du, beantwortet er die letzte Frage neu. Kommt nichts anderes heraus, sagt er das

### Eigene Sätze

- **Räume:** „Zeit zum Basteln“ gilt nur in der Garage. Woanders fragt er erst nach oder bleibt still, das hilft auch gegen den Fernseher. Derselbe Satz kann in jedem Raum etwas anderes tun. [Mehr](eigene-saetze.md)
- **Antworten je nach Zustand:** `set_conversation_response` geht jetzt in den Aktionen, auch in Wenn-Dann, und `{platzhalter}` stehen für beliebige Wörter. So ziehen Automationen mit Satz-Auslöser in den Butler um

### Fragen ans Haus

- **„Stehen Updates aus?“** beantwortet er ohne KI. Freigeben musst du dafür nichts; mit dem Label **Assist Butler: never** nimmst du Updates aus
- **Feiertage:** Er weiß, welcher Tag Silvester ist, und verwirft Antworten mit falschem Datum oder Wochentag
- **Behoben:** Nach einem Neustart von Home Assistant sah es so aus, als wäre manches kurz aus- und wieder angegangen
- **Behoben:** Bei Fragen nach gestern kannte er die Uhrzeiten nicht und erfand manchmal welche
- **Behoben:** Ein als „Neun“ verstandenes „Nein“ führte zu einer Antwort auf etwas ganz anderes

## 0.10.1

- **Behoben:** Bei eingeschalteter Stimmerkennung konnte der Butler stehen bleiben, wenn die Einstellungen zweimal innerhalb weniger Sekunden gespeichert wurden. Dann half nur ein Neustart von Home Assistant

## 0.10.0

Der Butler versteht Fragen ans Haus viel besser, fragt nach, statt zu raten, und lässt mit sich reden. Das meiste davon braucht eine KI. Am besten klappt es mit einer im Haus, die vor der im Internet gefragt wird.

### Nach dem Update

- Starte Home Assistant neu. Deine Einstellungen, eigenen Sätze und eigenen Antworten bleiben.
- Hast du für Fragen ans Haus eine andere KI gewählt als zum Übersetzen, ist sie jetzt zuerst dran. Abschalten lässt sich das bei der KI unter **Erweitert**.
- Hast du bei Unverstandenem **Kurz antworten** gewählt, fragt er jetzt „Meinst du mich?“, auch nach Gesprächsfetzen. Ab Werk bleibt er weiterhin still.
- Es gibt ein neues Label: **Assist Butler: report**.

### Fragen ans Haus

- **Früher und später:** „Wann ist Tom nach Hause gekommen?“, „Wie viel Solarstrom hatten wir gestern?“, „Wie wird das Wetter am Donnerstag?“
- **„Und gestern?“:** Zehn Minuten lang merkt er sich die letzten fünf Fragen eines Raums. Sagst du, dass eine Antwort falsch war, versucht er es noch einmal
- **Nachfragen statt raten:** Findet er nur etwas mit anderem Namen, fragt er: „Meinst du das?“ Sag „Nein, den Kamin“, und er merkt sich, wie du es nennst
- **„Warum ist es so kalt?“:** Er nennt, was gemessen ist, statt einen Grund zu erfinden, und bietet an, die KI zu fragen
- **„Gab es heute etwas Besonderes?“:** Alarme und Störungen, seit Stunden offene Fenster, ausgefallene Geräte und ungewöhnlich warme oder kalte Räume. Die Antwort erfindet keine KI. Melder für Rauch, Wasser und Störungen nimmst du mit dem Label **Assist Butler: report** dazu. [Mehr](freigaben.md)
- **An, aus, normal:** Home Assistant nennt einen Kamin, der aus ist, „normal“. Die KI bekommt jetzt „aus, nicht heiß“

### Gespräch

- **„Meinst du mich?“:** Bei **Kurz antworten** fragt er einmal nach. Antworte mit Ja, Nein oder gleich mit einem Befehl. Kommt nichts, ist er still
- **Smalltalk:** „Wie geht es dir?“ beantwortet die KI, die du für alles Übrige gewählt hast
- „Nein, brauchst du nicht“ versteht er als Nein
- Im Chat brauchen Fragen kein Fragezeichen, und er antwortet immer

### Versuch: Wer spricht?

- Zeigt an, wen der Butler an der Stimme erkannt hätte, und ändert sonst nichts. Alles bleibt in deinem Home Assistant, Ton wird nie gespeichert. Ab Werk aus, unter **Testen und verbessern**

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
