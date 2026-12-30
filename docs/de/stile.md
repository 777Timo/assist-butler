[← Zur Übersicht](../../README.md)

# Stile und Antworten

## Stil wählen

Du wählst immer genau einen Stil: **Sachlich**, **Locker**, **Butler**, einen der acht Charaktere oder einen eigenen. Umschalten kannst du

- unter **Konfigurieren → Stil und KI → Stil und Verhalten**,
- mit der Auswahl-Entität **Stil**, auch in Dashboards und Automationen,
- per Sprache: „Sprich wie Harald“, „Rede wieder normal“, „Welche Stile gibt es?“

Der Stil gilt für alle Sprachgeräte.

## Ein Stil für jede Person

Schreibt jemand im Chat, erkennt der Butler am Benutzerkonto, wer es ist. Dafür muss das Konto in Home Assistant mit einer Person verknüpft sein. Dann

- versteht er „Bin ich zu Hause?“ und „Wie warm ist es in meinem Büro?“
- antwortet er im Stil dieser Person: **Konfigurieren → Stil und KI → Personen**
- spricht er sie ab und zu mit Namen an. Wie oft, stellst du dort ein

Rechte hängen daran nicht. Tablets und Konten ohne Person bleiben neutral, und am Lautsprecher weiß er nicht, wer spricht. Den Namen setzt der Butler zu Hause ein; einer KI im Internet sagt er nicht, wer schreibt. Raumnamen wie „Büro Tom“ und Namen, die du selbst tippst, bekommt sie aber zu sehen.

## Charaktere

Diese acht sind bei deutscher Spracheinstellung schon dabei:

| Stil | So klingt er | Ideengeber |
|---|---|---|
| [Harald](../../custom_components/assist_butler/characters/de/harald.yaml) | höflich und unheimlich ruhig | HAL 9000 aus „2001: Odyssee im Weltraum“ |
| [Henry](../../custom_components/assist_butler/characters/de/henry.yaml) | britischer Butler mit trockenem Humor | J.A.R.V.I.S. aus „Iron Man“ |
| [Theo](../../custom_components/assist_butler/characters/de/theo.yaml) | förmlich, aber neugierig wie ein Kind | Tau aus „Tau“ |
| [Robo](../../custom_components/assist_butler/characters/de/robo.yaml) | knapp und schonungslos ehrlich | TARS aus „Interstellar“ |
| [Eddi](../../custom_components/assist_butler/characters/de/eddi.yaml) | eifersüchtiger Heimcomputer | Edgar aus „Electric Dreams“ |
| [Mutti](../../custom_components/assist_butler/characters/de/mutti.yaml) | überfürsorgliche Haus-Mama | PAT aus „Smart House“ |
| [Sam](../../custom_components/assist_butler/characters/de/sam.yaml) | warmherzig, neugierig und verträumt | Samantha aus „Her“ |
| [Trixi](../../custom_components/assist_butler/characters/de/trixi.yaml) | vorlaut und sarkastisch | Jexi aus „Jexi“ |

Sie sind von Filmfiguren angeregt, haben mit den Filmen aber nichts zu tun. Alle Texte sind eigene. Willst du einen ändern, exportiere ihn und importiere deine Fassung.

## Sprüche und Nachfragen

Eine Antwort besteht aus einer klaren Bestätigung („Licht ist an.“) und, wenn du magst, einem Spruch und einer Nachfrage („Sonst noch was?“). Wie oft sie kommen, stellst du unter **Stil und Verhalten** oder mit den Reglern **Sprüche** und **Nachfragen** ein, von 0 bis 100 %. Bei Fehlern kommt nie ein Spruch. Alle Texte kommen gleich oft dran.

### Neue Sprüche über Nacht

Damit er nicht langweilig wird, kann eine KI nachts gegen 3 Uhr neue Sprüche schreiben: **Konfigurieren → Stil und KI → Neue Sprüche über Nacht**. Das ist ab Werk aus.

- Geschrieben wird nur nach Tagen mit Sprüchen, und zwar für die drei Anlässe, die am dringendsten neue brauchen, je höchstens vier. Dazu kommen je vier neue Füllsätze („Ich wühle mal in deinen Geräten“), wenn du an dem Tag welche gehört hast.
- Je Anlass bleiben höchstens zwölf neue. Die am häufigsten gehörten fallen zuerst weg. Deine eigenen Texte und die des Stils bleiben immer.
- Du siehst alle neuen Sprüche auf der Seite. Nimmst du einen Haken weg, kommt der Spruch nicht wieder.
- Die KI bekommt nur die Beschreibung des Stils und seine Sprüche, nichts über dein Zuhause. Texte mit Namen von Personen werden vorher weggelassen.
- Eine KI im Internet kann etwas kosten, meist weniger als einen Cent pro Nacht. Kleine lokale Modelle schreiben oft nur ab oder holprig. Probier es mit **Jetzt gleich welche schreiben** aus.

## Einen eigenen Stil anlegen

Unter **Konfigurieren → Stil und KI → Eigene Stile** trägst du Name und Beschreibung ein, zum Beispiel „Pirat“. Die Texte schreibt eine KI, oder du fügst eigene ein. Mit **In wenigen Worten** beschreibst du ihn für die Liste der Stile. Der Grundstil springt nur ein, wenn deinem Stil ein Text fehlt. Die mitgelieferten Charaktere haben für jeden Anlass eigene Texte. Über **Aus Datei importieren** und **Exportieren** gibst du ganze Stile weiter, samt Beschreibung für die KI.

## Einzelne Antworten ändern

Unter **Konfigurieren → Stil und KI → Eigene Antworten** schreibst du Texte, die in jedem Stil gelten, außer der eigene Stil hat dafür einen.

- Bleibt ein Feld leer, gilt der Text des Stils.
- Ein einzelnes `-` heißt: ausführen, aber nichts sagen.
- Manche Anlässe kennen Platzhalter wie `{area}`, `{name}` oder `{temperature}`. Ein Text kommt nur dran, wenn alle seine Platzhalter bekannt sind. Schreib also mindestens einen ohne.
- **Antworten schreiben lassen:** Beschreib den Ton, wähle eine KI, prüfe den Vorschlag. Die KI bekommt nur deine Beschreibung und die Liste der Anlässe, nichts über dein Zuhause. Danach gelten die Texte lokal.
- **Exportieren und importieren** geht als Text oder Datei:

```yaml
light_on:
  - Es werde Licht.
  - "{name} ist an."
light_off:
  - "-"
```

## Schweigen

Hat nur der Fernseher das Aktivierungswort gesagt, soll niemand „Das habe ich nicht verstanden“ hören. Deshalb filtert der Butler Gesprächsfetzen heraus. Unter **Stil und Verhalten** legst du fest, ob er bei Unverstandenem still bleibt (ab Werk) oder kurz antwortet. Bei **Kurz antworten** fragt er am Sprachgerät einmal „Meinst du mich?“, auch nach Gesprächsfetzen. Kommt darauf nichts Verständliches, ist er still. Läuft oft der Fernseher, lass ihn besser still bleiben. Der Abschnitt **Erweitert** enthält die Stärke des Filters, zusätzliche Füllwörter und die Höchstlänge.
