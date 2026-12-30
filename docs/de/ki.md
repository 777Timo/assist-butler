[← Zur Übersicht](../../README.md)

# KI, wenn du willst

Der Butler braucht keine KI. Sie hilft bei freien Sätzen und offenen Fragen. Unter **Konfigurieren → Stil und KI → KI** wählst du eine, die in Home Assistant schon eingerichtet ist. Eine KI im Internet kann Geld kosten.

## Freie Sätze

„Mir ist zu dunkel“ wird zu „Schalte das Licht im Wohnzimmer an“.

1. Home Assistant und der Butler sind immer zuerst dran, Gesprächsfetzen werden aussortiert. Nur der Rest geht an die KI.
2. Die KI bekommt den Satz, den Raum des Sprechers, die Namen deiner Räume, die erlaubten Befehle und deine Hinweise. Sie hat keinen Zugriff auf dein Zuhause.
3. Sie schreibt den Satz in erlaubte Befehle um. Alles andere wird verworfen.
4. Home Assistant führt die Befehle aus, und der Butler antwortet in deinem Stil.

Fehlt etwas, fragt der Butler nach: „In welchem Raum?“

Unter **Erweitert** kannst du nachhelfen:

- **Hinweise zu deinem Zuhause:** Spitznamen, oft falsch verstandene Wörter, welche Räume Rollläden haben
- **Weitere erlaubte Befehle:** Sätze, die Home Assistant schon versteht, zum Beispiel `Spiele {text}`
- **Namen des Agenten:** Sprichst du ihn mit Namen an, geht die Frage direkt an ihn

## Fragen ans Haus

„Wie weit komme ich noch mit dem Auto?“ Dafür wählst du auf derselben Seite eine **KI für Fragen ans Haus**. Sie sucht sich aus einer Namensliste die nötigen Werte und antwortet nur daraus. Schalten kann sie nichts. Enthält eine Antwort eine Zahl, die nicht in den Werten steht, wird sie verworfen.

Geht es um früher oder später („Wann ging die Haustür auf?“, „Wie wird das Wetter morgen?“), bekommt sie auch Verlauf, Statistik und Vorhersage. „Und gestern?“ versteht sie zehn Minuten lang als Fortsetzung.

Ist es eine andere KI als die für freie Sätze, ist sie zuerst dran, und die im Internet bekommt weniger zu tun. Nur dann gibt es auch den Tagesrückblick („Gab es heute etwas Besonderes?“) und Smalltalk.

Sie bekommt Namen und Werte von allem, was für Assist freigegeben ist oder als [lesbar](freigaben.md) gilt. Mit einer lokalen KI bleibt das im Haus. Kleine Modelle können sich irren, verlass dich bei Türen und Schlössern nicht darauf.

### Wenn er sich nicht sicher ist

Der Butler prüft, ob seine Antwort zur Frage passt. Zweifelt er oder findet er nichts, fragt er dich um Rat:

> „Läuft der Trockner?“ – „Das weiß ich nicht. Hast du einen Tipp, wo ich nachsehen soll?“
> „Schau auf die Steckdose im Keller.“ – „Ja, sie braucht 412 Watt. Stimmt das?“
> „Ja.“ – „Gut, das merke ich mir.“

- Gemerkt wird ein Tipp nur nach deinem „Ja“. Er gilt für ähnliche Fragen zum selben Raum.
- Du kannst auch ungefragt nachhelfen, direkt nach einer Antwort: „Nein, schau auf die Steckdose im Keller.“
- Alle Tipps stehen unter **Konfigurieren → Testen und verbessern → Gelernte Sätze**. Haken weg, und er ist vergessen.
- Gibt es etwas Passendes, das er nicht lesen darf, sagt er das.
- Ob der Inhalt stimmt, kann er nicht prüfen, nur ob die Antwort zur Frage passt.
- Abschalten kannst du das unter **Stil und KI → KI → Bei Zweifeln nachfragen**.

## Gelernte Sätze

Hat die KI einen Satz im selben Raum zweimal gleich übersetzt, führt der Butler ihn künftig sofort aus: schneller, kostenlos und ohne Internet. Einschalten kannst du das unter **Konfigurieren → Testen und verbessern → Gelernte Sätze**.

- „Falsch“ innerhalb einer Minute lässt ihn den Satz vergessen. Rückgängig gemacht wird dabei nichts.
- Die Seite zeigt alles Gelernte. Nimm den Haken weg, um etwas zu vergessen. Unter **Einmal verstanden** kannst du Sätze sofort übernehmen.
- Ab Werk ist es aus, weil dabei gespeichert wird, was gesagt wurde. Das bleibt in Home Assistant und verschwindet mit der Integration.

## Beim Nachdenken etwas sagen

„Ich wühle mal in deinen Geräten.“ So überbrückt der Butler die Wartezeit, wenn eine KI länger braucht. Befehle, die ohne KI gehen, werden dadurch nie langsamer.

- Die Stimme muss beginnen können, bevor die Antwort fertig ist, etwa Home Assistant Cloud oder Piper.
- Das Gerät muss eine Antwort abspielen können, während sie entsteht. Bei Echos mit TECHO5: **Reply delivery** auf **Early**, **Reply buffer** unter einer Sekunde.
- Kann eines davon das nicht, hörst du den Text erst zusammen mit der Antwort. Dann lass es besser aus.
