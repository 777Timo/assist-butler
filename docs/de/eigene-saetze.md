[← Zur Übersicht](../../README.md)

# Eigene Sätze

Unter **Konfigurieren → Eigene Sätze** schreibst du auf, was gesagt wird, und suchst aus, was passiert.

## Szenen und Auswahllisten brauchen keinen eigenen Satz

Hast du eine Auswahl wie „Raumszene Büro“ mit Zocken, Hell und Automatik (Helfer vom Typ Auswahl oder die Auswahl eines Geräts, etwa ein Waschprogramm)? Gib sie unter **Einstellungen → Sprachassistenten → Freigeben** frei und ordne ihr einen Bereich zu. Mehr ist nicht nötig:

- „Raumszene Büro auf Zocken“ oder kürzer „Büroszene Zocken“
- „Welche Szene läuft im Büro?“ nennt die aktuelle Auswahl
- „Szene Hell“ meint die Liste in dem Raum, in dem du sprichst
- Gibt es sie in mehreren Räumen und in deinem nicht, fragt der Butler nach

Name und Auswahl müssen vorkommen, „Zocken“ allein reicht nicht. Listen zu Toren, Türen, Schlössern und Alarmanlagen verstellt der Butler nie. Heißt die Liste anders, als du sie nennst, gib ihr in Home Assistant einen Alias. Szenen von Home Assistant selbst startest du nach der Freigabe mit „Aktiviere …“.

## Der Satz

Zum Beispiel `[wir] gehen (schlafen|ins Bett)`: Wörter in eckigen Klammern sind freiwillig, in runden Klammern reicht eines davon.

## Die Bausteine

| Baustein | Was du auswählst |
|---|---|
| Licht, Rollläden | Bereiche, Geräte oder einzelne Entitäten, und was sie tun sollen |
| Heizung/Klima | Geräte, Betriebsart und Temperatur |
| Musik | Lautsprecher und etwas aus seiner Bibliothek, auf Wunsch dort, wo du sprichst |
| Weiteres Gerät, Szene, Skript | aus einer Liste |
| Befehle als Satz | Sätze, die Home Assistant versteht, etwa „Schalte alle Lichter aus“ |
| Weitere Aktionen | alles, was eine Automation kann. Variablen: `sentence`, `area`, `device_id`, `satellite_id` |
| Antwort | einer von mehreren Texten. Ein einzelnes `-` heißt: nichts sagen |

<img src="https://raw.githubusercontent.com/777Timo/assist-butler/main/docs/images/eigener_satz.png" width="420" alt="Eigener Satz mit Bausteinen">

Die Übersicht zeigt, ob Home Assistant deine Befehle versteht. **Jetzt ausprobieren** führt alles einmal wirklich aus, bevor du speicherst.

## Gut zu wissen

- Eigene Sätze haben Vorrang und brauchen keine KI.
- Jeder in Hörweite kann sie sagen, auch der Fernseher. Überleg es dir gut, bevor du damit etwas Wichtiges auslöst.
- Tore, Türen und Schlösser gibt es nicht als Baustein.
- Endet deine Antwort mit einem Fragezeichen, hört der Butler danach weiter zu. Das gilt auch für Automationen mit Satz-Auslöser.
