# Changelog

## 0.9.1

- The casual style is a lot more casual: "Geht klar, Licht ist an" instead of "Bitte sehr, Licht". Your own responses stay as they are
- The AI that answers questions about the home is asked to sound like that, too (German)

## 0.9.0

- New page **Not understood** under Test and improve: shows the latest sentences nobody understood, also misheard ones. Pick one, say what was meant, and it works next time, without an AI. At most 30 sentences are kept for 7 days, only in Home Assistant. Turn it off on the same page

## 0.8.1

- Learned sentences: the page says if nothing has been learned yet and why, and lists sentences understood once. Tick one to learn it right away
- Choice of the AI: shows the name of the integration instead of an address, such as "Ollama"

## 0.8.0

- Setup: the default assistant and an AI it uses already are preselected, and at the end you get example sentences about your own devices
- One choice for the AI instead of one for each task. A different one for each is still possible under Advanced
- The settings menu has four entries instead of up to 13, with a short explanation for each. What hardly anybody needs is under Advanced. Your settings stay as they are
- Test a sentence: names only the devices a sentence really acts on. A request for music no longer lists the lights in the room, and it says so if no exposed player there can search for music

## 0.7.0

- Own sentences from building blocks: pick lights, covers, heating, music, other devices, scenes and scripts instead of writing commands. Music can play where somebody speaks. Existing entries stay as they are
- The overview of an own sentence tells you whether Home Assistant understands its commands, and warns if another entry has the same sentence. "Try it now" carries it out once before you save
- New page **Test a sentence**: who would take it, and what for. Nothing is switched and no AI is asked
- New page **Labels**: pick the labels that allow reading and those that exclude. They work on entities and devices, excluding also on whole areas, and can be changed anywhere in Home Assistant. What you decline by voice gets the label, too. The old lists become labels when you save the page **Readable values and suggestions**
- New page **Check what is exposed**: finds excluded devices, gates, doors, locks and alarms that are still exposed to Assist, and withdraws them if you like
- What is excluded is not read any more either, even if it is exposed to Assist
- Keeps listening after "Pardon?", so you can repeat the sentence without the wake word. Only once, and only if the butler is set up to reply to what it does not understand
- Offers the right device if another one in the same area is excluded: the air conditioner in the garage, not the one of the car parked there

## 0.6.0

- Learns: a sentence the AI has translated the same way twice in the same area is carried out at once from then on, without asking the AI. Say "wrong" right afterwards to have it forgotten. Off by default, under **Learned sentences**, where you can also see and delete what was learned
- Quieter television and music: turns players in the same area down while a satellite is listening, asking or answering, and up again afterwards. With a switch and a volume entity for each player
- Asks back if a device was named but the rest got lost: "Lamp Armin" – "What should I do with Lamp?" – "On"
- Your own sentences and routines: "We are going to bed" → commands, any actions, and your own reply

## 0.5.0

- New action for your automations: `assist_butler.ask_yes_no` asks a question on a voice satellite, understands answers such as "yup", "sure" or "not now", and asks once more if the answer is unclear
- Understands more ways to say yes and no in answers to its own questions

## 0.4.4

- Says something while an AI is thinking: "Let me dig through your devices." Many different texts, never the same one twice in a row, and your own if you like. Only for questions that take a moment; commands are as fast as before. Off by default, under **Style and behavior → Say something while thinking**

## 0.4.3

- Offers devices, too: "Turn on the desk lamp" → "Desk lamp isn't exposed to me yet. Do you want to expose the device?" A "yes" exposes the device to Assist and carries out the command. Off by default: choose **Readable values and suggestions → Offer what is not allowed yet → For reading and switching**. Locks, alarms, garage doors and gates are never offered
- If an answer to one of its own questions is not understood, the butler says so instead of falling silent (if it is set up to reply to what it does not understand)
- Clearer questions: "Do you want to allow it?" instead of "Shall I from now on?"

## 0.4.2

- Suggests sensors that would answer a question but cannot be read yet: "There's Garage humidity, but I'm not allowed to read it yet. Shall I from now on?" The search is local, only reading can be allowed by voice, and doors, locks, motion and presence are never suggested
- What you allow gets the label "Assist Butler". New page **Readable values** to edit the list and to undo what was allowed or declined
- Names the device if it only needs to be exposed to Assist
- Understands questions about the home with one misheard word
- Fewer reactions to questions people ask each other
- Safeguard: "all the lights in the hall" can no longer turn into all the lights of the home

## 0.4.1

- The response style also decides how the AI speaks to you: casual, or formal like a butler
- Ask your agent by name: "Ask Jeeves why the sky is blue" (**Style and behavior → Names of the agent**)
- Questions about the home are corrected before they go to the AI that answers them, and an answer to "Which one?" is combined with the question before
- "Where is it coldest?" and "Is anyone at home?" are faster and no longer left to the AI to work out
- An AI that takes too long to pick values is cut short
- Fix: "I don't know how full it is" counted as an answer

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
