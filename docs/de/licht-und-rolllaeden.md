[← Zur Übersicht](../../README.md)

# Licht und Rollläden

Alles auf dieser Seite geht ohne KI. Lampen, Rollläden und das Sprachgerät brauchen einen Bereich, damit der Butler weiß, welcher Raum gemeint ist.

## Kurze Namen

„Deckenlicht an“ meint das Deckenlicht in dem Raum, in dem du sprichst. Gibt es dort keins, aber in mehreren anderen Räumen, fragt der Butler nach dem Raum. Auch zusammengezogene Wörter wie „Deckenlichtbüro“ erkennt er, wenn ein Gerät oder ein Alias so heißt.

## Heller und dunkler

| Du sagst | Gemeint ist |
|---|---|
| „Deckenlicht heller“ | genau dieses Licht |
| „Licht dunkler“, „Licht 50 Prozent“ | alle eingeschalteten dimmbaren Lampen im Raum |
| „Dunkler“ | was du zuletzt geschaltet hast. Sonst fragt er nach |

Auf „Deckenlicht, Stehlampe oder alle?“ antwortest du mit einem oder zwei Namen, „alle“ oder „egal“ (dann nimmt er irgendeine). Ist nur eine Lampe an, fragt er nicht. Kann ein Gerät nicht dimmen, schlägt er ein anderes aus dem Raum vor.

## Anschlusssätze

Hast du gerade das Deckenlicht eingeschaltet, meint „zu hell“ nur dieses Licht. Auch „heller“, „dunkler“, „wieder aus“ und „rückgängig“ beziehen sich zehn Minuten lang auf das, was du am selben Sprachgerät zuletzt geschaltet hast.

## Mehrere Räume

| Du sagst | Was passiert |
|---|---|
| „Bürolicht aus“, „Schalte Küche aus“ | das Licht in diesem Raum |
| „Licht im Büro und in der Küche aus“ | beide Räume, auch mit „auf 30 Prozent“ |
| „Licht im ganzen Haus aus“ | alle freigegebenen Lampen |

Gibt es zwei Flure, fragt der Butler, welcher gemeint ist.

## Rollläden

| Du sagst | Was sich bewegt |
|---|---|
| „Rollladen runter“ | alle im Raum, in dem du sprichst |
| „Rollladen Büro schließen“ | alle im Büro |
| „Rollladen links zu“ | nur der linke |
| „Rollladen Küche auf 30 Prozent“ | der in der Küche. 100 Prozent ist ganz offen |
| „Rollladen ein bisschen hoch“ | ein Viertel weiter auf |
| „Rollladen stopp“ | hält den an, der gerade fährt, sonst alle im Raum |
| „Alle Rollläden hier runter“ | alle im Raum |
| „Alle Rollläden runter“ | alle freigegebenen im ganzen Haus |

Nach einem Rollladen in einem anderen Raum meint „Öffne den Rollladen“ noch drei Minuten lang diesen, mit „hier“ wieder den bei dir. Bewegt sich etwas in einem anderen Raum, sagt der Butler ihn dazu: „Küche: Fährt hoch.“

Ein Teil des Namens reicht. Tore und Türen sind ausgenommen, und Fragen wie „Ist der Rollladen zu?“ bewegen nichts. Antwortet ein Rollladen nicht, sagt der Butler, dass es nur teilweise geklappt hat.

## Tageslicht statt Lampe

Sagst du am Tag „heller“, „zu dunkel“ oder „mehr Licht“ und ein Rollladen im Raum ist zu, bietet der Butler an, ihn zu öffnen. Nach einem „Nein“ geht es mit den Lampen weiter, und er fragt eine Stunde lang nicht mehr danach. Das Angebot kommt auch vor deinen Automationen mit solchen Sätzen, nach dem „Nein“ laufen sie wie gewohnt.

Abschalten kannst du das unter **Konfigurieren → Stil und KI → Stil und Verhalten**, Schalter **Geschlossene Rollläden anbieten**.

## Fragen

„Ist der Rollladen in der Küche zu?“, „Wie weit ist der Rollladen offen?“, „Welche Rollläden sind offen?“, „Ist das Deckenlicht an?“, „Sind alle Lichter aus?“: Der Butler antwortet sofort und ohne KI. Passt es nicht, nennt er die Ausnahmen, zum Beispiel „Nein. Offen: rechts (30 Prozent)“. Ohne Raum geht es um den, in dem du sprichst, bei „alle“, „welche“ und „irgendwo“ um das ganze Haus.

## Schon erledigt

War etwas schon an, aus, offen oder zu, sagt der Butler das, statt so zu tun, als hätte er etwas getan.

## Wenn etwas dazwischenkommt

Kommt nach einer Rückfrage etwas ganz anderes an, etwa ein Rollladen nach „Welche Lampe?“, fragt der Butler erst nach, bevor er etwas tut. Das fängt viele Hörfehler ab.
