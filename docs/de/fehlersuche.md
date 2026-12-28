[← Zur Übersicht](../../README.md)

# Etwas klappt nicht?

| Was passiert | Wahrscheinlichster Grund |
|---|---|
| Antworten klingen wie vorher | Der Sprachassistent ist unter **Stil und Verhalten** nicht angehakt |
| Ein Gerät reagiert nicht | Es ist nicht freigegeben: **Einstellungen → Sprachassistenten → Freigeben** |
| „Heller“ oder „Rollladen runter“ klappt nicht | Dem Sprachgerät oder dem Gerät fehlt der Bereich |
| Das falsche Gerät reagiert | Zwei ähnliche Namen. „Schreibtisch 10 %“ kann als „Schreibtisch 1“ ankommen, wenn eine Lampe so heißt |
| Wörter werden falsch verstanden | Das ist die Spracherkennung, siehe unten |
| Der Fernseher bleibt laut | Fernseher und Sprachgerät sind in verschiedenen Bereichen |
| Antworten kommen spät | Eine KI ist beteiligt. Eigene und gelernte Sätze brauchen keine |

## So findest du den Grund

1. **Konfigurieren → Testen und verbessern → Zuhause prüfen** zeigt Sprachgeräte und Geräte ohne Bereich und doppelte Namen.
2. **Konfigurieren → Testen und verbessern → Satz testen** sagt dir, wer einen Satz übernehmen würde. Dabei wird nichts geschaltet und keine KI gefragt.
3. **Konfigurieren → Testen und verbessern → Nicht verstanden** zeigt die letzten Sätze, die niemand verstanden hat, auch Hörfehler. Wähle einen aus und sag, was gemeint war. Ab dann klappt er ohne KI.

<img src="https://raw.githubusercontent.com/777Timo/assist-butler/main/docs/images/nicht_verstanden.png" width="420" alt="Auswahl, was ein Satz bedeuten sollte">

Gemerkt werden höchstens 30 Sätze für 7 Tage, nur in Home Assistant. Ausschalten kannst du das auf derselben Seite, dann werden sie gelöscht.

## Wenn die Spracherkennung sich verhört

Was ankam, siehst du unter **Einstellungen → Sprachassistenten**, im Menü des Assistenten unter **Debug**.

**Wortliste für Whisper:** Betreibst du `wyoming-faster-whisper` selbst, kannst du ihm mit `--initial-prompt` ein paar typische Sätze mitgeben, etwa „Deckenlicht aus. Rollladen Küche hoch. Heller. Dunkler. Alle.“ Dann erkennt es deine Gerätenamen und kurze Wörter besser. Halte die Liste kurz: Bei undeutlicher Sprache kann auch einmal ein Satz daraus herauskommen, den niemand gesagt hat.

## Der Butler fragt nach

Nennt jemand ein freigegebenes Gerät, aber der Rest ging verloren, fragt der Butler: „Was soll ich mit der Stehlampe machen?“ Dafür braucht er eine [KI](ki.md). Schlösser, Tore und Alarmanlagen sind ausgenommen.

## Alles rückgängig machen

Lösch die Integration. Die Sprachassistenten bekommen ihre alten Einstellungen zurück. Was inzwischen für Assist freigegeben wurde, bleibt freigegeben.
