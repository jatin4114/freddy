<p align="center"><img src="teddy.png" width="96" alt="Freddy"></p>

# Freddy

A personal companion I built for my own room. It runs on my Windows PC and an Android phone and works like a
roommate that knows my routine: it recognises me when I sit down at the desk and greets me in Hinglish, wakes me
up with a song and the lights, keeps my reminders, says good night at bedtime and nudges me to stand up when I
have been sitting too long.

**Everything that can run locally does.** Face recognition (OpenCV), the voice (Kokoro TTS) and the brain
(`gemma3:4b` in Ollama) all run on the PC. Only sync between the PC and the phone goes through a free
Supabase project.

| Folder | What it is |
|---|---|
| [`pc/`](pc) | Stage 1, the PC hub: Python service, local web dashboard, camera, voice, alarm, lights |
| [`phone/`](phone) | Stage 2, the Flutter Android app: backup alarm, reminders, sleep from Health Connect, chat, live PC status |

## What it does

- **Knows it's me.** The webcam checks for my face (OpenCV YuNet + SFace) and ignores anyone else. Only face
  signatures are stored, never photos.
- **Talks like a friend.** Greetings, nudges and replies are written by a local LLM from the facts of the moment
  (time, weather, calendar, reminders) and spoken in a Hinglish voice.
- **An alarm that's hard to sleep through.** It connects the Bluetooth speaker ahead of time, preloads a song from
  a YouTube playlist so it starts the instant the alarm rings, ramps the volume and the smart bulbs up, and if I
  don't stop it, the phone rings a backup alarm and the watch buzzes.
- **Reminders in plain words.** "remind me in 20 min to drink water" or "kal 9 baje dentist call yaad dilana"
  from the phone, the dashboard or by voice.
- **Bedtime and desk habits.** Good night at bedtime, camera off until morning, a stand-up nudge after long
  sitting, and one late-night nudge if I'm still at the desk.
- **Smart lights.** WiZ and Tuya bulbs on the local Wi-Fi, with a sunrise fade for the alarm.
- **One settings list, two screens.** The PC publishes a settings schema; the web dashboard and the phone draw
  their settings panels from it, so a new setting appears on both with no app update.
- **A daily coach.** A Claude scheduled task reads last night's sleep and writes the day's training and food plan,
  which Freddy can talk about.

## Architecture

```mermaid
flowchart LR
    cam[Webcam] --> presence[Face check<br/>OpenCV]
    presence --> app[Freddy service<br/>Python]
    app --> brain[Local LLM<br/>Ollama gemma3:4b]
    app --> voice[Kokoro TTS] --> speaker[Bluetooth speaker]
    app --> lights[WiZ / Tuya bulbs]
    app --> dash[Web dashboard<br/>localhost]
    app <--> sb[(Supabase<br/>realtime + RLS)]
    sb <--> phone[Flutter app<br/>Android + Watch]
    app --> ntfy[ntfy push]
```

## What I learned

- **Reliability beats features for an alarm.** The hard part was not playing a song, it was making sure it plays:
  connecting Bluetooth ahead of time, falling back to another speaker, a supervisor that restarts the process,
  and a phone backup that only rings if the PC alarm went unanswered.
- **Small local models need tight prompts.** `gemma3:4b` writes good Hinglish lines only with few-shot examples
  and a short list of facts; open-ended prompts drift.
- **Realtime sync needs a source of truth.** The PC owns the state and publishes it; the phone sends commands and
  renders what comes back, which kept the two from fighting.
- **Privacy by design.** No photos saved, secrets kept out of git, row-level security on every table, and a
  camera secret that can be rotated in one tap.

## Run it

See [`pc/README.md`](pc/README.md) for the PC setup (Python, Ollama and a webcam) and
[`phone/README.md`](phone/README.md) for building the app with your own Supabase project.

Both have tests: `python -m pytest tests` in `pc/` and `flutter test` in `phone/`.
