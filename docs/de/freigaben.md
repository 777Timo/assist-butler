[← Zur Übersicht](../../README.md)

# Freigaben und Labels

## Was geschaltet werden darf

Das entscheidest du in Home Assistant unter **Einstellungen → Sprachassistenten → Freigeben**. Was dort freigegeben ist, kann Home Assistant auf Zuruf schalten, auch wenn der Butler es in Ruhe lässt.

**Konfigurieren → Geräte → Freigaben prüfen** findet Ausgeschlossenes, Tore, Türen, Schlösser und Alarmanlagen, die trotzdem freigegeben sind, und nimmt die Freigabe auf Wunsch zurück.

## Was gelesen werden darf

Für [Fragen ans Haus](ki.md) darf die KI alles lesen, was freigegeben ist, und zusätzlich die lesbaren Werte unter **Konfigurieren → Geräte → Lesbare Werte und Vorschläge**. Lesen erlaubt nie das Schalten.

## Vorschläge

Gibt es zu deiner Frage einen Sensor, der noch nicht lesbar ist, bietet der Butler ihn an: „Soll ich ihn lesen dürfen?“ Nach einem „Nein“ fragt er bei diesem Sensor nicht wieder. Gesucht wird lokal, keine KI erfährt dabei neue Namen. Türen, Schlösser, Bewegung, Anwesenheit, Kameras und Personen schlägt er nie vor.

Dasselbe geht für Geräte zum Schalten, ab Werk aber nicht. Stell dafür **Nicht Freigegebenes anbieten** auf **Zum Lesen und Schalten**.

- Ein „Ja“ kann jeder im Raum sagen. Es gibt das Gerät für Assist frei und führt den Befehl aus. Danach können es auch deine anderen Assist-Agenten benutzen, auch eine KI im Internet.
- Ein „Nein“ schließt das Gerät aus.
- Schlösser, Alarmanlagen, Garagentore und Tore bietet er nie an. An einem Schalter kann aber alles hängen: Schließ aus, was niemand per Sprache schalten soll, etwa den Kühlschrank.

## Labels

Unter **Konfigurieren → Geräte → Labels** legst du fest, welche Labels aus Home Assistant gelten:

- **Darf gelesen werden:** für Entitäten und Geräte
- **Zählt für „Gab es etwas Besonderes?“:** für Entitäten und Geräte. Gedacht für Melder für Rauch und Wasser, Störungen und Alarme. Sie zählen nur für diese Frage und kommen anderen Fragen nicht in die Quere. Ist einer davon nicht erreichbar, sagt der Butler auch das. Ohne Auswahl gilt das Label „Assist Butler: report“.
- **Ausgeschlossen:** für Entitäten, Geräte und ganze Bereiche. Es hat immer Vorrang: Der Butler liest sie nicht, bietet sie nicht an und benutzt sie nicht in Bausteinen.

Der Ausschluss im Butler ändert nichts an der Freigabe für Assist. Deshalb gibt es **Freigaben prüfen**.
