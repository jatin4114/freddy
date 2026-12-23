"""Local brain: Hinglish or English lines and message parsing through Ollama, with fallbacks when it is down."""
import glob
import json
import logging
import os
import random
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import requests

log = logging.getLogger("freddy.brain")
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
LATIN = re.compile(r"[A-Za-z]")
MADE_UP = re.compile(r"remind|yaad|deadline|meeting|appointment|interview|exam|heads.?up|call|\bgym\b|\bpack\b|"
                     r"\bbag\b|kar(na|ni|ne) (hai|h\b)|bhool|don.?t forget", re.I)
FUTURE = re.compile(r"tomorrow|\bkal\b|\bparso\b", re.I)
HINDI = re.compile(r"\b(hai|hain|ho|hoon|ka|ki|ke|ko|se|mein|toh|kya|kar|karo|chalo|yaar|abhi|ab|aaj|kal|nahi|bhi|aur|"
                   r"gaye|gaya|jao|lo|raho|sona|baje|lagte|thoda|bas|na|arre|aa|wapas|kaise|accha|achha)\b", re.I)
REL = re.compile(r"\bin\s+(\d+)\s*(m|min|mins|minute|minutes|h|hr|hrs|hour|hours)\b"
                 r"|\b(\d+)\s*(min|mins|minute|minutes|minat|ghanta|ghante|hr|hrs|hour|hours)\s+(baad|bad|mein|me)\b", re.I)
MORNING = re.compile(r"good\s*morning|गुड\s*मॉ?ो?र्निंग|गुड\s*मोर्निंग", re.I)


def clean(text):
    """Strip quotes, labels and extra lines a small model sometimes adds."""
    text = (text or "").strip().splitlines()[0].strip() if (text or "").strip() else ""
    text = re.sub(r"^(freddy|line|reply)\s*:\s*", "", text, flags=re.I)
    return text.strip().strip('"').strip("“”").strip()


def known_numbers(facts_txt):
    """Numbers a line may use: those in the facts, plus 12-hour forms of the times."""
    nums = set(re.findall(r"\d+", facts_txt))
    for h, m in re.findall(r"\b(\d{1,2}):(\d{2})\b", facts_txt):
        nums |= {str(int(h)), str(int(h) % 12 or 12), m}
    return nums | {str(int(n)) for n in nums}


def part_of_day(now):
    h = now.hour
    return "morning" if 4 <= h < 12 else "afternoon" if h < 17 else "evening" if h < 21 else "night"

# Used when the model is down or returns something unusable.
TEMPLATES = {
    "arrival_morning": [("गुड मॉर्निंग {u}! आज का दिन धमाकेदार बनाते हैं।", "Good morning {u}! Aaj ka din dhamakedaar banate hain.")],
    "arrival": [("वेलकम बैक {u}! चलो, काम पर लगते हैं।", "Welcome back {u}! Chalo, kaam pe lagte hain."),
                ("अरे {u}, आ गए आप! मिस किया आपको।", "Arre {u}, aa gaye aap! Miss kiya aapko.")],
    "arrival_late": [("{u}, काफ़ी रात हो गई है, थोड़ी देर में सो जाना।", "{u}, kaafi raat ho gayi hai, thodi der mein so jaana.")],
    "goodnight": [("गुड नाइट {u}! अच्छे से सोना, सुबह मिलते हैं।", "Good night {u}! Achhe se sona, subah milte hain.")],
    "brief": [("गुड मॉर्निंग {u}! उठ जाओ, नया दिन इंतज़ार कर रहा है।", "Good morning {u}! Uth jao, naya din intezaar kar raha hai.")],
    "reminder": [("{u}, याद है? {t}", "{u}, yaad hai? {t}")],
    "chat": [("सॉरी {u}, अभी मेरा दिमाग़ थोड़ा स्लो है, फिर से बोलो?", "Sorry {u}, abhi mera dimaag thoda slow hai, phir se bolo?")],
}

TEMPLATES_EN = {
    "arrival_morning": ["Good morning {u}! Let's make today a great one."],
    "arrival": ["Welcome back {u}! Let's get back to it.", "Hey {u}, good to see you again!"],
    "arrival_late": ["{u}, it's getting late. Wrap up soon and get some sleep."],
    "goodnight": ["Good night {u}! Sleep well, see you in the morning."],
    "brief": ["Good morning {u}! Time to get up, a new day is waiting."],
    "reminder": ["{u}, don't forget: {t}"],
    "chat": ["Sorry {u}, my brain is a bit slow right now. Can you say that again?"],
}



# "I'm up": end the night, give the morning brief. Checked before the model, which once read "i just woke up" as good night.
WAKE = re.compile(r"\b(woke|wake|waking|awake|good ?morning|gm|uth (gaya|gayi|gya)|jaag (gaya|gayi|gya))\b", re.I)
LIGHTS = re.compile(r"\blights?\s+(on|off)\b|\b(turn|switch|put)\s+(on|off)\s+(the\s+)?lights?\b|"
                    r"\b(turn|switch)\s+(the\s+)?lights?\s+(on|off)\b|\b(light|batti)\s+(jala|bujha|band|on|off)", re.I)
# "list" must actually ask for the reminders or what is coming up; questions about how things work are chat
LIST = re.compile(r"^\s*(list|ls)\W*$|\breminders?\b|\bpending\b|\bto-?dos?\b|\bwhat'?s? (is )?(due|pending|left|coming up|next)\b|"
                  r"\b(my|the) (schedule|plan|day)\b|\bkya (kya )?(hai|baaki)\b|\byaad dila", re.I)
NIGHT = re.compile(r"\b(good ?night|gn|night|sleep|sleeping|sona|so raha|so rahi|sone|bed)\b", re.I)

# ---- clear commands ---------------------------------------------------------------------------------------------
# Only these change the alarm, the lights or sleep mode at once. Anything else that sounds like an action (a guess by
# the rules below or by the model) is asked back first: "the alarm at 8 was too loud" must not move the alarm, and an
# overheard "good night so save your work" must not start sleep mode.
ACTION_INTENTS = {"alarm_set", "alarm_days", "alarm_off", "alarm_on", "lights_on", "lights_off", "goodnight", "wakeup"}
_LEAD = re.compile(r"^(?:(?:hey|ok|okay|hi)\s+)?(?:fredd?(?:y|ie|i)\b[\s,:.!-]*)?"
                   r"(?:(?:please|pls|plz|can you|could you|will you|would you|kindly)\s+)*", re.I)
_TAIL = re.compile(r"(?:[\s,]+(?:please|pls|plz|fredd?(?:y|ie|i)|now|na|yaar))*[\s.!,]*$", re.I)
_T = r"(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|baje)?"
_ALARM_SET = [re.compile(p, re.I) for p in (
    rf"^(?:set|put|change|move|make)?\s*(?:the |my |an )?alarm(?: (?:to|for|at))? {_T}(?: ?baje)?(?: (?:laga(?:o|do| do| dena)|set(?: karo| kar do)?))?$",
    rf"^wake me(?: up)?(?: at)? {_T}$",
    rf"^{_T}(?: ?baje)? (?:ka )?alarm(?: (?:laga(?:o|do| do| dena)|set(?: karo| kar do)?))?$",
)]
_ALARM_DAYS = re.compile(rf"^(?:set |put |change |make )?(?:the |my |an )?alarm(?: (?:to|for|at))? {_T}"
                         r"(?: on| every)? (weekdays?|weekends?|every ?day|daily)(?: only)?$", re.I)
_ALARM_OFF = re.compile(r"^(?:(?:turn|switch) off (?:the |my )?alarm|(?:disable|cancel) (?:the |my )?alarm|"
                        r"(?:the |my )?alarm (?:off|band(?: karo| kar do)?))$", re.I)
_ALARM_ON = re.compile(r"^(?:(?:turn|switch) on (?:the |my )?alarm|enable (?:the |my )?alarm|(?:the |my )?alarm on)$", re.I)
_LIGHTS = re.compile(r"^(?:(?:turn|switch|put) )?(?:the |all )?(?:lights?|batti) (on|off|jala(?:o| ?do)?|bujha(?:o| ?do)?|band(?: karo| kar do)?)$|"
                     r"^(?:turn|switch|put) (on|off) (?:the |all )?lights?$", re.I)
_GOODNIGHT = re.compile(r"^(?:good ?night|gn|night night|sleep mode(?: on)?|start sleep mode|time to sleep|"
                        r"(?:i'?m |i am )?(?:going|off) to (?:sleep|bed)|so (?:raha|rahi) (?:hu|hoon|hun)|"
                        r"sone ja (?:raha|rahi) (?:hu|hoon|hun))$", re.I)
_WAKEUP = re.compile(r"^(?:i'?m up|i am up|i'?m awake|i am awake|(?:i )?woke up|(?:i'?m |i am )?awake now|"
                     r"good ?morning|gm|morning|uth (?:gaya|gayi|gya)|jaag (?:gaya|gayi|gya)|sleep mode off|"
                     r"end sleep mode)$", re.I)
QUESTION = re.compile(r"\?\s*$|^(?:why|what|how|when|where|who|which|is|was|were|did|does|do|will|kya|kab|kaise|kyun|kyu)\b", re.I)
_DAYS = {"weekday": ["mon", "tue", "wed", "thu", "fri"], "weekend": ["sat", "sun"],
         "everyday": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"], "daily": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]}


def command_text(message):
    """The message without "hey Freddy", "please", "can you" and trailing politeness, for exact matching."""
    s = re.sub(r"\s+", " ", message.strip())
    s = _LEAD.sub("", s, count=1)
    return _TAIL.sub("", s).strip()


def _hhmm(h, mi, ap):
    h, mi, ap = int(h), int(mi or 0), (ap or "").lower()
    h = h + 12 if ap == "pm" and h < 12 else (0 if ap == "am" and h == 12 else h)
    return f"{h:02d}:{mi:02d}" if h < 24 and mi < 60 else None


def strict_command(message):
    """A clear command that is acted on at once ("sure": True), or None."""
    s = command_text(message)
    base = {"text": message, "due": None, "alarm_time": None, "sure": True}
    m = _ALARM_DAYS.match(s)
    if m and (t := _hhmm(*m.group(1, 2, 3))):
        key = m.group(4).lower().replace(" ", "").rstrip("s")
        return {**base, "intent": "alarm_days", "alarm_time": t, "days": _DAYS.get(key, _DAYS["everyday"])}
    for p in _ALARM_SET:
        m = p.match(s)
        if m and (t := _hhmm(*m.group(1, 2, 3))):
            return {**base, "intent": "alarm_set", "alarm_time": t}
    if _ALARM_OFF.match(s):
        return {**base, "intent": "alarm_off"}
    if _ALARM_ON.match(s):
        return {**base, "intent": "alarm_on"}
    m = _LIGHTS.match(s)
    if m:
        word = (m.group(1) or m.group(2)).lower()
        return {**base, "intent": "lights_off" if word.startswith(("off", "bujha", "band")) else "lights_on"}
    if _GOODNIGHT.match(s):
        return {**base, "intent": "goodnight"}
    if _WAKEUP.match(s):
        return {**base, "intent": "wakeup"}
    return None


CLAUDE_CWD = Path(__file__).resolve().parent.parent / "data"   # no CLAUDE.md here
_claude_exe = None


def find_claude(configured=""):
    """The Claude Code CLI: a set path, then PATH, then the newest copy inside the Claude desktop app."""
    global _claude_exe
    if configured and Path(configured).is_file():
        return configured
    if _claude_exe and Path(_claude_exe).is_file():
        return _claude_exe
    local = os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
    found = [p for p in [shutil.which("claude"), str(Path.home() / ".local" / "bin" / "claude.exe")] if p and Path(p).is_file()]
    app = (glob.glob(os.path.join(local, "Claude-Data", "*", "claude-code", "*", "*", "claude.exe"))
           + glob.glob(os.path.join(local, "AnthropicClaude", "*", "claude-code", "*", "*", "claude.exe")))
    ver = lambda p: tuple(int(x) for x in (re.search(r"(\d+)\.(\d+)\.(\d+)", p) or re.search("()()()", "")).groups() if x)
    app.sort(key=ver, reverse=True)
    _claude_exe = next(iter(found + app), None)
    return _claude_exe

class Brain:
    def __init__(self, cfg):
        self.cfg = cfg

    def english(self):
        return self.cfg.get("language", "hinglish") == "english"

    def devanagari(self):
        """Hinglish for a Hindi voice is written in Devanagari so the voice reads it right."""
        return not self.english() and self.cfg["voice"][:1] == "h"

    # --- Ollama ---------------------------------------------------------------
    def engine(self):
        """What answers right now: "claude/haiku" or "ollama/gemma3:4b"."""
        if self.cfg.get("brain") == "claude" and find_claude(self.cfg.get("claude_path")):
            return f"claude/{self.cfg.get('claude_model') or 'haiku'}"
        return f"ollama/{self.cfg['ollama_model']}"

    def _chat(self, system, user, as_json=True, temperature=0.8, timeout=60, shots=()):
        if self.cfg.get("brain") == "claude":
            out = self._claude(system, user, as_json, shots)
            if out is not None:
                return out
            log.info("Claude did not answer; asking Ollama instead")
        return self._ollama(system, user, as_json, temperature, timeout, shots)

    def _claude(self, system, user, as_json, shots, timeout=90):
        """One plain completion through Claude Code (`claude -p`) on the user's Claude plan, as Agent Factory does."""
        exe = find_claude(self.cfg.get("claude_path"))
        if not exe:
            log.warning("brain is set to claude but the Claude Code CLI was not found")
            return None
        if shots:
            system += "\n\nExamples of input and the reply to write:\n\n" + "\n\n".join(
                f"Input:\n{q}\nReply:\n{a}" for q, a in shots)
        if as_json:
            system += "\n\nReply with ONLY one JSON object: no code fences, no other text."
        env = {k: v for k, v in os.environ.items()
               if k not in ("CLAUDECODE", "ANTHROPIC_API_KEY") and not k.startswith("CLAUDE_CODE_")}
        env.update(CLAUDE_CODE_DISABLE_CLAUDE_MDS="1", DISABLE_AUTOUPDATER="1")
        # No tools, MCP servers, skills, settings or CLAUDE.md: a call costs ~700 tokens instead of ~120k.
        args = [exe, "-p", "--output-format", "json", "--model", self.cfg.get("claude_model") or "haiku",
                "--system-prompt", system, "--tools", "", "--setting-sources", "", "--strict-mcp-config",
                "--mcp-config", '{"mcpServers":{}}', "--disable-slash-commands", "--no-session-persistence",
                "--max-turns", "2"]
        try:
            r = subprocess.run(args, input=user, capture_output=True, text=True, encoding="utf-8", timeout=timeout,
                               env=env, cwd=str(CLAUDE_CWD), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            j = json.loads((r.stdout or "").strip().splitlines()[-1])
            if j.get("is_error"):
                raise RuntimeError(str(j.get("result"))[:300])
            text = str(j.get("result") or "").strip()
            if not as_json:
                return text
            m = re.search(r"\{.*\}", text, re.S)
            return json.loads(m.group(0)) if m else None
        except Exception as e:  # limit reached, signed out, offline, bad JSON
            log.warning("claude call failed: %s", str(e)[:300])
            return None

    def _ollama(self, system, user, as_json=True, temperature=0.8, timeout=60, shots=()):
        msgs = [{"role": "system", "content": system}]
        for q, a in shots:              # example exchanges that show the model the style
            msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
        body = {"model": self.cfg["ollama_model"], "stream": False, "keep_alive": self.cfg["ollama_keep_alive"],
                "options": {"temperature": temperature}, "messages": msgs + [{"role": "user", "content": user}]}
        if as_json:
            body["format"] = "json"
        try:
            r = requests.post(self.cfg["ollama_url"] + "/api/chat", json=body, timeout=timeout)
            r.raise_for_status()
            content = r.json()["message"]["content"]
            return json.loads(content) if as_json else content
        except Exception as e:  # model missing, server down, bad JSON
            log.warning("ollama call failed: %s", e)
            return None

    def available(self):
        if self.cfg.get("brain") == "claude" and find_claude(self.cfg.get("claude_path")):
            return True
        try:
            tags = requests.get(self.cfg["ollama_url"] + "/api/tags", timeout=3).json()
            return any(m["name"] == self.cfg["ollama_model"] for m in tags.get("models", []))
        except Exception:
            return False

    # --- spoken lines ---------------------------------------------------------
    def _persona(self):
        c = self.cfg
        if self.english():
            return (f"You are {c['name']}, the personal companion of {c['user_name']}, a young Indian creator. You live "
                    "on his PC and phone. You talk like his warm, witty friend, in simple, natural English. Call him by "
                    "name. One or two short sentences, at most 25 words. Use only the facts given: never mention a "
                    "reminder, deadline, task, meeting or plan that is not in the Facts, never guess where he was or what "
                    "he did, and never invent numbers. Fit "
                    "the greeting to the part of day. No emojis, no hashtags. Reply with the line only.")
        return (f"You are {c['name']}, the personal companion of {c['user_name']}, a young Indian creator. You live on his "
                "PC and phone. You talk like his warm, witty friend from Delhi, in Roman-script Hinglish: mostly Hindi "
                "words with a few English ones, written in English letters, the way friends text. Call him by name or "
                "bhai, never beta. One or two short sentences, at most 25 words. Use only the "
                "facts given: never mention a reminder, deadline, task, meeting or plan that is not in the Facts, never "
                "guess where he was or what he did, and "
                "never invent numbers. Fit the greeting to the part of day. No emojis, no hashtags. Reply with the line only.")

    LINE_SHOTS = [
        ("Situation: Jatin just came back to his desk after being away. Welcome him back.\nFacts:\n"
         "- part of day: afternoon\n- time: 15:10, Friday\n- away for: 1 h 5 min\nWrite the line.",
         "Arre Jatin, aa gaye! Ek ghante ka break ho gaya, chalo ab thoda kaam pe lagte hain."),
        ("Situation: Jatin just came back to his desk after being away. Welcome him back. Mention the reminder "
         "that is due soon.\nFacts:\n- part of day: evening\n- time: 19:40, Tuesday\n"
         "- reminders in the next 3 hours: gym bag pack karna at 20:30\nWrite the line.",
         "Welcome back bhai! Yaad hai na, 8:30 baje gym bag pack karna hai, abhi se ready rehna."),
        ("Situation: Jatin just sat down at his desk for the first time this morning. Greet him.\nFacts:\n"
         "- part of day: morning\n- time: 09:05, Wednesday 16 Dec\nWrite the line.",
         "Good morning Jatin! Chai pi li? Aaj ka din mast banate hain, chalo shuru karte hain."),
        ("Situation: It is late at night and Jatin just sat down at his desk. Nudge him to sleep soon.\nFacts:\n"
         "- part of day: night\n- time: 00:40\n- next alarm: 07:00\nWrite the line.",
         "Jatin, raat ke 12:40 ho gaye hain! Bas thoda sa kaam aur, phir so jao, 7 baje alarm hai."),
        ("Situation: It is bedtime. Say good night to Jatin.\nFacts:\n- part of day: night\n- time: 23:30\n"
         "- next alarm: kal 07:00\nWrite the line.",
         "Good night Jatin! Kal subah 7 baje alarm bajega, toh ab phone side mein rakho aur so jao."),
    ]

    LINE_SHOTS_EN = [
        (LINE_SHOTS[0][0], "Hey Jatin, welcome back! That was a long break, so let's ease back into work."),
        (LINE_SHOTS[1][0], "Welcome back! Quick reminder: pack your gym bag at 8:30 tonight."),
        (LINE_SHOTS[2][0], "Good morning Jatin! Had your chai yet? Let's make today a good one."),
        (LINE_SHOTS[3][0], "Jatin, it's already 12:40! Wrap up soon and get some sleep, your alarm rings at 7."),
        (LINE_SHOTS[4][0], "Good night Jatin! Your alarm rings at 7 tomorrow, so put the phone away and get some rest."),
    ]

    def line(self, situation, facts: dict, fallback="arrival", extra=None):
        """Return {"say": spoken text, "text": Roman text for the phone}."""
        facts = {"part of day": part_of_day(datetime.now()), **facts}
        facts = {k: v for k, v in facts.items() if v not in (None, "", [])}
        facts_txt = "\n".join(f"- {k}: {v}" for k, v in facts.items())
        has_task = any(re.search(r"remind|task", k) for k in facts)
        shots = [x for x in (self.LINE_SHOTS_EN if self.english() else self.LINE_SHOTS) if has_task or "reminder" not in x[0]]   # no example to-do to copy
        for attempt in range(3):
            text = self._chat(self._persona(), f"Situation: {situation}\nFacts:\n{facts_txt}\nWrite the line.",
                              as_json=False, temperature=0.6 if attempt == 0 else 0.4, shots=shots)
            text = clean(text)
            if not self._text_ok(text, facts):
                continue
            if not self.devanagari():
                return {"say": text, "text": text}
            say = self.to_devanagari(text)
            if say:
                return {"say": say, "text": text}
        log.info("using template for %s", fallback)
        t = extra or ""
        if self.english():
            text = random.choice(TEMPLATES_EN[fallback]).format(u=self.cfg["user_name"], t=t)
            return {"say": text, "text": text}
        say_t, text_t = random.choice(TEMPLATES[fallback])
        text = text_t.format(u=self.cfg["user_name"], t=t)
        if self.devanagari():
            return {"say": say_t.format(u=self.cfg["user_name_devanagari"], t=t), "text": text}
        return {"say": text, "text": text}

    def _text_ok(self, text, facts):
        """False if the line broke a rule: wrong script, a made-up reminder, or the wrong time of day."""
        why = None
        if not text or len(text) > 300:
            why = "empty or too long"
        elif DEVANAGARI.search(text):
            why = "not Roman script"
        elif MADE_UP.search(text) and not any(re.search(r"remind|task", k) for k in facts):
            why = "mentions a reminder that is not in the facts"
        elif FUTURE.search(text) and not any(re.search(r"remind|alarm|tomorrow", k) for k in facts):
            why = "talks about tomorrow without facts"
        elif set(re.findall(r"\d+", text)) - known_numbers(" ".join(map(str, facts.values()))):
            why = "uses a number that is not in the facts"
        elif re.search(r"\bbeta\b", text, re.I):
            why = "calls him beta"
        elif not self.english() and len(HINDI.findall(text)) < 2:
            why = "not Hinglish"
        elif facts.get("part of day") != "morning" and MORNING.search(text):
            why = "says good morning at the wrong time"
        if why:
            log.info("rejected line (%s): %s", why, text)
        return not why

    def to_devanagari(self, text):
        """Write a Roman Hinglish line in Devanagari, word for word, so the Hindi voice can read it."""
        c = self.cfg
        system = ("Rewrite the user's Hinglish sentence in Devanagari script, word for word. Transliterate English words "
                  "too (good morning -> गुड मॉर्निंग, reminder -> रिमाइंडर, call -> कॉल). Keep numbers and times as "
                  f"digits. Write the name {c['user_name']} as {c['user_name_devanagari']}. Do not translate, add or drop "
                  "words. Reply with the Devanagari sentence only.")
        shots = [("Good night Jatin! Kal subah 7 baje alarm bajega, toh ab phone side mein rakho aur so jao.",
                  "गुड नाइट जतिन! कल सुबह 7 बजे अलार्म बजेगा, तो अब फ़ोन साइड में रखो और सो जाओ।")]
        for temperature in (0.1, 0.3):
            say = clean(self._chat(system, text, as_json=False, temperature=temperature, shots=shots))
            if say and DEVANAGARI.search(say) and not LATIN.search(say):
                return say
            log.info("rejected Devanagari version: %s", say)
        return None

    # --- understanding messages ----------------------------------------------
    def parse(self, message, now=None):
        """Turn a phone or web message into an intent dict. Actions get "sure": True only for a clear command
        (strict_command); everything else that sounds like an action is a guess, which the app asks back first."""
        now = now or datetime.now()
        sure = strict_command(message)
        if sure:
            return sure
        rel = self._relative(message, now)        # "in 20 min": work out the time here, the model gets it wrong
        if rel and not re.search(r"\balarm\b", message, re.I):
            return rel
        if re.search(r"\b(check|test)\b.*\balarm\b|\balarm\b.*\b(check|ready|set up|all set)\b", message, re.I):
            return {"intent": "check_alarm", "text": message, "due": None, "alarm_time": None}   # only reads
        if QUESTION.search(command_text(message)) and re.search(r"\balarm\b|\blights?\b|" + WAKE.pattern, message, re.I):
            return {"intent": "chat", "text": message, "due": None, "alarm_time": None}         # a question, not an order
        m = re.search(r"\balarm\b.*?\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|baje)?\b", message, re.I)
        days_named = re.search(r"\b(weekdays?|weekends?|mon|tue|wed|thu|fri|sat|sun)[a-z]*\b|\bevery ?day\b", message, re.I)
        if m and not days_named and not re.search(r"\b(off|band|cancel)\b", message, re.I):
            h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
            h = h + 12 if ap == "pm" and h < 12 else (0 if ap == "am" and h == 12 else h)
            if h < 24 and mi < 60:
                return {"intent": "alarm_set", "text": message, "due": None, "alarm_time": f"{h:02d}:{mi:02d}"}
        if LIGHTS.search(message):
            on = not re.search(r"\b(off|band|bujha)\b", message, re.I)
            return {"intent": "lights_on" if on else "lights_off", "text": message, "due": None, "alarm_time": None}
        if WAKE.search(message) and not re.search(r"\d|wake me|uthana|jagana", message, re.I):
            return {"intent": "wakeup", "text": message, "due": None, "alarm_time": None}
        system = (
            f"Now is {now:%Y-%m-%d %H:%M} ({now:%A}). The user writes in English or Hinglish. "
            "Classify the message and return ONLY JSON with keys: "
            '"intent": one of "reminder" (asks to be reminded of something), "alarm_set" (sets the alarm time), '
            '"alarm_days" (which days the alarm rings, e.g. "only on weekdays"), "alarm_off", "alarm_on", '
            '"list" (ONLY when asking to see the pending reminders or what is coming up, e.g. "list", "what reminders do I have"), '
            '"goodnight", "chat" (everything else: questions, including how the alarm, lights or Freddy work, and talk); '
            '"days": for alarm_set or alarm_days, when the message names days (weekdays, weekends, mon...), a list from '
            '"mon","tue","wed","thu","fri","sat","sun", else null; '
            '"text": for a reminder, the task in a few words, in the user\'s language; '
            '"due": for a reminder, the local date and time "YYYY-MM-DDTHH:MM" (subah=morning, dopahar=afternoon, '
            'shaam=evening, raat=night, kal=tomorrow when about the future, parso=day after tomorrow), else null; '
            '"alarm_time": for alarm_set, "HH:MM" in 24-hour time, else null.')
        out = self._chat(system, message, temperature=0.1)
        if not isinstance(out, dict) or "intent" not in out:
            return self._parse_fallback(message, now)
        intent = str(out.get("intent", "chat")).split("|")[0].strip()
        if intent == "goodnight" and not NIGHT.search(message):
            intent = "chat"                        # the model calls too much "good night"; it needs night or sleep words
        if intent == "list" and not LIST.search(message):
            log.info("parse: %r is not asking for the reminders; answering as chat", message)
            intent = "chat"
        result = {"intent": intent, "text": (out.get("text") or message).strip(), "due": None, "alarm_time": None}
        if intent == "reminder":
            try:
                due = datetime.fromisoformat(str(out.get("due")))
                if due < now - timedelta(minutes=1):
                    due += timedelta(days=1)       # "at 6" said after 6 means tomorrow
                result["due"] = due
            except Exception:
                result["intent"] = "reminder_no_time"
        if intent == "alarm_set" and out.get("days"):
            intent = result["intent"] = "alarm_days"     # a time and days: change both
        if intent == "alarm_days":
            days = [d for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
                    if d in [str(x).lower()[:3] for x in (out.get("days") or [])]]
            m = re.match(r"^(\d{1,2}):(\d{2})$", str(out.get("alarm_time") or ""))
            result.update(days=days or None,
                          alarm_time=f"{int(m.group(1)):02d}:{m.group(2)}" if m and int(m.group(1)) < 24 else None)
            if not days:
                result["intent"] = "chat"
        if intent == "alarm_set":
            m = re.match(r"^(\d{1,2}):(\d{2})$", str(out.get("alarm_time") or ""))
            if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
                result["alarm_time"] = f"{int(m.group(1)):02d}:{m.group(2)}"
            else:
                result["intent"] = "chat"
        return result

    @staticmethod
    def _relative(message, now):
        """'in 20 min ...', '2 ghante baad ...' -> a reminder with an exact time, or None."""
        m = REL.search(message)
        if not m:
            return None
        n, unit = int(m.group(1) or m.group(3)), (m.group(2) or m.group(4)).lower()
        due = now + (timedelta(hours=n) if unit[0] in "hg" else timedelta(minutes=n))
        text = message[:m.start()] + " " + message[m.end():]
        text = re.sub(r"^\s*(please\s+)?(remind|yaad\s+dila\w*)\s+(me\s+)?(to\s+|ki\s+|ke\s+)?", "", text, flags=re.I)
        text = re.sub(r"\s+(yaad\s+dila\w*|remind\s+(me|karna|kar\s*dena)|bata\s*dena)\W*$", "", text, flags=re.I)
        text = re.sub(r"^\s*(to|ki|ke)\s+", "", text.strip(" ,.!"), flags=re.I).strip(" ,.!")
        return {"intent": "reminder", "text": text or message, "due": due.replace(second=0, microsecond=0)
                + (timedelta(minutes=1) if due.second else timedelta()), "alarm_time": None}

    def _parse_fallback(self, message, now):
        """Tiny rule-based parser for 'in 10 min ...' when the model is unavailable."""
        m = re.search(r"in (\d+)\s*(min|minute|minutes|mins|hour|hours|hr|hrs)\b", message, re.I)
        if m:
            n = int(m.group(1))
            delta = timedelta(hours=n) if m.group(2).lower().startswith("h") else timedelta(minutes=n)
            text = (message[:m.start()] + message[m.end():]).replace("remind me to", "").strip(" ,.") or message
            return {"intent": "reminder", "text": text, "due": now + delta, "alarm_time": None}
        return {"intent": "chat", "text": message, "due": None, "alarm_time": None}

    def chat_reply(self, message, facts: dict):
        """A texted reply (Roman Hinglish or English) for the phone or the web page, not spoken."""
        u = self.cfg["user_name"]
        facts_txt = "\n".join(f"- {k}: {v}" for k, v in facts.items() if v not in (None, "", []))
        if self.english():
            return self._chat_reply_en(message, facts_txt)
        system = (f"You are {self.cfg['name']}, {u}'s close friend and personal assistant, living on his PC and phone. "
                  "Text back like a caring, witty Indian friend, in Roman-script Hinglish (Hindi and English words, "
                  "English letters). One to three short sentences. If he shares a feeling, be kind first, ask what "
                  "happened or suggest one small thing. Answer questions from the facts; if you do not know, say so. "
                  "Never invent reminders, events or plans. No emojis. Reply with the message only.")
        shots = [("Facts:\n- time: 22:10, Sunday\n- pending reminders: none\nMessage: thak gaya yaar aaj",
                  "Arre, lamba din tha kya? Thoda break lo, paani piyo, 10 minute aankhein band karke baitho. Baaki kaam kal dekhenge."),
                 ("Facts:\n- time: 18:00, Tuesday\n- pending reminders: none\nMessage: kal ka kya scene hai?",
                  "Kal ke liye abhi koi reminder nahi hai mere paas. Kuch add karna ho toh bolo, jaise 'kal 10 baje gym yaad dilana'.")]
        for attempt in range(2):
            out = self._chat(system, f"Facts:\n{facts_txt}\nMessage: {message}", as_json=False,
                             temperature=0.7 if attempt == 0 else 0.4, shots=shots)
            out = clean(out)
            if out and len(out) < 500 and not DEVANAGARI.search(out):
                return {"say": out, "text": out}
        say_t, text_t = random.choice(TEMPLATES["chat"])
        return {"say": text_t.format(u=u), "text": text_t.format(u=u)}

    def _chat_reply_en(self, message, facts_txt):
        u = self.cfg["user_name"]
        system = (f"You are {self.cfg['name']}, {u}'s close friend and personal assistant, living on his PC and phone. "
                  "Text back like a caring, witty friend, in simple natural English. One to three short sentences. If "
                  "he shares a feeling, be kind first, ask what happened or suggest one small thing. Answer questions "
                  "from the facts; if you do not know, say so. Never invent reminders, events or plans. No emojis. "
                  "Reply with the message only.")
        shots = [("Facts:\n- time: 22:10, Sunday\n- pending reminders: none\nMessage: so tired today",
                  "Long day, huh? Take a short break, drink some water and rest your eyes for ten minutes. The rest can wait till tomorrow."),
                 ("Facts:\n- time: 18:00, Tuesday\n- pending reminders: none\nMessage: what's on for tomorrow?",
                  "I don't have any reminders for tomorrow yet. Want me to add one? Try 'remind me tomorrow at 10 to go to the gym'.")]
        for attempt in range(2):
            out = clean(self._chat(system, f"Facts:\n{facts_txt}\nMessage: {message}", as_json=False,
                                   temperature=0.7 if attempt == 0 else 0.4, shots=shots))
            if out and len(out) < 500 and not DEVANAGARI.search(out):
                return {"say": out, "text": out}
        text = random.choice(TEMPLATES_EN["chat"]).format(u=u)
        return {"say": text, "text": text}
