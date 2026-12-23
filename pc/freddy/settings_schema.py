"""Every setting Freddy lets you change, described once: the dashboard and the phone app both draw their settings
panels from this list (the phone gets it in pc_state), and every change from either is checked here first.

A field: key, label, type, and per type: min/max/step/unit (number, range, pair), options (select), scale (a stored
fraction shown as a percentage), show_if ({key: value}: only shown while another setting has that value), hint.
Types: switch, text, time, days, number, range, pair (two numbers, "from -> to"), select, lights (the alarm lights).
"""
import re

VOICES = [
    ("hm_omega", "Hindi male · omega"), ("hm_psi", "Hindi male · psi"), ("hf_alpha", "Hindi female · alpha"),
    ("hf_beta", "Hindi female · beta"), ("af_heart", "US female · heart"), ("af_bella", "US female · bella"),
    ("am_michael", "US male · michael"), ("am_fenrir", "US male · fenrir"), ("bf_emma", "UK female · emma"),
    ("bm_george", "UK male · george"),
]


def opts(*pairs):
    return [{"value": v, "label": l} for v, l in pairs]


SCHEMA = [
    {"id": "alarm", "page": "alarm", "title": "Alarm schedule", "icon": "alarm", "fields": [
        {"key": "alarm_enabled", "label": "Alarm on", "type": "switch"},
        {"key": "alarm_time", "label": "Time", "type": "time"},
        {"key": "alarm_days", "label": "Days", "type": "days"},
        {"key": "alarm_stop_mode", "label": "Stop by", "type": "select",
         "options": opts(("button", "Stop button, anywhere"), ("desk", "Only when I'm up at my desk")),
         "hint": "Desk: only the camera can stop it. Snooze still works; type \"override\" on the phone in an emergency."},
        {"key": "snooze_min", "label": "Snooze", "type": "number", "min": 1, "max": 60, "step": 1, "unit": "min"},
        {"key": "backup_after_min", "label": "Phone backup after", "type": "number", "min": 1, "max": 30, "step": 1,
         "unit": "min", "hint": "The phone rings by itself if the PC alarm is not stopped by then."},
        {"key": "alarm_max_ring_min", "label": "Give up after", "type": "number", "min": 5, "max": 120, "step": 5,
         "unit": "min of ringing"},
        {"key": "youtube_playlist", "label": "YouTube playlist", "type": "text",
         "placeholder": "Paste a public or unlisted playlist link"},
        {"key": "youtube_preload_min", "label": "Load YouTube early", "type": "number", "min": 0, "max": 15, "step": 0.5,
         "unit": "min", "hint": "Opened muted this long before, so the song starts at once. 0 = at the alarm."},
        {"key": "connect_before_min", "label": "Get ready", "type": "number", "min": 1, "max": 60, "step": 1,
         "unit": "min before", "hint": "Connects the speaker and turns the camera back on."},
    ]},
    {"id": "sound", "page": "alarm", "title": "Alarm sound", "icon": "speaker", "fields": [
        {"key": "alarm_speaker", "label": "Speaker", "type": "text", "hint": "Part of the Bluetooth speaker's name."},
        {"key": "fallback_speaker", "label": "Fallback", "type": "text", "hint": "Used when the speaker cannot be reached."},
        {"key": "alarm_volume_speaker", "label": "On the speaker", "type": "pair", "min": 0, "max": 100, "step": 1, "unit": "%"},
        {"key": "alarm_volume_other", "label": "Other speakers", "type": "pair", "min": 0, "max": 100, "step": 1, "unit": "%"},
        {"key": "alarm_ramp_min", "label": "Volume rises over", "type": "number", "min": 0.5, "max": 30, "step": 0.5, "unit": "min"},
    ]},
    {"id": "wake", "page": "alarm", "title": "Wake light", "icon": "bulb", "fields": [
        {"key": "alarm_lights", "label": "Alarm lights", "type": "lights"},
        {"key": "wake_light_temp", "label": "Warmth", "type": "range", "min": 2200, "max": 6500, "step": 100, "unit": "K"},
        {"key": "wake_light_from", "label": "Starts at", "type": "number", "min": 10, "max": 100, "step": 5, "unit": "%"},
        {"key": "wake_light_to", "label": "Rises to", "type": "number", "min": 10, "max": 100, "step": 5, "unit": "%"},
        {"key": "wake_light_min", "label": "Over", "type": "number", "min": 0, "max": 30, "step": 0.5, "unit": "min"},
        {"key": "lights_off_after_min", "label": "Lights off after", "type": "number", "min": 0, "max": 240, "step": 5,
         "unit": "min", "hint": "After you stop the alarm. 0 = leave them on."},
    ]},
    {"id": "night", "page": "night", "title": "Bedtime & sleep mode", "icon": "moon", "fields": [
        {"key": "bedtime", "label": "Bedtime", "type": "time", "hint": "Sleep mode starts by itself at this time."},
        {"key": "sleep_say_goodnight", "label": "Say good night", "type": "switch", "hint": "Out loud on the PC."},
        {"key": "sleep_notify_phone", "label": "Tell the phone", "type": "switch", "hint": "ntfy and the phone app's chat."},
        {"key": "sleep_camera_off", "label": "Camera off", "type": "switch",
         "hint": "No greetings or desk nudges until you are up."},
        {"key": "sleep_speaker_ready", "label": "Speaker ready", "type": "switch",
         "hint": "Connect it and make sure the alarm will be heard."},
        {"key": "sleep_alarm_check", "label": "Alarm check", "type": "switch", "hint": "If tonight's has not run yet."},
        {"key": "sleep_lights", "label": "Lights", "type": "select",
         "options": opts(("leave", "Leave as they are"), ("off", "Turn off"), ("fade", "Fade out, then off"))},
        {"key": "sleep_lights_fade_min", "label": "Fade over", "type": "number", "min": 1, "max": 60, "step": 1,
         "unit": "min", "show_if": {"sleep_lights": "fade"}},
        {"key": "sleep_mic_off", "label": "Voice commands off", "type": "switch", "hint": "For the night, back on when you are up."},
        {"key": "alarm_check_before_bed_min", "label": "Alarm check", "type": "number", "min": 0, "max": 180, "step": 5,
         "unit": "min before bedtime", "hint": "Tries the speaker, lights and YouTube, then tells your phone. 0 = never."},
        {"key": "late_nudge_after_bed_min", "label": "Late nudge", "type": "number", "min": 0, "max": 240, "step": 5,
         "unit": "min after bedtime", "hint": "Still at the desk by then: one nudge a night. 0 = never."},
    ]},
    {"id": "camera", "page": "camera", "title": "Camera & face", "icon": "cam", "fields": [
        {"key": "camera_paused", "label": "Pause camera", "type": "switch",
         "hint": "Turns itself back on before the alarm, so desk mode can stop it."},
        {"key": "camera_index", "label": "Camera", "type": "select",
         "options": opts((0, "0 · built-in webcam"), (1, "1 · Kreo Owl"), (2, "2"), (3, "3"))},
        {"key": "greet_after_away_min", "label": "Greet after away", "type": "number", "min": 1, "max": 240, "step": 1, "unit": "min"},
        {"key": "match_threshold", "label": "Face match", "type": "range", "min": 0.30, "max": 0.60, "step": 0.01,
         "hint": "Higher is stricter. OpenCV suggests 0.36; 0.40 is a safe middle."},
        {"key": "desk_face_min", "label": "At the desk from", "type": "range", "min": 0.05, "max": 0.60, "step": 0.01,
         "scale": 100, "unit": "% of the picture", "hint": "A face this big counts as at the desk, not in bed."},
    ]},
    {"id": "remote", "page": "camera", "title": "Phone remote", "icon": "link", "fields": [
        {"key": "remote_camera", "label": "Live camera on the phone", "type": "switch",
         "hint": "Over your home Wi-Fi, straight to the phone with a secret key."},
        {"key": "remote_camera_cloud", "label": "Away from home", "type": "switch",
         "hint": "Small frames through Supabase, on a channel only your account can read."},
        {"key": "remote_cloud_fps", "label": "Away frame rate", "type": "number", "min": 0.5, "max": 5, "step": 0.5,
         "unit": "frames a second", "show_if": {"remote_camera_cloud": True}},
        {"key": "remote_cloud_width", "label": "Away picture size", "type": "select",
         "options": opts((240, "240 px · least data"), (360, "360 px"), (480, "480 px"), (640, "640 px · sharpest")),
         "show_if": {"remote_camera_cloud": True}},
    ]},
    {"id": "voice", "page": "assistant", "title": "Voice & language", "icon": "speaker", "fields": [
        {"key": "language", "label": "Language", "type": "select", "options": opts(("hinglish", "Hinglish"), ("english", "English"))},
        {"key": "voice", "label": "Voice", "type": "select", "options": opts(*VOICES),
         "hint": "Hindi voices for Hinglish, English voices for English."},
        {"key": "voice_speed", "label": "Speed", "type": "range", "min": 0.7, "max": 1.4, "step": 0.05, "unit": "×"},
        {"key": "script", "label": "Hindi spelling", "type": "select",
         "options": opts(("devanagari", "Devanagari (Hindi voices)"), ("roman", "Roman letters"))},
        {"key": "user_name", "label": "Your name", "type": "text"},
        {"key": "user_name_spoken", "label": "Said as", "type": "text", "hint": "How English voices should spell it to say it right."},
        {"key": "user_name_devanagari", "label": "In Hindi", "type": "text"},
    ]},
    {"id": "brain", "page": "assistant", "title": "Brain", "icon": "brain", "fields": [
        {"key": "brain", "label": "Engine", "type": "select",
         "options": opts(("ollama", "Local (Ollama, free)"), ("claude", "Claude on your plan"))},
        {"key": "claude_model", "label": "Claude model", "type": "select", "options": opts(("haiku", "Haiku · fast"), ("sonnet", "Sonnet")),
         "show_if": {"brain": "claude"}, "hint": "If Claude is unavailable, the line comes from Ollama."},
        {"key": "ollama_model", "label": "Ollama model", "type": "text"},
        {"key": "ollama_keep_alive", "label": "Keep it loaded", "type": "select",
         "options": opts(("1m", "1 min"), ("3m", "3 min"), ("10m", "10 min"), ("30m", "30 min"), ("24h", "All day")),
         "hint": "Longer answers faster but holds memory."},
    ]},
    {"id": "listen", "page": "assistant", "title": "Voice commands", "icon": "mic", "fields": [
        {"key": "voice_commands", "label": "Listen for \"Freddy\"", "type": "switch",
         "hint": "Speech becomes text on this PC and is never stored."},
        {"key": "mic", "label": "Microphone", "type": "text", "placeholder": "part of its name, e.g. Kreo Owl"},
        {"key": "whisper_model", "label": "Recogniser", "type": "select",
         "options": opts(("tiny.en", "Tiny · fastest"), ("base.en", "Base"), ("small.en", "Small · most accurate"))},
        {"key": "speak_phone_replies", "label": "Say phone replies", "type": "switch", "hint": "Out loud, when you are at the desk."},
    ]},
    {"id": "day", "page": "day", "title": "Desk & morning brief", "icon": "desk", "fields": [
        {"key": "desk_break_min", "label": "Break nudge", "type": "number", "min": 0, "max": 240, "step": 5,
         "unit": "min of sitting", "hint": "0 = never."},
        {"key": "weather_city", "label": "Weather for", "type": "text", "placeholder": "Blank = where this PC is"},
    ]},
]

FIELDS = {f["key"]: f for g in SCHEMA for f in g["fields"]}
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _num(f, v):
    x = float(v)
    x = min(max(x, float(f.get("min", x))), float(f.get("max", x)))
    return int(x) if float(f.get("step", 1)).is_integer() and float(f.get("min", 0)).is_integer() and x.is_integer() else round(x, 3)


def clean(key, value):
    """The value to store for `key`, or raise ValueError. Keys not in the schema pass through unchanged."""
    f = FIELDS.get(key)
    if not f:
        return value
    t = f["type"]
    if t == "switch":
        if isinstance(value, str):
            return value.lower() in ("1", "true", "on", "yes")
        return bool(value)
    if t == "time":
        m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(value).strip())
        if not m or int(m[1]) > 23 or int(m[2]) > 59:
            raise ValueError(f"{f['label']}: use a time like 07:30")
        return f"{int(m[1]):02d}:{m[2]}"
    if t == "days":
        days = [d for d in DAYS if d in {str(x).lower()[:3] for x in (value or [])}]
        return days
    if t in ("number", "range"):
        return _num(f, value)
    if t == "pair":
        a, b = list(value)[:2]
        return [_num(f, a), _num(f, b)]
    if t == "select":
        for o in f["options"]:
            if str(o["value"]) == str(value):
                return o["value"]
        raise ValueError(f"{f['label']}: not one of the choices")
    if t == "text":
        return str(value or "").strip()[:300]
    if t == "lights":
        return [str(m) for m in (value or [])][:20]
    return value


def values(cfg):
    return {k: cfg.get(k) for k in FIELDS}
