# Freddy

A personal companion that runs on a Windows PC. This folder is stage 1, the PC hub.

- **Greets you** in a Hinglish voice when the webcam (Kreo Owl) sees you sit down, and ignores anyone else.
- **Says good night** at bedtime, and keeps the camera off until morning.
- **Wakes you** with a song from your YouTube playlist on the Soundbar. It connects the Soundbar first, falls back to
  any working speaker, and buzzes your phone and watch if you do not stop it.
- **Reminds you** of things. Tell it on your phone, on the dashboard, or by talking to it in later stages.

Everything runs locally: the face check (OpenCV), the voice (Kokoro) and the brain (gemma3:4b in Ollama). Notifications
go out through ntfy.sh; the Freddy phone app talks to Freddy through Supabase.

## Daily use

| What | How |
|---|---|
| Dashboard | http://127.0.0.1:8765 (alarm, playlist, bedtime, reminders, tests) |
| Live camera | The Camera card on the dashboard: about 15 frames a second with a green box and score on your face (orange for anyone else). It streams only while the card is shown and the tab is visible; frames stay in memory. Recognition still runs 3 times a second. Only pages from this PC can open the stream. |
| Talk to Freddy | Chat or the mic in the Freddy phone app: `remind me in 20 min to drink water`, `kal 9 baje dentist call yaad dilana`, `alarm 6:30`, `alarm off`, `list`, `good night`, or just chat. ntfy is for notifications only; Freddy ignores text typed there (see *Safety* below). |
| Stop the alarm | The Stop button in the alarm window, the Freddy app, or the Stop button on the ntfy notification, or say or type `stop` in the app |
| Snooze | The Snooze button, or type `snooze` (10 minutes) |

## Setup (once)

1. **Face**: sit in front of the Kreo Owl and run the command below. Turn your head slowly left, right, up and down for about 15 seconds. No photos are saved, only face signatures in `data\face_signatures.npy`.
   ```powershell
   .venv\Scripts\python.exe enrol.py
   ```
   Later you can add samples (glasses, night light) with `--add`, or watch the live match score with `--check`.
   Freddy pauses its own camera while these run.
2. **Phone and watch**: install **ntfy** from the Play Store, tap +, and subscribe to the topic shown on the dashboard
   (it is also in `config.json`). Keep the topic private, since anyone who knows it can read Freddy's notifications. In ntfy's settings,
   turn on "Insistent max priority" so the backup alarm keeps ringing. Allow ntfy notifications on the Galaxy Watch in the
   Galaxy Wearable app.
3. **Songs**: make a YouTube playlist (public or unlisted) and paste its link on the dashboard. Freddy picks a song you
   have not heard in the last 14 days. If YouTube fails, it plays a file from `songs\`, then a chime.
   The song plays on youtube.com in its own window, which Freddy steers (volume ramp, ads muted and skipped when
   allowed), because most music videos refuse to play in an embedded player (error 150). While YouTube loads or
   shows an ad, the alarm window plays a file from `songs\`.
4. **Start with Windows**: run `tools\install-autostart.ps1`. Undo with `tools\uninstall-autostart.ps1`; stop the running
   copy with `tools\stop-freddy.ps1`.

## How the alarm works

- 10 minutes before the alarm, Freddy asks Windows to reconnect the Soundbar (Bluetooth) and keeps trying every minute.
- At alarm time it makes the Soundbar the default speaker (or keeps the current one if the Soundbar is not there), opens a
  small Chrome window (its own profile, `data\alarm-chrome`) and plays the song, starting at 30% volume and rising over a minute.
- Your phone gets a notification with Stop and Snooze buttons. If the alarm is still ringing after 3 minutes, a max-priority
  backup notification buzzes the phone and watch.
- When you stop it, Freddy says a short morning brief (sleep time since good night, today's reminders) and then puts the
  default speaker back the way it was.
- The PC is kept awake (not the screen) so alarms fire. Freddy does not wake a PC that is asleep or off.

## Files

| Path | What |
|---|---|
| `freddy/` | The app: `app.py` (main loop), `presence.py` (camera), `brain.py` (Ollama), `voice.py` (Kokoro), `alarm.py`, `audio_devices.py` (Bluetooth and default speaker), `notify.py` (ntfy), `server.py` + `web/` (dashboard), `remote.py` (phone camera), `cloud.py` + `realtime.py` (Supabase), `db.py` |
| `config.json` | Settings (created on first run; most can be changed on the dashboard) |
| `data/` | `freddy.db` (reminders, events, songs played), `freddy.log`, `supervise.log` (crash restarts), face signatures, the alarm window's browser profile |
| `models/` | YuNet face detector and SFace recogniser from opencv_zoo |
| `songs/` | Fallback alarm songs (royalty-free) |

Run it in a console for debugging: `.venv\Scripts\python.exe -m freddy` from this folder.

## Added 15 Dec 2026

| Feature | How it works |
|---|---|
| Sleep mode | One touch: **Sleep** in the dashboard's top bar or the phone app (it becomes **I'm up** while on). Bedtime and "good night" in chat run the same routine. Settings (Assistant > Night & sleep mode, or the phone): say good night on the PC, tell the phone, camera off until you are up, get the alarm speaker ready, run tonight's alarm check, lights leave / off / fade out over N min, voice commands off for the night. The defaults are the old good night (lights left alone, voice commands left on). It ends when the alarm is stopped, you say you are up, or after 12 h. API `/api/sleep`, `/api/wakeup`; phone commands `sleep`, `wakeup`. |
| Bedtime alarm check | 30 min before bedtime (`alarm_check_before_bed_min`) Freddy tries everything the alarm needs: it connects the speaker, reads its volume, pings the lights, plays YouTube muted and off-screen in the alarm's Chrome profile, checks the camera and the phone app. The phone gets "All set for 08:40" or what failed. Dashboard: **Check now**. Phone: "is the alarm all set?" |
| PC offline warning | The PC checks in to Supabase (`devices`, name `pc`) every 30 s. A Supabase cron job (`freddy-pc-watch`, every 5 min, function `freddy_pc_watch`) pushes "PC offline" through ntfy after 15 min without a check-in, and "back online" when it returns. State in table `freddy_watch`. |
| Alarm lights | The lights ticked under Alarm → Wake light (or "alarm" on the Lights page; `alarm_lights`, WiZ MACs or `tuya:` ids) come on with the alarm in warm white (`wake_light_temp` 2700 K) and rise from `wake_light_from` (20 %) to `wake_light_to` (100 %) over `wake_light_min` (1) minutes, together with the music. After a snooze they go straight to full. A test ring puts them back as they were. |
| YouTube preload | `youtube_preload_min` (3) before the alarm Freddy opens the playlist muted and held: it loads, sits through any ad, and waits paused at 0:00. At the alarm it only unmutes and plays (about 3 s). The alarm page plays a local song only if YouTube is not playing 10 s after the ring (30 s without a preload), at once if YouTube failed, and over any later gap of 15 s. **Test alarm** takes the same path. Snoozes preload 90 s before ringing again. If the YouTube window is lost it is reopened (up to twice). The bedtime check skips its YouTube test while the alarm has YouTube open. |
| Stop while snoozed | Cancels the next ring, from any route (dashboard, alarm page, phone app, ntfy), except in desk mode, where only the camera ends the alarm: snooze-then-stop is refused with the "get up to your desk" message. |
| Rehearsal | `POST /api/alarm/rehearse {"in_min": 2}` rings a real alarm (desk-only stop, phone pushes, morning brief) through the normal scheduler without touching the daily alarm time. |
| Stop only when up | `alarm_stop_mode: desk`: Stop buttons (PC, phone, voice) are refused; the alarm stops when the camera recognises you with your face at least `desk_face_min` (20%) of the picture, i.e. at the desk, not in bed. Snooze still works. Type or say "override" in an emergency. A paused camera resumes by itself `connect_before_min` (10) minutes before the alarm, once per morning, so pausing it again after that sticks. If the camera is still paused, busy or not enrolled, Stop works as usual. It also stops by itself after `alarm_max_ring_min`. The Camera card shows your face size to tune the threshold. |
| Why YouTube failed on 15 Dec | Chrome treats a covered, off-screen or locked-screen window as hidden, and YouTube does not start in a hidden page. The alarm now starts Chrome with `CHROME_FLAGS` (alarm.py) that keep it visible. |
| Desk time | Minutes at the desk per day (dashboard bars), a stand-up nudge after `desk_break_min` (75) of sitting, one "go to sleep" nudge `late_nudge_after_bed_min` (60) after bedtime. |
| Morning brief | Adds the weather (Open-Meteo, no key) for where the PC is now — the Windows location service, refreshed every 3 hours, or the internet address if location is off; type a city in `weather_city` to fix one instead, today's Google Calendar events (paste the calendar's *Secret address in iCal format* on the dashboard; saved in `data\calendar.url`) and the week's sleep from the watch. Good night mentions tomorrow's first events. |
| Voice commands | `voice_commands: true`: the mic (`mic`, Kreo Owl) is cut into phrases by loudness and turned into text by Whisper `base.en` on the CPU (~0.8 s). Only phrases starting with "Freddy" count: "Freddy, snooze", "Freddy, lights off", "Freddy, remind me in 20 minutes to …". Nothing is recorded. |
| Spoken phone replies | `speak_phone_replies`: replies to phone messages are also said out loud when you are at the desk. |
| New commands | "lights on/off", "is the alarm all set?", "alarm at 7 on weekdays only", and questions about this week's sleep, desk time, weather and calendar. |

## Settings worth knowing (`config.json`)

**One settings list for the web and the phone (24 Dec 2026).** `freddy/settings_schema.py` describes every setting you
can change (58 of them, in 10 groups: alarm, sound, wake light, bedtime & sleep mode, camera, phone remote, voice,
brain, voice commands, desk). The dashboard draws its settings cards from it (`GET /api/settings/schema`, also the
"All settings" page with search), and the phone app draws the same list from `pc_state.settings_schema`. Every change,
from either, goes through `POST /api/settings` (the phone's `settings` command) and is checked there first: times,
ranges, the choices of a list. A wrong value is refused with a message and nothing changes. **Bedtime** (when sleep
mode starts by itself) is on the dashboard's Sleep page, and in the phone app.

- **Skip next alarm**: `POST /api/alarm/skip {on}` (phone command `alarm/skip`). Only that date is skipped
  (`alarm_skip_date`), the days and time stay; the phone's backup alarm reads `alarm_settings.skip_date` and skips it too.
- **Do not disturb**: `POST /api/quiet {minutes}` (0 = off; phone command `quiet`). No greetings, desk or late nudges,
  spoken reminders or spoken phone replies until `quiet_until`. The alarm still rings.
- **Say it**: the Say it button next to Tell Freddy speaks the text on the PC.
- The dashboard has two looks, picked in the Look menu (top right) and saved in the browser: **Liquid glass**
  (translucent panels over slow colour light) and **Calm** (matte, softer contrast, no moving light, easy on the eyes).
  Each comes in a theme that follows Windows, light or dark.

- `language`: `hinglish` or `english`. `voice`: Hindi `hm_omega` (default), `hm_psi`, `hf_alpha`, `hf_beta`; English `af_heart`, `af_bella`, `am_michael`, `am_fenrir` (US), `bf_emma`, `bm_george` (UK). Both are on the dashboard; samples
  are in `data\voice-samples`. Hinglish with a Hindi voice is spoken from Devanagari. English voices say the name as
  `user_name_spoken` ("Juttin"), so it sounds like the Hindi pronunciation.
- `match_threshold`: 0.40. Raise it if someone else is greeted; lower it if you are missed.
- `greet_after_away_min`: 20. Minimum time away before Freddy greets you again.
- `stop_alarm_when_seen`: false. Set true to stop the alarm when the camera sees you at the desk.
- `ollama_model`: `gemma3:4b`. Freddy checks every line it writes (Hinglish, no made-up reminders, numbers only from real
  facts) and falls back to fixed lines when the model is down or gets it wrong.
- `brain`: `ollama` (local, free) or `claude`, with `claude_model` `haiku` (default) or `sonnet`. Claude runs through
  Claude Code (`claude -p`) on your Claude plan, as Agent Factory does, with no tools, MCP servers, skills or CLAUDE.md
  loaded: about 700 tokens and 2-3 s a line. If Claude fails (limit reached, signed out, offline), that line comes from
  Ollama. Switch it under Brain on the dashboard.
- Speaker: `alarm_speaker` "SoundRum" (Bluetooth). Freddy's speech plays on it whenever it is connected; the alarm and the good night first ask Windows to connect it if it is off, and fall back to `fallback_speaker` (laptop speakers). The alarm's Windows volume climbs `alarm_volume_speaker` 8 → 20 % on SoundRum, `alarm_volume_other` 10 → 100 % on any other speaker, over `alarm_ramp_min` 3 min, and is put back afterwards. A test ring also puts the lights back.
- Saying "I'm up", "woke up" or "good morning" on the phone ends quiet mode and gives the morning brief (also
  `POST /api/wakeup`).

## Phone app and sync (stage 2)

The Freddy phone app (`../phone`) and the PC share a free Supabase project.
The PC side is `freddy/cloud.py`.

- **Secret key**: put the project's secret key (Supabase dashboard, Project Settings, API Keys, secret) in
  `data\supabase.key`. Without it Freddy works as before, with no sync.
- **Alarm**: Freddy writes each ring, snooze and stop to `alarm_events`. The phone sets its own backup alarm for
  3 minutes after the alarm time and cancels it only if the PC says you stopped the alarm, so it still rings when the
  PC is off. Stopping on the phone stops the PC alarm too.
- **Live link**: the PC keeps a Supabase Realtime websocket open (`freddy/realtime.py`) on `commands`, `messages`,
  `alarm_events`, `alarm_settings` and `reminders`, so it reacts to the phone within a second. If the websocket is
  down it polls every 5 s as before, and it always does a full check every 30 s. The dashboard's Connections page
  shows "live link" or "polling every 5 s".
- **Commands** (`commands` table): the phone inserts `{kind, args}`, where kind is one of the dashboard's API paths
  (`lights/control`, `lights/all`, `alarm/stop`, `alarm/snooze`, `remind`, `settings`, `say`, ... see `COMMANDS` in
  cloud.py). The PC runs it, sets `handled_at` and writes `result`.
- **PC status** (`pc_state`, one row): presence, alarm, speaker, every light, weather and desk time, upserted when
  anything changes and at least once a minute. The phone streams it.
- **Reminders** sync both ways at once over the live link (every 30 seconds without it). While the phone app has checked in within the last day, the phone
  rings reminders and Freddy skips the ntfy push. The voice reminder at the desk stays.
- **Chat**: messages typed in the app are answered here like ntfy messages. Good-night and morning lines are copied
  into the chat.
- **Sleep**: the app uploads the watch's sleep once Samsung Health has synced it. The morning brief and the first
  greeting use it when it is there, and fall back to "time since good night" when it is not.
- **Sign in the phone**: on the dashboard, "Freddy phone app" makes a one-time code for your email.
- **Phone remote (16 Dec 2026)**, `freddy/remote.py`, settings on the dashboard's Camera page > Phone remote:
  - *Live camera on Wi-Fi*: a websocket on port `remote_port` (8766, all interfaces) answers only local-network
    addresses (and Tailscale's 100.64/10) that send the secret in `data\remote.token`. The phone reads the
    addresses and the secret from `pc_state.remote` (owner-only). It sends the same frames as the dashboard's live
    view (JPEG, with boxes; the phone picks fps, width and quality) and a status every 3 s. The phone can pause
    the stream (`{"pause": true}`) or the camera itself (`{"camera_paused": true}`). Switch: `remote_camera`.
  - *Live camera away from home*: while the phone renews the `camera/cloud` command (every ~45 s), small frames
    (`remote_cloud_width` 360 px, `remote_cloud_fps` 2) go out on the private Realtime channel `freddy-cam` through
    the broadcast REST API. An RLS policy on `realtime.messages` lets only the owner receive them. Handled
    `camera/cloud` rows are deleted after 30 s. Switch: `remote_camera_cloud`.
  - Frames come from the camera the face check already reads (no second capture), so watching never changes what
    the alarm sees, and nothing is saved. Every start and stop of watching is logged as a camera event, and the
    dashboard shows who is watching.
  - *Phone mic*: the phone turns speech into text itself and sends the `voice` command (`/api/voice`). Stop,
    snooze and override behave as in chat (desk mode still refuses stop), the rest goes through the normal chat
    handling. The reply goes back to the phone, is spoken on the PC only when you are at the desk, and the
    exchange is copied into the chat.

## Safety (17 Dec 2026)

- **Clear commands only.** The alarm, the lights and sleep mode change at once only for a clear command: a message
  that is just `good night`, `I'm up`, `lights off`, `alarm off`, or `alarm 6:30` / `set alarm for 7 am` /
  `wake me up at 6` / `7 baje ka alarm laga do` / `alarm 6:45 on weekdays` (with or without "Freddy", "please",
  "can you"). Questions ("why didn't the alarm ring at 6:30?") are answered, never acted on. When the rules or the
  model only *guess* an action ("the alarm at 8 was too loud"), Freddy asks "Set the alarm to 08:00? Say yes to
  confirm." and does it only after "yes" / "haan" within 3 minutes. Rules: `strict_command` in `brain.py`.
- **ntfy is outgoing only.** ntfy.sh topics have no password, so Freddy no longer reads text typed into the topic.
  The Stop and Snooze buttons on its notifications still work: each carries a random code that is valid for two
  hours (`notify.py`).
- **Dashboard.** Requests must be addressed to `127.0.0.1:8765` or `localhost:8765`, which stops other websites from
  reaching it through DNS rebinding.
- **Alarm after a crash.** A ring or snooze is saved in SQLite (`alarm_live`); if Freddy restarts it carries on,
  unless the alarm was stopped on the phone in the meantime.
- **Camera secret.** Camera page > Phone remote > **New camera secret** (also on the phone's Remote screen, and made
  automatically when you link a phone) cuts off anyone holding the old one.
- **Code.** `data\` and `config.json` hold secrets and personal data and stay out of git. Exact packages: `requirements.txt`. Tests: `.venv\Scripts\python.exe -m pytest tests`.


## Next stages

2: phone app with backup alarm, reminders, sleep and chat (built; see above). 3: a web page on the same Supabase data. 4: Claude for longer
conversations and planning.

## Claude coach (stage 4)

A Claude scheduled task runs 30 minutes after the alarm, reads last night's sleep, the alarm and the logs Freddy
collected from Supabase, and writes the day's training, food and recovery plan into a `coach_plans` table. Freddy
reads today's summary from there (`freddy/cloud.py`, `coach_today`) and uses it when you ask about your day. Text
Freddy `log ...` to leave a note for the coach. The coach's own instructions and personal profile are not part of
this repository.

**Crash restart.** Freddy runs under `freddy.supervise` (started by `start-freddy.vbs`), which starts it again within seconds if the process ever dies and logs the exit code in `data\supervise.log` (its own file, so `freddy.log` can rotate). `tools\stop-freddy.ps1` stops both.

**Lights card.** The dashboard lists every WiZ bulb on the Wi-Fi ("Search Wi-Fi for lights" finds new ones). Each has an on/off switch, brightness (10-100 %), white temperature (2200-6500 K), a colour picker and presets; click a name to rename it (`light_names`). The alarm lights are marked "alarm". If SoundRum is needed while Bluetooth is switched off, Freddy switches Bluetooth on, connects it, and switches Bluetooth off again afterwards.

**Smart Life lights.** Tuya bulbs (the Amazon Basics "room lamp") join the Lights card after a one-time sign-in: paste the Smart Life User Code on the card, scan the QR code in Smart Life (it is listed as "Home Assistant", the sign-in Tuya offers for local control). Freddy saves each device's local key in `data\smartlife.json` (secret) and then drives the bulbs over the Wi-Fi with tinytuya (`freddy\smartlife.py`). After adding a device in Smart Life, click "Refresh from Smart Life". Each light has an "alarm" tick-box for the alarm and sunrise.
