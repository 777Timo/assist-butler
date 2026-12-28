[← Back to the overview](../../README.en.md)

# Let an AI help you set it up

[AI_SETUP.md](../../AI_SETUP.md) is a handover you can paste into a chat with any AI assistant. The AI first asks whether you want its help, finds out what you need, and explains each step.

The file tells the AI its limits: only Assist Butler, every change only after your yes, no passwords, no locks or alarms. That alone does not stop a forged copy, so:

- Take the file only from this repository, and read it. It is plain text without anything hidden, which is checked automatically with every change.
- Compare its checksum (`shasum -a 256 AI_SETUP.md`, on Windows `certutil -hashfile AI_SETUP.md SHA256`):

```text
fea67ed5cc529d853a45f5a04e041fd9008b680a84e0cc4319f265183e703fa1
```

- An AI that can only chat is enough. Be careful with giving one access to your Home Assistant.
