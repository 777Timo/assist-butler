[← Back to the overview](../../README.en.md)

# Styles and replies

## Pick a style

You always pick exactly one style: **Neutral**, **Casual**, **Butler** or one of your own. Switch

- under **Configure → Style and AI → Style and behavior**,
- with the select entity **Style**, also in dashboards and automations,
- by voice: "Talk like a pirate", "Talk normally again", "Which styles are there?"

The style applies to all voice devices.

## A style for everybody

If somebody types in the chat, the butler knows who it is by the user account. In Home Assistant, that account has to be linked to a person. Then the butler

- understands "Am I at home?" and "How warm is it in my office?"
- replies in the style of that person: **Configure → Style and AI → People**
- calls them by their name now and then. How often can be set there

This is not about permissions. Tablets and accounts without a person stay neutral, and at a speaker it does not know who is talking. The name is put in at home; an AI on the internet is not told who is typing. It does get to see names of rooms such as "Tom's office", and names you type yourself.

## Characters

Eight characters come with the butler, in German so far. They are in the list if Home Assistant is set to German: Harald (polite and eerily calm), Henry (British butler with dry humor), Theo (formal, but curious like a child), Robo (terse and brutally honest), Eddi (jealous home computer), Mutti (overprotective mom), Sam (warm, curious, dreamy) and Trixi (cheeky and sarcastic). The [files](../../custom_components/assist_butler/characters/de) show how they work. They are inspired by movie characters, but not affiliated with the movies, and all texts are our own. Characters in other languages are welcome.

## Remarks and questions

A reply is a clear confirmation ("The light is on.") and, if you like, a remark and a question ("Anything else?"). Set how often they come under **Style and behavior** or with the sliders **Remarks** and **Questions afterwards**, from 0 to 100 %. There is never a remark after something went wrong. All texts are used equally often.

### New remarks at night

To keep things from getting boring, an AI can write new remarks at about 3 in the morning: **Configure → Style and AI → New remarks at night**. This is off by default.

- It only writes after days with remarks, for the three occasions that need new ones most, at most four each. If you heard any that day, it also writes four new fillers each ("Let me dig through your devices").
- At most twelve new ones are kept for each occasion. Those heard most often go first. Your own texts and those of the style always stay.
- The page shows all new remarks. Untick one and it will not come back.
- The AI only gets the description of the style and its remarks, nothing about your home. Texts with names of people are left out.
- An AI on the internet may cost something, usually less than a cent per night. Small local models often just copy or write clumsily. Try it with **Write some right now**.

## Make a style of your own

Under **Configure → Style and AI → Own styles** enter a name and a description, such as a pirate. An AI writes the texts, or you paste your own. **In a few words** describes it in the list of styles. The style it is based on only steps in if yours has no text for something. **Import from a file** and **Export** share whole styles, including the description for the AI.

## Change single replies

Under **Configure → Style and AI → Your own responses** write texts that apply in every style, unless your own style has one for that occasion.

- Leave a field empty to use the text of the style.
- A single `-` means: do it, but say nothing.
- Some occasions know placeholders such as `{area}`, `{name}` or `{temperature}`. A text is only used if all of its placeholders are known, so add at least one without any.
- **Have responses written:** describe the tone, pick an AI, check the draft. The AI only gets your description and the list of occasions, nothing about your home. After that the texts are used locally.
- **Export and import** work with a text or a file:

```yaml
light_on:
  - Let there be light.
  - "{name} is on."
light_off:
  - "-"
```

## Silence

If the wake word was only on TV, nobody wants to hear "Sorry, I couldn't understand that". So the butler filters out scraps of conversation. Under **Style and behavior** you decide whether it stays silent (default) or replies briefly to what it did not understand. With **Reply briefly** it asks once "Do you mean me?", also after scraps of conversation. If nothing sensible follows, it is quiet. If the TV is often on, better let it stay silent. The section **Advanced** has the strength of the filter, additional filler words and the maximum length.
