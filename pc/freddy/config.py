"""Freddy's settings: config.json next to the project, created from defaults on first run."""
import json
import secrets
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
WEB = ROOT / "web"
MODELS = ROOT / "models"
CONFIG_PATH = ROOT / "config.json"

DEFAULTS = {
    "name": "Freddy",
    "name_devanagari": "फ्रेडी",
    "user_name": "Jatin",
    "user_name_devanagari": "जतिन",
    "user_name_spoken": "Juttin",       # how English voices should spell the name to say it right
    # camera and face
    "camera_index": 1,                 # DirectShow order: 0 built-in webcam, 1 Kreo Owl
    "camera_paused": False,
    "greet_after_away_min": 20,
    "match_threshold": 0.40,           # SFace cosine similarity; OpenCV suggests 0.363
    # voice
    "voice": "hm_omega",
    "language": "hinglish",           # hinglish or english
    "voice_speed": 1.0,
    "script": "devanagari",            # devanagari for Hindi voices, roman for English voices
    "kokoro_dir": str(ROOT / "models" / "kokoro"),
    # local brain
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_model": "gemma3:4b",
    "ollama_keep_alive": "3m",
    # "ollama" (local, free) or "claude" (Claude Code on your Claude plan, like Agent Factory). Claude falls back
    # to Ollama when it fails: usage limit reached, not signed in, offline.
    "brain": "ollama",
    "claude_model": "haiku",
    "claude_path": "",                 # empty: find the Claude Code CLI that ships with the Claude desktop app
    # alarm
    "alarm_enabled": True,
    "alarm_time": "07:00",
    "alarm_days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    "alarm_speaker": "SoundRum",       # Freddy's speaker: speech and alarms play here whenever it is connected
    "fallback_speaker": "Speakers (Realtek",   # used when the main speaker cannot be connected
    "connect_before_min": 10,
    "youtube_preload_min": 3,          # open YouTube muted this long before the alarm, so the song starts at once
    "backup_after_min": 3,
    "snooze_min": 10,
    "alarm_max_ring_min": 30,
    "alarm_system_volume": 80,         # old single level; replaced by the ramps below
    # the alarm's Windows volume climbs from the first to the second number over alarm_ramp_min minutes
    "alarm_volume_speaker": [8, 20],   # on the main speaker (loud Bluetooth speaker)
    "alarm_volume_other": [10, 100],   # on any other speaker (laptop speakers)
    "alarm_ramp_min": 3,
    "light_names": {},                 # mac -> name shown on the dashboard's Lights card
    # "button": Stop works anywhere. "desk": only the camera can stop it, when it sees you up at your desk
    # (snooze still works; type "override" on the phone in an emergency; any problem with the camera allows Stop).
    "alarm_stop_mode": "button",
    "desk_face_min": 0.20,             # a face this tall (share of the frame) counts as "at the desk", not in bed
    # WiZ bulbs (MAC addresses) that light up for the alarm, so the camera can see you
    "alarm_lights": [],
    # the wake light, starting with the alarm: warm white rising from..to % over wake_light_min minutes
    "wake_light_temp": 2700,
    "wake_light_from": 20,
    "wake_light_to": 100,
    "wake_light_min": 1,
    "lights_off_after_min": 0,         # switch the alarm lights off this long after you stop it; 0 = leave them on
    # desk time
    "desk_break_min": 75,              # sitting this long without a break gets a stand-up nudge; 0 = never
    "late_nudge_after_bed_min": 60,    # still at the desk this long after bedtime gets one nudge a night; 0 = never
    # morning brief extras
    "weather_city": "",                # blank = where the PC is (Windows location); or a city like "Delhi"; the calendar link lives in data/calendar.url
    # voice commands ("Freddy, snooze") through local Whisper
    "voice_commands": False,
    "mic": "Kreo Owl",                 # part of the microphone's name; empty = Windows default
    "whisper_model": "base.en",
    "speak_phone_replies": True,       # say Freddy's replies to phone messages out loud when you are at the desk
    # bedtime check of everything the alarm needs, this many minutes before bedtime; phone gets the result
    "alarm_check_before_bed_min": 30,         # Windows volume (%) for the alarm speaker while it rings; unmutes too. 0 = leave it
    "stop_alarm_when_seen": False,
    "youtube_playlist": "",
    "songs_dir": str(ROOT / "songs"),
    # night
    "bedtime": "23:30",
    # sleep mode (the Sleep button, bedtime, "good night"): what it does. The defaults are the old good night.
    "sleep_say_goodnight": True,       # say good night out loud on the PC
    "sleep_notify_phone": True,        # send the good night line to the phone (ntfy and the phone app's chat)
    "sleep_camera_off": True,          # camera off; greetings and desk nudges quiet until the alarm or "I'm up"
    "sleep_speaker_ready": True,       # connect the alarm speaker and make sure the alarm will be heard
    "sleep_alarm_check": True,         # run tonight's alarm check if it has not run yet
    "sleep_lights": "leave",           # leave, off, or fade (down to 10 %, then off, over sleep_lights_fade_min)
    "sleep_lights_fade_min": 5,
    "sleep_mic_off": False,            # voice commands off for the night, back on when you are up
    # phone
    "ntfy_server": "https://ntfy.sh",
    "ntfy_topic": "",
    # sync (stage 2): the secret key lives in data/supabase.key, not here
    "supabase_url": "",                # your Supabase project URL
    # local web page
    "port": 8765,
    # the phone app's live camera (see remote.py): over the home Wi-Fi, or through Supabase when away
    "remote_camera": True,
    "remote_camera_cloud": True,
    "remote_cloud_fps": 2,
    "remote_cloud_width": 360,
    "remote_port": 8766,
    # one-offs: skip the alarm on this date (YYYY-MM-DD), and do not disturb until this time (ISO); "" = off
    "alarm_skip_date": "",
    "quiet_until": "",
}

# Settings the web page may change.
EDITABLE = {
    "camera_index", "camera_paused", "greet_after_away_min", "match_threshold", "voice", "voice_speed", "language",
    "script", "ollama_model", "brain", "claude_model", "alarm_system_volume", "alarm_volume_speaker", "alarm_volume_other", "alarm_ramp_min", "light_names", "fallback_speaker", "alarm_stop_mode", "desk_face_min",
    "alarm_lights", "wake_light_temp", "wake_light_from", "wake_light_to", "wake_light_min", "youtube_preload_min", "lights_off_after_min", "alarm_check_before_bed_min", "desk_break_min",
    "late_nudge_after_bed_min", "weather_city", "voice_commands", "mic", "whisper_model", "speak_phone_replies",
    "alarm_enabled", "alarm_time", "alarm_days", "alarm_speaker",
    "connect_before_min", "backup_after_min", "snooze_min", "stop_alarm_when_seen", "youtube_playlist",
    "bedtime", "sleep_say_goodnight", "sleep_notify_phone", "sleep_camera_off", "sleep_speaker_ready",
    "sleep_alarm_check", "sleep_lights", "sleep_lights_fade_min", "sleep_mic_off", "user_name", "user_name_devanagari", "user_name_spoken",
    "remote_camera", "remote_camera_cloud", "remote_cloud_fps", "remote_cloud_width",
    "alarm_max_ring_min", "ollama_keep_alive", "alarm_skip_date", "quiet_until",
}


class Config:
    def __init__(self, path=CONFIG_PATH):
        self.path = Path(path)
        self._lock = threading.Lock()
        data = {}
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
        self.data = {**DEFAULTS, **data}
        if not self.data["ntfy_topic"]:
            # Long random name: anyone who knows a public ntfy topic can read it.
            self.data["ntfy_topic"] = "freddy-" + secrets.token_hex(8)
        self.save()

    def __getitem__(self, key):
        return self.data[key]

    def get(self, key, default=None):
        return self.data.get(key, default)

    def update(self, changes: dict):
        with self._lock:
            for key, value in changes.items():
                if key in EDITABLE:
                    self.data[key] = value
        self.save()

    def save(self):
        with self._lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
