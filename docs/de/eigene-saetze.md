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

Für beliebige Wörter steht ein Name in geschweiften Klammern: `schalte auf {sender}`. In den Aktionen bekommst du sie mit `{{ slots.sender }}`, kleingeschrieben und ohne Satzzeichen. Mindestens ein festes Wort muss im Satz stehen, und ein Satz ohne Platzhalter geht immer vor.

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

## Antwort je nach Zustand

Unter **Weitere Aktionen** kannst du Wenn-Dann verwenden und mit „Antwort festlegen“ (`set_conversation_response`) sagen, was der Butler antwortet:

```yaml
- if: "{{ is_state('input_boolean.film', 'on') }}"
  then:
    - set_conversation_response: Läuft doch schon.
  else:
    - set_conversation_response: Film ab.
    - action: input_boolean.turn_on
      target:
        entity_id: input_boolean.film
```

Aktionen aus Automationen mit Satz-Auslöser kannst du so übernehmen: `trigger.sentence`, `trigger.slots`, `trigger.device_id` und `trigger.satellite_id` gibt es auch hier. Auf die Antwort wartet der Butler bis zu zwölf Sekunden. Sagen die Aktionen nichts, gilt die Antwort aus dem Baustein.

## Nur in bestimmten Räumen

„Wir schrauben“ gehört in die Garage, „Das Essen ist fertig“ in die Küche. Unter **Räume festlegen** gibst du an, wo ein Satz gilt. Hört ihn ein Gerät in einem anderen Raum, zum Beispiel vom Fernseher, passiert dort nichts von allein. Du wählst:

- **Erst nachfragen:** „Das klingt nach Garage. Soll ich es trotzdem machen?“ Erst nach einem Ja oder wenn du den Satz wiederholst, geht es los
- **Nichts tun und nichts sagen**

Im Chat weiß der Butler nicht, wo du bist, und fragt deshalb immer. Derselbe Satz darf in jedem Raum etwas anderes auslösen: Lege dafür mehrere Einträge mit verschiedenen Räumen an.

## Gut zu wissen

- Eigene Sätze haben Vorrang und brauchen keine KI.
- Jeder in Hörweite kann sie sagen, auch der Fernseher. Lege Räume fest, und überleg es dir gut, bevor du damit etwas Wichtiges auslöst.
- Tore, Türen und Schlösser gibt es nicht als Baustein.
- Endet deine Antwort mit einem Fragezeichen, hört der Butler danach weiter zu. Das gilt auch für Automationen mit Satz-Auslöser.
