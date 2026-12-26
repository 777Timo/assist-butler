# Changelog

## 0.4.0

- Understand loosely worded sentences: an AI translates them into commands Home Assistant knows. Only allowed commands are carried out, and your own response style applies to them too
- Answer open questions about the home: an AI of your choice, ideally a local one, reads the values and cannot switch anything
- Ask back: when something is missing, when the butler is not sure what was meant, and before passing a question on to your agent
- Say so when nothing is exposed for a command, instead of "That did not work"
- Fix: a device that failed completely was reported as "only partly worked"

## 0.3.0

- Have responses written: describe the style, pick an AI set up in Home Assistant, check the draft, save
- Template to copy into any other AI chat
- Import from a text or a file, adding to your own responses or replacing them

## 0.2.0

- Pass on what Home Assistant does not understand to an agent of your choice
- Own responses for switching all lights
- Fix: loosely worded commands were ignored the first time
- Sentence triggers now come first, as in Home Assistant itself

## 0.1.0

First version: response styles, your own responses, silence for anything not understood, English and German.
