# Changelog

## 0.12.0

[Auf Deutsch lesen](https://github.com/777Timo/assist-butler/blob/main/docs/de/neu.md)

Writes new remarks at night if you like, and asks for a tip instead of giving an answer that does not fit. Restart Home Assistant after the update.

- New remarks at night: an AI writes a few new ones for what you hear most often, in the style you chose, and new fillers for while it is thinking. Off by default, as an AI may cost something. See **Style and AI → New remarks at night**
- Doubts: if an answer does not seem to fit the question, or there is none, the butler asks you for a tip ("Look at the plug in the basement"), tries again, and remembers the tip if you confirm the answer. Can be turned off under **Style and AI → AI**
- It says so if there is something that fits but may not be read
- "What was the heating set to yesterday?" is answered from the history of the thermostat
- Numbers without statistics have a history too
- After "In which room?", all lamps of the room are meant, not only the one with a matching name

## 0.11.1

[Auf Deutsch lesen](https://github.com/777Timo/assist-butler/blob/main/docs/de/neu.md)

Fixes own sentences that failed after a restart, and lets you take back the last command. Restart Home Assistant after the update.

- Own sentences with several variables in one step kept failing after a restart, if one needed another. If you have one, put its variables in the right order again and save it
- "Back" or "Undo that" offers what it was like before ("Shall I turn the lamp off again?") and puts it back if you agree, also after your own sentences and scripts. Never for locks, alarms and garage doors
- "Again" or "Do it again" asks whether to repeat the last command
- "Cancel" works like "Stop"
- A single "Back." or "Yes." is no longer taken for a question about news

## 0.11.0

[Auf Deutsch lesen](https://github.com/777Timo/assist-butler/blob/main/docs/de/neu.md)

The butler knows who is typing, works out times itself instead of leaving that to a small AI, and can take over your automations with a sentence trigger.

### After the update

- Restart Home Assistant. Your settings, sentences and responses stay
- In the chat, the butler now says your name now and then. This can be turned off under **People**

### Privacy

- **Names stay at home:** Names of people in earlier answers are hidden from an agent that is not in your home. Until now it could read them along with the conversation. What you type yourself is passed on as before

### In the chat

- **Knows who is typing:** Understands "I" and "my", and has a style for every person if you like. Needs a user account that is linked to a person
- **While you were away:** "Did anything happen while I was away?" is answered for exactly that time
- **"Was I at home at 11?":** Worked out from the times, also for "And at 12?" and "Check whether I was at home then"
- **Looks again:** If you object, the last question is answered once more. If nothing else comes out, the butler says so

### Your own sentences

- **Rooms:** "Time to tinker" only counts in the garage. Elsewhere the butler asks first, or stays silent, which helps against the television. The same sentence can do something else in every room
- **Replies that depend on how things are:** `set_conversation_response` works in the actions, also within if-then, and `{words}` can be anything. That way, automations with a sentence trigger can be moved into the butler

### Questions about your home

- **"Are there any updates?"** is answered without an AI. Update entities need not be exposed for that; the label **Assist Butler: never** excludes them
- **Holidays:** Knows which day "New Year's Eve" is, and throws away an answer with a wrong date or weekday
- **Fixed:** A restart of Home Assistant looked like something had been turned off and on again
- **Fixed:** Asked about yesterday, the butler did not know the times and sometimes made them up
- **Fixed:** A misheard "no" after a question of the butler led to an answer about something else

## 0.10.1

- **Fixed:** With voice recognition turned on, saving the settings twice within a few seconds could stop the butler until Home Assistant was restarted

## 0.10.0

[Auf Deutsch lesen](https://github.com/777Timo/assist-butler/blob/main/docs/de/neu.md)

The butler understands questions about your home much better, asks instead of guessing, and can be talked to. Most of it needs an AI, and works best with one in your home that answers before the one on the internet.

### After the update

- Restart Home Assistant. Your settings, sentences and responses stay
- If the AI for questions about your home is another one than the AI that translates, it is now asked first. This can be turned off under the advanced AI settings
- If you chose **Reply briefly** for what was not understood, the butler now asks "Do you mean me?", also after scraps of conversation. By default it still stays silent
- There is a new label, **Assist Butler: report**

### Questions about your home

- **Earlier and later:** "When did Tom come home?", "How much solar power was there yesterday?", "What will the weather be like on Thursday?" Needs the recorder
- **"And yesterday?":** For ten minutes the butler remembers the last five questions of a room. If you say that an answer was wrong, it tries again
- **Asks instead of guessing:** If it only finds something with another name, it asks: "Do you mean that?". Say "No, the fireplace", and it remembers what you call it
- **"Why is it so cold?":** It says what is measured instead of making up a reason, and offers to ask the AI you set up for everything else. A question for a reason never switches anything
- **"Did anything special happen?":** Alarms and faults, what has been open for hours, what has stopped answering, and rooms that were warmer or colder than all week. No AI makes up the answer. Smoke detectors, faults and alarms with the label **Assist Butler: report** count, too, and only for this question
- **On, off, normal:** Home Assistant calls a fireplace that is off "normal". The AI now gets the state together with the device class: "off, not hot"
- Answers that contradict the values, or name a room that is in none of them, are thrown away

### Conversation

- **"Do you mean me?":** Asked once if you chose **Reply briefly**. Answer with yes, no, or right away with a command or a question. No answer, and it is quiet
- **Small talk:** "How are you?" gets an answer, from the AI you set up for everything else
- "No, you need not do that" is a no
- In a chat window, questions need no question mark, and there is always an answer

### Less for the AI on the internet

- The AI in your home answers questions itself, and finds out whether a command means the same as one already learned. What is switched never comes from that AI, and doors, locks and alarms are left out. Whatever is not certain still goes to the AI that translates

### Experiment: who is speaking?

- Shows whom the butler would have recognized by voice, and changes nothing it does. Everything stays in your Home Assistant, sound is never kept. Off by default, under **Configure → Test and improve → Who is speaking? (experiment)**. Uses the models [WeSpeaker](https://github.com/wenet-e2e/wespeaker) ResNet34-LM (CC BY 4.0) and [3D-Speaker](https://github.com/modelscope/3D-Speaker) CAM++ (Apache 2.0), which are downloaded when you turn it on

## 0.9.2

[Auf Deutsch lesen](https://github.com/777Timo/assist-butler/blob/main/docs/de/neu.md)

The biggest version so far: lights, shutters, music and heating work without an AI, and the butler has character.

### After the update

- Restart Home Assistant. Your settings, sentences and responses stay
- A remark may now follow a reply. Set **Remarks** to 0 % under **Style and behavior** if you do not want any
- **Test and improve > Check your home** shows voice devices and exposed devices without an area, and names used twice

### Character

- **Eight characters** in German: Harald, Henry, Theo, Robo, Eddi, Mutti, Sam and Trixi
- **Own styles**, written by an AI or by hand, to be shared as a file. An AI that answers questions plays along
- Switch with the new select entity **Style** or by voice: "Sprich wie Harald", "Rede wieder normal"
- **Remarks and questions** after a reply, from 0 to 100 %. All texts are used equally often

### Lights

- "Ceiling light on" is the one in your room. If there is none, the butler asks
- **Brighter, darker and percent** for one light or the room. It asks which one if there are several. "Lights 50%" no longer turns on lights that are off, unless all of them are
- "Too bright", "off again" and "undo" are about what you have just switched, for ten minutes
- **Several rooms:** "Office and kitchen lights off", "Lights in the whole house off"
- **Questions:** "Is the ceiling light on?", "Are all lights off?"

### Shutters and blinds

- "Office shutter down", "to 30%", "up a bit", "stop", "All shutters down"
- **Questions:** "Are the shutters closed?", "How far open is the shutter?"
- "Brighter" by day offers to open a closed shutter first. This can be turned off
- If it is about another room, the answer names it
- While a shutter is on its way, a mere "stop" is enough

### Scenes, music, heating and announcements

- **Lists to choose from** without any setup: "Set the office scene to movie" works for dropdown helpers and for the options of a device. "Which scene is on in the office?" tells you what is selected
- **Music and radio** once you have picked speakers: "Spiele Nena", "Radio an", "leiser", "Musik aus"
- **Heating and air conditioning:** a temperature turns the device on, too. "Kühle …" cools, "Klima aus" turns it off
- **Speakers for each voice device:** what it plays on, and what is turned down while it listens. Players that are paused are left alone
- **Announcements with a number** for automations and Node-RED: `assist_butler.announce`, with chime and quiet hours

### Conversation

- No more pretending: if something was on, off, open or closed already, the butler says so
- After "pardon?" it listens, and the question before is still open
- Answers that were not heard well and names that are spelled differently are matched: "hexabon" is "hexagon"
- If something else comes up right after a question, the butler asks before it does anything
- Replies of your own sentences and automations that end with a question mark keep it listening
- A number alone, such as "30", no longer changes the heating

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
