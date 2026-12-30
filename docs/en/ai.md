[← Back to the overview](../../README.en.md)

# An AI, if you like

The butler does not need an AI. It helps with loosely worded sentences and open questions. Under **Configure → Style and AI → AI** pick one that is already set up in Home Assistant. An AI on the internet may cost money.

## Loosely worded sentences

"It's too dark for me" becomes "Turn on the lights in the living room".

1. Home Assistant and the butler always go first, and scraps of conversation are filtered out. Only the rest goes to the AI.
2. The AI gets the sentence, the room of the speaker, the names of your rooms, the allowed commands and your hints. It has no access to your home.
3. It rewrites the sentence as allowed commands. Anything else is thrown away.
4. Home Assistant carries out the commands, and the butler answers in your style.

If something is missing, the butler asks back: "Which room?"

You can help it under **Advanced**:

- **Hints about your home:** nicknames, words that are often misheard, which rooms have blinds
- **More allowed commands:** sentences Home Assistant already understands, such as `Play {text}`. The built-in commands exist in English and German; in other languages add your own
- **Names of the agent:** "Ask Jeeves why the sky is blue" goes straight to it

## Questions about the home

"How far can I still get with the car?" For these pick an **AI for questions about the home** on the same page. It picks the values it needs from a list of names and answers from those only. It cannot switch anything. An answer with a number that is not among the values is thrown away.

For questions about earlier or later ("When was the front door opened?", "What will the weather be like tomorrow?") it also gets history, statistics and forecast. For ten minutes it understands "And yesterday?" as a follow-up.

If it is another AI than the one for free sentences, it is asked first, and the one on the internet has less to do. Only then are there small talk and "Did anything special happen today?".

It gets the names and values of everything that is exposed to Assist or [readable](access.md). With a local AI that stays in your home. Small models can be wrong, so do not rely on them for doors and locks.

### If it is not sure

The butler checks whether its answer fits the question. If it has doubts or finds nothing, it asks you for advice:

> "Is the dryer running?" – "I do not know that. Do you have a tip where I should look?"
> "Look at the plug in the basement." – "Yes, it needs 412 watts. Is that right?"
> "Yes." – "Good, I will remember that."

- A tip is only remembered after your "yes". It applies to similar questions about the same room.
- You can also help without being asked, right after an answer: "No, look at the plug in the basement."
- All tips are under **Configure → Test and improve → Learned sentences**. Untick one to forget it.
- If there is something that fits but may not be read, it says so.
- It cannot check whether the content is true, only whether the answer fits the question.
- Turn this off under **Style and AI → AI → Ask if in doubt**.

## Learned sentences

Once the AI has translated a sentence the same way twice in the same room, the butler carries it out at once from then on: faster, free, and without internet access. Turn it on under **Configure → Test and improve → Learned sentences**.

- "Wrong" within a minute makes it forget the sentence. That does not undo what was done.
- The page shows everything learned. Untick a sentence to forget it. Under **Understood once** you can take over sentences right away.
- It is off by default, as it stores what was said. That stays in Home Assistant and is deleted with the integration.

## Say something while thinking

"Let me dig through your devices." That is how the butler bridges the wait if an AI takes longer. Commands that work without an AI never wait for it.

- The voice has to be able to start before the answer is complete, such as Home Assistant Cloud or Piper.
- The device has to play an answer while it is still being written. On Echo devices with TECHO5: set **Reply delivery** to **Early** and **Reply buffer** to less than a second.
- If one of them cannot do that, you hear the text only together with the answer, so better leave it off.
