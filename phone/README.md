# Freddy phone

Stage 2 of Freddy, the personal companion that runs on the PC (`../pc`). This Android app, built
for a Samsung on Android 14+ with a Galaxy Watch 4, adds:

- **A backup alarm.** It rings loudly on the phone when the PC alarm goes unanswered.
- **Reminders.** They are shared with the PC, and the phone rings them itself.
- **Last night's sleep**, read from Health Connect and sent to Freddy.
- **A chat with Freddy.** It takes the same commands as the ntfy chat.
- **A live link to the PC.** The Home tab shows the PC's state (online, at the desk, next alarm, speaker, weather,
  desk time), and the app controls the lights and the PC alarm. Changes reach the PC in about a second.

The look matches Freddy's PC dashboard: deep slate with a warm amber accent, in dark or light to follow the phone.
Tabs: **Home**, **Lights**, **Sleep** (wake-up time, bedtime and sleep mode settings, last night, recent nights),
**Reminders** and **Chat**. The tune icon at the top opens **Settings**: the theme (Auto, Light or Dark; the half-moon
icon beside it switches in one tap), every one of Freddy's PC settings by group or with search, the backup alarm's sound
and test, and the Android setup checklist.

**Freddy's settings come from the PC.** The PC publishes `pc_state.state.settings_schema` (groups of fields: switch,
select, number, range, pair, time, days, text, lights, with `show_if`) and `settings` (the values). The phone and the
dashboard both draw their panels from that one list (`lib/settings_schema.dart`, `lib/ui/freddy_settings.dart`), so a
setting added on the PC shows up on both. Changes go out with the `settings {key: value}` command (alarm lights with
`lights/alarm`); a value the PC refuses shows its error. Switches, choices and days save at once, numbers and text when
editing ends, sliders when the finger lifts.

**Quick actions** on Home: **Skip next alarm** (`alarm/skip`; the phone's backup alarm skips that date too, from
`alarm_settings.skip_date`), **Quiet** for 30 min to 4 h (`quiet {minutes}`: no greetings or nudges, the alarm still
rings), **Test alarm**, **Say it** (Freddy speaks your text on the PC), **Greet me** and **Settings**.

**Look.** Liquid glass: blurred, translucent panels with a bright rim over slow colour orbs (`lib/ui/glass.dart`), the
same palette as the dashboard. The ring screen stays solid and high-contrast.

**Sleep mode.** Home has a one-touch **Sleep** button (command `sleep`) that turns into **I'm up** (command `wakeup`,
which shows the morning brief) while `pc_state.state.sleep.active` is true. Bedtime and its settings (the
PC's "Bedtime & sleep mode" group) are on the Sleep tab and behind **Bedtime** on the Home card; bedtime and chat "good
night" start the same mode.

**Remote.** The camera icon in the top bar (or the Remote card on Home) opens Freddy's live camera and a mic:
- **Camera.** At home the picture comes straight from the PC over the Wi-Fi socket in `pc_state.state.remote.lan`
  (`ws://…:8766/camera?t=<token>`, JPEG frames plus status JSON; quality Low 320 px 4 fps, Normal 640 px 8 fps, High
  960 px 12 fps). If Wi-Fi fails, or with **Supabase only**, the app sends `camera/cloud {seconds: 60}` every 45 s and
  takes about 2 fps from the private Realtime channel `freddy-cam`. **Pause stream** stops only this picture;
  **Pause camera** pauses Freddy's camera itself (`camera_paused`). The stream runs only while the screen is in front.
  Plain `ws://` is allowed by `res/xml/network_security_config.xml`, and the app only opens it to private addresses
  (home network, or Tailscale's 100.64/10, which is encrypted end to end: with Tailscale on the PC and the phone, the
  Wi-Fi picture works away from home too, without Supabase). **New camera secret** sends `remote/rotate`: the PC makes
  a new secret, closes open streams, and the app reconnects with the new one from `pc_state`.
- **Talk.** Hold the mic, speak, let go: the words go to the PC as `voice {text}` and the reply is shown and spoken
  on the phone (switch it off with **Speak replies on the phone**). The PC puts both into Chat itself.
  **Hands-free** listens while the screen is open and acts only on phrases that start with "Freddy"; a bare "Freddy"
  gets "Yes?" and the next phrase is the command. It is off by default and turns itself off when you leave.
  **Voice commands on the PC** switches the PC's own mic (`settings {voice_commands}`).
  A request that could start or end sleep mode or change an alarm (good night, sleep, I'm up, snooze, stop, alarm
  changes) is shown in a "Send this to Freddy?" box first, because the mic also hears a TV or another person.
  Nothing is sent until you tap Send.
- **Chat** has a mic in the text box for dictation; you still press send.
- **Alarms come first.** Listening, speaking and the stream all stop the moment a phone alarm rings or the app goes to
  the background, and speech never asks for audio focus.

## How it fits together

The PC and the phone share a free Supabase project:

| Table | Written by | Read by |
|---|---|---|
| `alarm_settings` | PC (dashboard, chat); phone (Today tab) | both |
| `alarm_events` | PC: ringing, snoozed, stopped. Phone: rang, stopped, snoozed | phone before its backup ring; PC while ringing |
| `reminders` | both | both |
| `messages` | phone (`me`), PC (`freddy`) | both |
| `sleep_sessions` | phone (from Health Connect) | PC (morning brief, greetings); later Claude for diet and training plans |
| `devices` | phone check-ins | PC: while the app checks in, it skips ntfy reminder pushes |
| `pc_state` | PC, on every change and at least once a minute | phone Home and Lights tabs (older than 2 min = PC offline) |
| `commands` | phone: `{kind, args}`, e.g. `lights/control` | PC runs it at once and writes `result` |

**Live link.** The PC and the app both listen over the Supabase Realtime websocket, so nothing waits for a poll.
`lib/pc_link.dart` streams `pc_state` and runs commands: it inserts a row, then streams that row until `result`
arrives (10 s by default; the alarm check gets 60 s because it really plays the speaker and YouTube). The command
kinds are the dashboard's own API paths: `lights/all`, `lights/control`, `lights/name`, `lights/alarm`,
`alarm/stop`, `alarm/snooze`, `alarm/test`, `alarm/check`, `alarm/skip`, `quiet`, `lights/alarm`, `speaker/connect`, `remind`, `settings`, `say`,
`sleep`, `wakeup`, `voice`, `camera/cloud` and `test/greet`. (The old Good night quick action is gone: the Sleep button replaced it.)

**Backup alarm.** The phone sets its own alarm for the PC alarm time plus `backup_after_min` (3 min). Because the
alarm lives on the phone, it rings with the PC off and with no network. 25 seconds before it rings, a check reads
`alarm_events`:

- The PC alarm was stopped: the phone alarm is cancelled.
- The PC alarm was snoozed: the phone alarm moves to the snooze end plus 3 min.
- The PC alarm is still ringing, has no row, or Supabase can't be reached: the phone rings.

Stopping the phone alarm also stops the PC alarm, and Snooze snoozes both.

**Logins.** The app signs in once as you, with a code from Freddy's dashboard; no email is sent. The background
alarm check and the hourly sync don't use that login session. They use a random per-phone key, called through a
few `phone_*` database functions. The PC uses the project's secret key from `freddy\data\supabase.key`.

## Code

| File | What |
|---|---|
| `lib/planner.dart` | Plans and sets the backup alarms, runs the pre-ring check and the hourly sync, schedules reminder notifications |
| `lib/phone_api.dart` | The phone-key calls (`phone_state`, `phone_alarm`, `phone_sleep`, `phone_reminder`) |
| `lib/sleep.dart` | Reads sleep sessions and stages from Health Connect and uploads them |
| `lib/pc_link.dart` | The live link to the PC: the `pc_state` stream and `commands` |
| `lib/remote.dart` | Remote screen rules: the "Freddy" wake phrase, command args, socket addresses, stream quality |
| `lib/camera_feed.dart` | The live camera: Wi-Fi socket first, then the private Supabase channel |
| `lib/voice.dart` | Phone speech recognition and text-to-speech, stopped by any phone alarm |
| `lib/theme.dart` | Colours, the light and dark themes, and the saved Auto/Light/Dark choice |
| `lib/settings_schema.dart` | Reads the PC's settings list: fields, `show_if`, value checks, search |
| `lib/ui/` | Sign-in, the Home, Lights, Sleep, Reminders and Chat tabs, the Remote screen, settings (`freddy_settings.dart` draws the PC's), the ring screen, `glass.dart` (glass panels and the orb background) and `kit.dart` (shared cards, pills and tiles) |
| `assets/alarm.mp3` | Default alarm sound, a royalty-free track from Freddy's `songs\`. Pick your own file in the app |

Tests: `flutter test` covers the alarm planner.

## Build and install

```powershell
flutter build apk --release --dart-define=SUPABASE_URL=https://<ref>.supabase.co --dart-define=SUPABASE_KEY=sb_publishable_...
```

To install over wireless debugging, pair once from the phone (Developer options, Wireless debugging, "Pair device with
pairing code"):

```powershell
adb pair <ip>:<pair-port>
```

```powershell
adb connect <ip>:<port>
```

```powershell
adb install -r build\app\outputs\flutter-apk\app-release.apk
```

## First run on the phone

1. On the PC dashboard (http://127.0.0.1:8765), under "Freddy phone app", type your email and press "Get sign-in code".
   In the app, type the same email and the code.
2. On the Today tab, under "Phone setup", allow each item: notifications, alarms and reminders, the full-screen alarm,
   unrestricted battery, and sleep from Health Connect.
3. Press "Test backup alarm", then lock the phone. It should ring full screen within 10 seconds.
4. In Samsung Health, go to Settings, then Health Connect, and let Samsung Health share sleep.
