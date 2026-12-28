[← Zur Übersicht](../../README.md)

# Mit einer KI einrichten

[AI_SETUP.md](../../AI_SETUP.md) ist eine Übergabe an einen KI-Chat deiner Wahl: hineinkopieren oder anhängen. Die KI fragt zuerst, ob du das möchtest, findet heraus, was du brauchst, und führt dich dann Schritt für Schritt. Antwortet sie auf Englisch, schreib „Bitte auf Deutsch“ dazu.

Die Datei nennt der KI ihre Grenzen: nur Assist Butler, jede Änderung erst nach deinem Ja, keine Passwörter, keine Schlösser oder Alarmanlagen. Gegen eine gefälschte Kopie hilft das allein nicht, deshalb:

- Nimm die Datei nur aus diesem Repository und lies sie. Es ist einfacher Text ohne Verstecktes, das wird bei jeder Änderung automatisch geprüft.
- Vergleiche die Prüfsumme (`shasum -a 256 AI_SETUP.md`, unter Windows `certutil -hashfile AI_SETUP.md SHA256`):

```text
fea67ed5cc529d853a45f5a04e041fd9008b680a84e0cc4319f265183e703fa1
```

- Eine KI, die nur chatten kann, reicht. Überleg es dir gut, bevor du einer Zugriff auf dein Home Assistant gibst.
