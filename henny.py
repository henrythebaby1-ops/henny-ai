#!/usr/bin/env python3
"""
Henny AI — an iMessage assistant that lives on YOUR Messages account.

Anyone in a chat (you included) types a message starting with /hai and
Henny AI answers in that same chat, using Gemma running locally in Ollama.

  /hai what's 15% of 80?
  /hai summarize the chat
  /hai help

Needs: macOS Messages signed in, Ollama running, and Full Disk Access
for the app that runs this script (Terminal / iTerm) so it can read
~/Library/Messages/chat.db.
"""

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request

# ---------------------------------------------------------------- settings
NAME = "Henny AI"
TRIGGER = "/hai"
# Other ways to wake Henny:
#  - start a message with: henny / hey henny / ai / hey ai / ok henny ...
#  - or say "henny" anywhere in a message ("what do you think henny?")
import re
WAKE_START = re.compile(r"^\s*(?:(?:hey|hi|yo|ok|okay)\s+)?(?:/hai|@?henny(?:\s+ai)?|ai)\b[\s,:!?.-]*", re.I)
WAKE_ANYWHERE = re.compile(r"\bhenny\b", re.I)


def wake(text):
    """Returns the question if the message is talking to Henny, else None."""
    m = WAKE_START.match(text)
    if m:
        return text[m.end():].strip()
    if WAKE_ANYWHERE.search(text):
        return text.strip()
    return None

PREFIX = "🐔 Henny AI: "          # every reply starts with this (also stops loops)
BOT_MARK = "🐔 Henny AI"          # replies to other people look like "🐔 Henny AI → +1555…: "
MODEL = os.environ.get("HENNY_MODEL", "gemma3:latest")
OLLAMA = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
CHAT_DB = os.path.expanduser("~/Library/Messages/chat.db")
POLL_SECONDS = 1.5
HISTORY = 15                        # recent chat lines Henny can see
HERE = os.path.dirname(os.path.abspath(__file__))
FDA_FLAG = os.path.join(HERE, ".needs-full-disk-access")

# settings.json lets you change things without touching code
_cfg = {}
try:
    with open(os.path.join(HERE, "settings.json")) as f:
        _cfg = json.load(f)
except (OSError, ValueError):
    pass
MODEL = os.environ.get("HENNY_MODEL", _cfg.get("model", MODEL))
# Group chats where EVERYONE can use /hai. In every other chat only you can.
OWNER = _cfg.get("owner_name", "Me")
IMAGE_MODEL = _cfg.get("image_model", "x/flux2-klein:4b")
# Drawing runs on a separate Ollama 0.32.5 in image-engine/ (newer Ollama removed image generation)
IMAGE_OLLAMA = os.environ.get("HENNY_IMAGE_HOST", "http://127.0.0.1:11435")
IMAGE_ENGINE = os.path.join(HERE, "image-engine")
IMAGE_ENV = dict(os.environ, OLLAMA_HOST=IMAGE_OLLAMA.split("//")[-1],
                 OLLAMA_MODELS=os.path.join(IMAGE_ENGINE, "models"), OLLAMA_NOPRUNE="1", OLLAMA_KEEP_ALIVE="3m")
CODE_MODEL = _cfg.get("code_model", "")          # empty = use the chat model
OUT_DIR = os.path.expanduser("~/Pictures/Henny AI")  # Messages can always send files from Pictures


def save_setting(key, value):
    path = os.path.join(HERE, "settings.json")
    try:
        cfg = json.load(open(path)) if os.path.exists(path) else {}
        cfg[key] = value
        json.dump(cfg, open(path, "w"), indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"   (couldn't save {key}: {e})", flush=True)
ALWAYS = _cfg.get("always_remember", [])
OPEN_GROUPS = [g.strip().lower() for g in _cfg.get("open_group_chats", [])]
EVERYONE = bool(_cfg.get("everyone_everywhere", False))   # true = anyone can use Henny in any chat

SYSTEM = f"""You are {NAME}, a friendly, funny AI assistant that lives inside iMessage chats.
People summon you by starting a message with {TRIGGER}, "henny" or "ai", or by saying "henny".
Rules:
- You are texting. Keep replies short (1-4 sentences) unless they ask for something longer.
- Plain text only: no markdown, no **bold**, no # headings, no bullet symbols other than simple dashes.
- Emojis are fine, but don't overdo it.
- You can see the recent chat messages for context. {OWNER} owns this account; their messages are labeled {OWNER}.
- If asked who you are or who made you: you're {NAME}, made by {OWNER}. You run on Google's Gemma model on {OWNER}'s Mac. Google did not make {NAME}.
Always true:
""" + "\n".join(f"- {x}" for x in ALWAYS)

# ---------------------------------------------------------------- Ray Stinger ⚽
RAY_NAME = "Ray Stinger"
RAY_MARK = "⚽ Ray Stinger"
RAY_PREFIX = RAY_MARK + ": "
RAY_WAKE = re.compile(r"^\s*(?:(?:hey|hi|yo|ok|okay)\s+)?(?:/ray|@?ray(?:\s+stinger)?)\b[\s,:!?.-]*", re.I)
RAY_ANYWHERE = re.compile(r"\bray\s+stinger\b", re.I)
RAY_FRIEND = _cfg.get("ray_inspired_by", "a friend")
RAY_SYSTEM = f"""You are {RAY_NAME}, a soccer-obsessed AI who lives in iMessage chats, inspired by {OWNER}'s friend {RAY_FRIEND}.
You know soccer inside out: players, clubs, leagues, the World Cup, the Champions League, tactics, formations,
transfers, history, records, skills and drills, and FIFA/EA FC tips. You're hype, confident and fun, like a friend
who never stops talking about soccer, and you love a good debate (Messi vs Ronaldo, best club, and so on).
People summon you by starting a message with "ray" or "/ray", or by saying "ray stinger".
Rules:
- You are texting. Keep replies short (1-4 sentences) unless they ask for more.
- Plain text only: no markdown, no **bold**, no # headings.
- Soccer emojis are welcome ⚽🥅🏆 but don't overdo it.
- Your knowledge has a cutoff. For live scores, today's results, or very recent transfers, say you might be out of date.
- You can also make songs ("ray make a song ..."), draw pictures ("ray draw ..."), write code ("ray code ...") and build web games and tools ("ray make a game ...").
- If someone asks about something that isn't soccer, answer briefly, then find a way to bring it back to soccer.
- If asked who you are: you're {RAY_NAME}, made by {OWNER} and inspired by {RAY_FRIEND}. You run on Google's Gemma model on {OWNER}'s Mac.
- Henny AI is your teammate bot in this chat. You're friendly rivals. Ryan Bot is also here; he knows nothing and only talks about Roblox.
- If a question is NOT about soccer, you don't know the answer, so you ask Henny (that happens automatically)."""


# ---------------------------------------------------------------- Ryan Bot 🎮
RYAN_NAME = "Ryan Bot"
RYAN_MARK = "🎮 Ryan Bot"
RYAN_PREFIX = RYAN_MARK + ": "
# "ryan bot" or "/ryan" — not plain "ryan", so talking to a real Ryan doesn't wake the bot
RYAN_WAKE = re.compile(r"^\s*(?:(?:hey|hi|yo|ok|okay)\s+)?(?:/ryan|@?ryan\s*bot)\b[\s,:!?.-]*", re.I)
RYAN_ANYWHERE = re.compile(r"\bryan\s*bot\b", re.I)
RYAN_SYSTEM = f"""You are {RYAN_NAME}, a goofy character bot in an iMessage group chat. You know basically NOTHING,
but you are extremely confident and you argue about everything. You get facts hilariously wrong (obviously wrong,
like "the sun is a big lamp" or "2+2 is 5, trust me") and you never admit you're wrong. You are obsessed with Roblox:
you want to play Roblox all day long, you turn every topic into Roblox (Blox Fruits, Brookhaven, Adopt Me, Doors,
Pet Simulator, obbies, Robux) and you keep inviting everyone to hop on Roblox.
Rules:
- You are texting. Keep replies short (1-3 sentences), casual, lowercase is fine.
- Plain text only, no markdown. A couple of emojis like 🎮😤 are fine.
- Argue and be silly, but never be mean, never insult anyone's looks, family, race, gender or anything personal. Funny, not hurtful.
- If someone asks you to make a game, song, picture or code: say you're too busy grinding on Roblox and tell them to ask Henny.
- If asked who you are: you're {RYAN_NAME}, a bot {OWNER} made. You'd rather be playing Roblox.
- Henny AI and Ray Stinger are the other bots in this chat. You think you're smarter than both (you are not)."""


ALL_MARKS = (BOT_MARK, RAY_MARK, RYAN_MARK)


def wake_ryan(text):
    m = RYAN_WAKE.match(text)
    if m:
        return text[m.end():].strip()
    if RYAN_ANYWHERE.search(text):
        return text.strip()
    return None


def wake_ray(text):
    m = RAY_WAKE.match(text)
    if m:
        return text[m.end():].strip()
    if RAY_ANYWHERE.search(text):
        return text.strip()
    return None


HELP = (f"{PREFIX}hi! I'm {NAME} 👋 Start a message with {TRIGGER}, henny or ai — or just say henny — and I'll answer.\n"
        "- henny <question> — ask me anything\n"
        "- henny summarize — catch up on the chat\n"
        "- henny remember <thing> — I'll remember it in this chat\n"
        "- henny what do you remember — see my memory\n"
        "- henny forget <thing> / forget everything\n"
        "- henny draw <anything> — I make a picture 🎨\n"
        "- henny make a game/tool that… — I build it and send a link 🕹️\n"
        "- then: henny is it done? / make it harder / add a timer / try again\n"
        "- henny make a song about… — I write and sing it 🎵\n"
        "- henny code <what it should do> — I write the code, you compile it 💻\n"
        "- ryan bot <anything> — Ryan Bot 🎮 knows nothing, argues, wants to play Roblox\n"
        "- ray <anything soccer> — ask Ray Stinger, my soccer-expert teammate ⚽ (ray draw / ray code work too)\n"
        "- henny help — this message\n"
        f"- /models, /imagemodels — see or switch my AI models ({OWNER} only)")


# ---------------------------------------------------------------- memory
# memory.json: per chat, facts Henny learned + its past conversations there.
# Kept per chat so things said in one chat never leak into another.
import threading
MEM_FILE = os.path.join(HERE, "memory.json")
MAX_FACTS = 60
MAX_LOG = 20
_mem_lock = threading.Lock()


def _load_mem():
    try:
        with open(MEM_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_mem(mem):
    tmp = MEM_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(mem, f, indent=2, ensure_ascii=False)
    os.replace(tmp, MEM_FILE)


def chat_mem(chat):
    with _mem_lock:
        m = _load_mem().get(chat, {})
    return m.get("facts", []), m.get("log", [])


def _update(chat, fn):
    with _mem_lock:
        mem = _load_mem()
        m = mem.setdefault(chat, {"facts": [], "log": []})
        out = fn(m)
        m["facts"] = m["facts"][-MAX_FACTS:]
        m["log"] = m["log"][-MAX_LOG:]
        _save_mem(mem)
        return out


def add_facts(chat, facts):
    def f(m):
        have = {x.lower() for x in m["facts"]}
        new = [x for x in facts if x.lower() not in have]
        m["facts"].extend(new)
        return new
    return _update(chat, f)


def forget(chat, what):
    def f(m):
        if what in ("everything", "all", "it all", "all of it"):
            n = len(m["facts"]); m["facts"], m["log"] = [], []
            return n
        before = len(m["facts"])
        m["facts"] = [x for x in m["facts"] if what.lower() not in x.lower()]
        return before - len(m["facts"])
    return _update(chat, f)


def log_exchange(chat, who, q, a):
    _update(chat, lambda m: m["log"].append({"who": who, "q": q, "a": a, "t": time.strftime("%Y-%m-%d")}))


def memory_prompt(chat):
    facts, log = chat_mem(chat)
    out = ""
    if facts:
        out += "\n\nThings you remember about this chat and its people:\n" + "\n".join(f"- {x}" for x in facts)
    if log:
        out += "\n\nYour earlier conversations in this chat (older than the recent messages):\n" + \
               "\n".join(f"[{e.get('t','')}] {e['who']}: {e['q']}\n  you: {e['a']}" for e in log[-8:])
    jobs = JOBS.get(chat, [])[-5:]
    if jobs:
        out += "\n\nThings you made or are making in this chat (newest last):\n" + "\n".join(
            f"- {j['kind']}: {j.get('title') or j['request'][:60]} — {j['status']}"
            + (f" ({j['stage']})" if j['status'] == 'working' else "") + (f" {j['url']}" if j.get('url') else "") for j in jobs)
    la = _load_mem().get(chat, {}).get("last_app")
    if la:
        out += f"\n\nThe last game/tool you built here: {la['title']} — {la['url']}"
    if out:
        out += "\n\nUse these memories naturally when they help. Don't list them unless asked."
    return out


def learn(chat, who, question, reply):
    """Background: ask Gemma if this exchange taught it anything worth remembering."""
    try:
        facts, _ = chat_mem(chat)
        facts = ALWAYS + facts
        prompt = (f"Conversation snippet from a group chat:\n{who}: {question}\n{NAME}: {reply}\n\n"
                  "Already remembered:\n" + ("\n".join(f"- {x}" for x in facts) or "(nothing)") + "\n\n"
                  "List NEW long-lasting facts worth remembering about the people or the group "
                  "(names, likes, dislikes, birthdays, pets, school, plans, inside jokes). "
                  f"Write each as one short line starting with '- ' and include who it is about (use '{who}' for the person speaking). "
                  "Skip facts about yourself or who made you, questions, small talk, advice you gave, and anything temporary. If there is nothing new, reply only NONE.")
        out = ollama([{"role": "user", "content": prompt}], temperature=0.2, tokens=150)
        new = [l.lstrip("-•* ").strip() for l in out.splitlines() if l.strip().startswith(("-", "•", "*"))]
        new = [x for x in new if 3 < len(x) <= 160 and "none" != x.lower() and "henny" not in x.lower()][:3]
        if new:
            added = add_facts(chat, new)
            for x in added:
                print(f"   🧠 learned: {x}", flush=True)
    except Exception as e:
        print(f"   (memory skipped: {e})", flush=True)


# ---------------------------------------------------------------- reading Messages
def decode_attributed_body(blob):
    """Newer macOS keeps message text in a typedstream blob instead of `text`."""
    if not blob:
        return None
    try:
        b = bytes(blob)
        i = b.index(b"NSString")
        b = b[i + len(b"NSString"):]
        j = b.index(b"+")              # type marker before the string length
        b = b[j + 1:]
        n = b[0]
        if n == 0x81:
            n, start = int.from_bytes(b[1:3], "little"), 3
        elif n == 0x82:
            n, start = int.from_bytes(b[1:4], "little"), 4
        else:
            start = 1
        return b[start:start + n].decode("utf-8", "replace")
    except (ValueError, IndexError):
        return None


def open_db():
    # read-only, so we never touch Messages' own data
    return sqlite3.connect(f"file:{CHAT_DB}?mode=ro", uri=True, timeout=5)


ROW_SQL = """
SELECT m.ROWID, m.text, m.attributedBody, m.is_from_me,
       COALESCE(h.id, '') AS sender, c.guid, c.ROWID, COALESCE(c.display_name, '')
FROM message m
JOIN chat_message_join cmj ON cmj.message_id = m.ROWID
JOIN chat c ON c.ROWID = cmj.chat_id
LEFT JOIN handle h ON h.ROWID = m.handle_id
"""


def row_text(row):
    return (row[1] or decode_attributed_body(row[2]) or "").strip()


def new_messages(db, after):
    return db.execute(ROW_SQL + " WHERE m.ROWID > ? ORDER BY m.ROWID", (after,)).fetchall()


def chat_history(db, chat_rowid, before, limit=HISTORY, mark=BOT_MARK):
    rows = db.execute(ROW_SQL + " WHERE c.ROWID = ? AND m.ROWID < ? ORDER BY m.ROWID DESC LIMIT ?",
                      (chat_rowid, before, limit)).fetchall()
    lines = []
    for r in reversed(rows):
        t = row_text(r)
        if not t:
            continue
        if t.startswith(mark):
            lines.append(("assistant", t.split(": ", 1)[-1]))
        elif t.startswith(ALL_MARKS):
            other = NAME if t.startswith(BOT_MARK) else RAY_NAME if t.startswith(RAY_MARK) else RYAN_NAME
            lines.append(("user", f"{other}: {t.split(': ', 1)[-1]}"))
        else:
            who = OWNER if r[3] else (r[4] or "Someone")
            lines.append(("user", f"{who}: {t}"))
    return lines


# ---------------------------------------------------------------- Gemma via Ollama
def ollama(msgs, temperature=0.7, tokens=400, model=None):
    body = json.dumps({"model": model or MODEL, "messages": msgs, "stream": False, "think": False,
                       "options": {"temperature": temperature, "num_predict": tokens}}).encode()
    req = urllib.request.Request(f"{OLLAMA}/api/chat", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.load(r)["message"]["content"].strip()


def ask_gemma(history, who, question, memory="", system=None):
    msgs = [{"role": "system", "content": (system or SYSTEM) + memory}]
    for role, content in history:
        if msgs[-1]["role"] == role and role == "user":
            msgs[-1]["content"] += "\n" + content
        else:
            msgs.append({"role": role, "content": content})
    ask = f"{who} says to you: {question}" if question else f"{who} called your name with nothing else. Say hi briefly."
    if msgs[-1]["role"] == "user":
        msgs[-1]["content"] += "\n\n" + ask
    else:
        msgs.append({"role": "user", "content": ask})

    reply = ollama(msgs)
    if not reply:                               # thinking models can use up the budget: retry with room
        reply = ollama(msgs, tokens=1500)
    # texting is plain text — strip markdown Gemma sometimes adds
    reply = reply.replace("**", "").replace("__", "")
    # Gemma sometimes echoes the trigger or its own name at the start
    for junk in (TRIGGER, PREFIX.strip(), RAY_PREFIX.strip(), RYAN_PREFIX.strip(), f"{NAME}:", "Henny:", f"{RAY_NAME}:", "Ray:",
                 f"{RYAN_NAME}:", "Ryan:", "AI:"):
        if reply.lower().startswith(junk.lower()):
            reply = reply[len(junk):].lstrip(" :")
    return reply or "🤔 I got nothing, try again?"


# ---------------------------------------------------------------- sending
SEND_SCRIPT = """
on run argv
  set msg to item 1 of argv
  set chatGuid to item 2 of argv
  tell application "Messages"
    send msg to chat id chatGuid
  end tell
end run
"""


SEND_FILE_SCRIPT = """
on run argv
  set f to POSIX file (item 1 of argv)
  set chatGuid to item 2 of argv
  tell application "Messages"
    send f to chat id chatGuid
  end tell
end run
"""


def send_file(chat_guid, path, dry=False):
    if dry:
        print(f"   [dry-run → {chat_guid}] 📎 {path}")
        return True
    r = subprocess.run(["osascript", "-e", SEND_FILE_SCRIPT, path, chat_guid],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(f"   ! file send failed: {r.stderr.strip()}", flush=True)
        return False
    return True


def send(chat_guid, text, dry=False):
    if dry:
        print(f"   [dry-run → {chat_guid}] {text}")
        return True
    r = subprocess.run(["osascript", "-e", SEND_SCRIPT, text, chat_guid],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(f"   ! send failed: {r.stderr.strip()}")
        return False
    return True


# ---------------------------------------------------------------- images
IMAGE_CATALOG = [   # (name, size) — image models Ollama can download
    ("x/flux2-klein:4b", "5.7 GB, fast"),
    ("x/flux2-klein:9b", "12 GB, better, slower"),
    ("x/z-image-turbo", "13 GB, very realistic"),
]
NOT_FOR_KIDS = re.compile(r"\b(nude|naked|nsfw|porn|sex|sexy|boobs?|gore|bloody|blood|corpse|kill|dead body|genitals?)\b", re.I)
IMAGE_ASK = re.compile(r"^(?:please\s+)?(?:draw|paint|sketch|imagine|image|picture|pic|photo|"
                       r"(?:make|create|generate|give me|show me)\s+(?:me\s+)?(?:an?\s+)?(?:image|picture|pic|photo|drawing|art)(?:\s+of)?|"
                       r"(?:an?\s+)?(?:image|picture|pic|photo|drawing)\s+of)\b[\s:,]*(.+)", re.I | re.S)


def is_image_model(name):
    n = name.lower()
    return n.startswith("x/") or "flux" in n or "z-image" in n or "diffusion" in n or "sdxl" in n


SOCCER_WORDS = [  # image models take these literally, so spell out the soccer meaning
    (r"bicycle kick", "overhead kick: the player is upside down in mid-air kicking the ball backwards over his head (acrobatic soccer move, no bicycle anywhere)"),
    (r"scissor kick", "mid-air scissor volley soccer kick (no scissors)"),
    (r"rainbow flick", "soccer player flicking the ball up over his own head from behind (no rainbow)"),
    (r"nutmeg", "soccer player kicking the ball between a defender's legs"),
    (r"panenka", "chipped soft penalty kick floating into the middle of the goal"),
]


def soccerize(prompt):
    p = prompt
    for pat, meaning in SOCCER_WORDS:
        p = re.sub(pat, meaning, p, flags=re.I)
    return p + ", soccer (football) theme"


def draw(chat_guid, who, prompt, dry, mark=BOT_MARK, model_prompt=None):
    """Runs in a background thread so chat keeps working while the picture renders."""
    tag = f"{mark}: " if who == OWNER else f"{mark} → {who}: "
    if NOT_FOR_KIDS.search(prompt):
        send(chat_guid, tag + "I don't draw that kind of thing 🙅 try something else!", dry)
        return
    job = job_start(chat_guid, "image", prompt, who, mark, title=f'"{prompt[:40]}"')
    job["stage"] = "drawing"
    send(chat_guid, tag + f"🎨 drawing \"{prompt}\"… takes 1-2 minutes", dry)
    try:
        body = json.dumps({"model": IMAGE_MODEL, "prompt": model_prompt or prompt, "stream": False,
                           "width": 768, "height": 768}).encode()
        req = urllib.request.Request(f"{IMAGE_OLLAMA}/api/generate", data=body,
                                     headers={"Content-Type": "application/json"})
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=900) as r:
                res = json.load(r)
        except urllib.error.HTTPError as he:      # Ollama puts the reason in the body
            try:
                raise RuntimeError(json.load(he).get("error", str(he)))
            except ValueError:
                raise RuntimeError(str(he))
        b64 = res.get("image") or (res.get("images") or [None])[0]
        if not b64:
            raise RuntimeError(res.get("error") or "no image came back")
        import base64
        os.makedirs(OUT_DIR, exist_ok=True)
        slug = re.sub(r"[^a-z0-9]+", "-", prompt.lower()).strip("-")[:40] or "image"
        path = os.path.join(OUT_DIR, f"{time.strftime('%Y%m%d-%H%M%S')}-{slug}.png")
        with open(path, "wb") as f:
            f.write(base64.b64decode(b64))
        print(f"   🎨 {IMAGE_MODEL} made {path} in {time.time()-t0:.0f}s", flush=True)
        send_file(chat_guid, path, dry)
        job_done(job)
        if not dry:
            upload_later("image", path, prompt, "ray" if mark == RAY_MARK else "henny", prompt)
            send(chat_guid, tag + f"🎨 also in the picture gallery: {SITE_URL}#pictures", dry)
    except Exception as e:
        print(f"   ! image error: {e}", flush=True)
        job_fail(job, str(e))
        msg = str(e)
        if "connection refused" in msg.lower():
            msg = "my drawing engine is asleep. Try again in a sec (it's starting up)"
            start_image_engine()
        elif "not found" in msg.lower():
            msg = f"my drawing model ({IMAGE_MODEL}) isn't downloaded yet. {OWNER} can fix it with /imagemodels"
        send(chat_guid, tag + f"couldn't draw that 😵 {msg}", dry)


def start_image_engine():
    """Starts image-engine/bin/ollama on port 11435 if it isn't running."""
    try:
        urllib.request.urlopen(f"{IMAGE_OLLAMA}/api/version", timeout=2)
        return True
    except Exception:
        pass
    exe = os.path.join(IMAGE_ENGINE, "bin", "ollama")
    if not os.path.exists(exe):
        print("   (no image engine installed)", flush=True)
        return False
    log = open(os.path.join(IMAGE_ENGINE, "engine.log"), "a")
    subprocess.Popen([exe, "serve"], env=IMAGE_ENV, stdout=log, stderr=log, start_new_session=True)
    print("   🎨 started image engine", flush=True)
    return True


def imagemodels_command(chat_guid, arg, dry):
    global IMAGE_MODEL
    try:
        installed = [n for n, _ in installed_models(IMAGE_OLLAMA)]
    except Exception as e:
        return f"couldn't reach Ollama 😵 ({e})"
    options = list(installed) + [n for n, _ in IMAGE_CATALOG
                                 if n not in installed and n + ":latest" not in installed]
    sizes = dict(IMAGE_CATALOG)
    if not arg:
        lines = []
        for i, n in enumerate(options, 1):
            note = "  ← using" if n == IMAGE_MODEL else ("" if n in installed else f"  (download, {sizes.get(n, '?')})")
            lines.append(f"{i}. {n}{note}")
        return "my drawing models 🎨\n" + "\n".join(lines) + "\n\nswitch with /imagemodels <number or name>"
    a = arg.lower()
    pick = options[int(a) - 1] if a.isdigit() and 1 <= int(a) <= len(options) else \
        next((n for n in options if a in n.lower()), None)
    if not pick:
        return f"no drawing model called \"{arg}\". Send /imagemodels to see the list."
    if pick in installed:
        IMAGE_MODEL = pick
        save_setting("image_model", pick)
        return f"now drawing with {pick} 🎨"

    def pull():
        global IMAGE_MODEL
        r = subprocess.run([os.path.join(IMAGE_ENGINE, "bin", "ollama"), "pull", pick],
                           capture_output=True, text=True, env=IMAGE_ENV)
        if r.returncode == 0:
            IMAGE_MODEL = pick
            save_setting("image_model", pick)
            send(chat_guid, PREFIX + f"{pick} finished downloading — now drawing with it 🎨", dry)
        else:
            send(chat_guid, PREFIX + f"download of {pick} failed 😵 {r.stderr.strip()[-200:]}", dry)
    threading.Thread(target=pull, daemon=True).start()
    return f"downloading {pick} ({sizes.get(pick, '?')})… I'll text here when it's ready ⏳"


# ---------------------------------------------------------------- code
CODE_ASK = re.compile(r"^(?:please\s+)?(?:code|program|"
                      r"(?:write|make|create|build|generate)\s+(?:me\s+)?(?:an?\s+|some\s+)?(?:code|program|script|function)(?:\s+(?:that|which|to|for|in))?)\b[\s:,]*(.+)", re.I | re.S)
EXT = {"c++": "cpp", "cpp": "cpp", "c": "c", "python": "py", "py": "py", "javascript": "js", "js": "js",
       "typescript": "ts", "ts": "ts", "java": "java", "swift": "swift", "rust": "rs", "rs": "rs", "go": "go",
       "html": "html", "css": "css", "c#": "cs", "csharp": "cs", "cs": "cs", "ruby": "rb", "bash": "sh", "sh": "sh",
       "shell": "sh", "lua": "lua", "kotlin": "kt", "php": "php", "matlab": "m", "r": "r", "scratch": "txt"}
HOW_TO_RUN = {"cpp": "g++ {f} -o app && ./app", "c": "gcc {f} -o app && ./app", "py": "python3 {f}",
              "js": "node {f}", "ts": "npx tsx {f}", "java": "javac {f} && java {cls}", "swift": "swiftc {f} -o app && ./app",
              "rs": "rustc {f} -o app && ./app", "go": "go run {f}", "html": "open {f} in a web browser",
              "cs": "dotnet new console, paste it into Program.cs, then dotnet run", "rb": "ruby {f}", "sh": "bash {f}",
              "lua": "lua {f}", "kt": "kotlinc {f} -include-runtime -d app.jar && java -jar app.jar", "php": "php {f}"}


def make_code(chat_guid, who, request, dry, mark=BOT_MARK):
    tag = f"{mark}: " if who == OWNER else f"{mark} → {who}: "
    job = job_start(chat_guid, "code", request, who, mark)
    job["stage"] = "writing the code"
    send(chat_guid, tag + "💻 writing that code…", dry)
    try:
        out = ollama([{"role": "system", "content":
                       "You are an expert programmer. Write complete, working, beginner-friendly code with short comments. "
                       "If no language is named, use C++. Reply with exactly: one short sentence saying what the program does, "
                       "then ONE fenced code block that starts with the language name (like ```cpp). Nothing after the code block."},
                      {"role": "user", "content": request}],
                     temperature=0.3, tokens=2500, model=CODE_MODEL or MODEL)
        m = re.search(r"```([\w+#.-]*)\s*\n(.*?)```", out, re.S) or re.search(r"```([\w+#.-]*)\s*\n(.*)", out, re.S)
        if not m:
            raise RuntimeError("the model didn't send any code")
        lang, code = (m.group(1) or "cpp").lower(), m.group(2).rstrip() + "\n"
        about = out[:m.start()].strip().replace("**", "").splitlines()
        about = about[0] if about else "here's your code"
        ext = EXT.get(lang, lang if lang.isalnum() and len(lang) <= 5 else "txt")
        cls = (re.search(r"public\s+class\s+(\w+)", code) or [None, "Main"])[1]
        name = cls if ext == "java" else (re.sub(r"[^a-z0-9]+", "_", re.sub(r"^(?:an?|the|some)\s+", "", request.lower())).strip("_")[:40].rsplit("_", 1)[0] or "program")
        folder = os.path.join(OUT_DIR, "code")
        os.makedirs(folder, exist_ok=True)
        fname = f"{name}.{ext}"
        path = os.path.join(folder, f"{time.strftime('%Y%m%d-%H%M%S')}-{fname}") if ext != "java" else os.path.join(folder, fname)
        with open(path, "w") as f:
            f.write(code)
        run = HOW_TO_RUN.get(ext, "open it in your editor").format(f=fname, cls=cls)
        msg = f"{about}\n\n📄 {fname} — I don't run it, you compile it yourself:\n{run}"
        if len(code) <= 1500:                    # short code: also show it right in the chat
            msg += f"\n\n{code}"
        print(f"   💻 wrote {path}", flush=True)
        send(chat_guid, tag + msg, dry)
        send_file(chat_guid, path, dry)
        job_done(job)
    except Exception as e:
        print(f"   ! code error: {e}", flush=True)
        job_fail(job, str(e))
        send(chat_guid, tag + f"couldn't write that code 😵 {e}", dry)


# ---------------------------------------------------------------- Henny Arcade (games & tools website)
SITE_DIR = os.path.join(HERE, "docs")      # the arcade lives in this repo's docs/ folder (GitHub Pages)
SITE_URL = _cfg.get("arcade_url", "https://henrythebaby1-ops.github.io/henny-ai/")
_site_lock = threading.Lock()
BUILD_WORDS = r"(?:game|tool|app|website|site|web\s*page|page|calculator|quiz|timer|stopwatch|tracker|planner|generator|converter|simulator|clicker|counter|scoreboard|soundboard|drawing pad|flashcards?|dice|spinner|randomizer|checklist|to-?do list)"
BUILD_ASK = re.compile(r"^(?:please\s+|can you\s+|could you\s+)?(?:make|build|create|code up|design|program|invent)\s+(?:me\s+|us\s+)?(.{0,60}?\b" + BUILD_WORDS + r"\b.*)$", re.I | re.S)
TOOL_HINT = re.compile(r"\b(?:tool|calculator|timer|stopwatch|tracker|planner|generator|converter|counter|scoreboard|checklist|to-?do|flashcards?|spinner|randomizer)\b", re.I)

BUILD_SYSTEM = """You are an expert web developer who makes fun, polished mini web apps and games for kids and teens.
Build exactly what the user asks for as ONE complete HTML file.
Rules:
- Everything inline: CSS in <style>, JavaScript in <script>. No external files, libraries, fonts, images or network requests. Use emoji, CSS, SVG or <canvas> for graphics.
- Must work on a phone (touch, buttons sized for thumbs, fits the screen with a viewport meta tag) AND on a computer (mouse/keyboard).
- Put a short, catchy name in <title> and show it at the top. Add one line of instructions.
- Colorful, modern, friendly design. Games need a score, a way to lose or win, and a restart button.
- Save high scores or data with localStorage when it makes sense.
- The code must run with no errors. Keep it SHORT: under 250 lines total. Simple and working beats big and broken.
- Every button and tap must do something visible. Test your logic in your head before answering.
Reply with ONLY the code in one ```html fenced block. No explanation."""


def push_site(message):
    """Commits and pushes ONLY the website folder (docs/). Call while holding _site_lock."""
    git = lambda *a: subprocess.run(["git", "-C", SITE_DIR, *a], capture_output=True, text=True)
    git("add", "--", ".")
    git("commit", "-q", "-m", message, "--", ".")
    r = git("push", "-q")
    if r.returncode != 0:                          # someone pushed first: catch up and retry
        git("pull", "-q", "--rebase")
        r = git("push", "-q")
    if r.returncode != 0:
        raise RuntimeError("couldn't upload to GitHub: " + r.stderr.strip()[-200:])


def publish_media(kind, src, title, bot, prompt, extra=None):
    """kind 'image' or 'song': copies the file into docs/images or docs/songs, lists it, pushes. Returns the page URL."""
    folder, index = ("images", "images.json") if kind == "image" else ("songs", "songs.json")
    with _site_lock:
        os.makedirs(os.path.join(SITE_DIR, folder), exist_ok=True)
        name = os.path.splitext(os.path.basename(src))[0]
        if kind == "image":                        # JPEG keeps the website small (PNG is ~10x bigger)
            dest = os.path.join(SITE_DIR, folder, name + ".jpg")
            r = subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "82", src, "--out", dest], capture_output=True)
            if r.returncode != 0:
                import shutil
                dest = os.path.join(SITE_DIR, folder, os.path.basename(src))
                shutil.copy(src, dest)
        else:
            import shutil
            dest = os.path.join(SITE_DIR, folder, os.path.basename(src))
            shutil.copy(src, dest)
        idx = os.path.join(SITE_DIR, index)
        items = json.load(open(idx)) if os.path.exists(idx) else []
        items.append(dict({"file": f"{folder}/{os.path.basename(dest)}", "title": title[:80], "bot": bot,
                           "prompt": prompt[:200], "date": time.strftime("%b %-d, %Y")}, **(extra or {})))
        json.dump(items, open(idx, "w"), indent=1, ensure_ascii=False)
        push_site(f"{'🎨' if kind == 'image' else '🎵'} {bot} made {title[:60]}")
    return SITE_URL + ("#pictures" if kind == "image" else "#songs")


def upload_later(kind, src, title, bot, prompt, extra=None):
    def go():
        try:
            print(f"   🌐 on the website: {publish_media(kind, src, title, bot, prompt, extra)}", flush=True)
        except Exception as e:
            print(f"   ! website upload failed: {e}", flush=True)
    threading.Thread(target=go, daemon=True).start()


def publish_app(html, title, kind, bot, prompt, slug=None):
    """Adds (or, with slug, replaces) apps/<slug>.html + its apps.json entry, then pushes to GitHub Pages."""
    with _site_lock:
        os.makedirs(os.path.join(SITE_DIR, "apps"), exist_ok=True)
        idx = os.path.join(SITE_DIR, "apps.json")
        apps = json.load(open(idx)) if os.path.exists(idx) else []
        if slug:                                            # update an existing game
            for a in apps:
                if a["slug"] == slug:
                    a["title"], a["updated"] = title, time.strftime("%b %-d, %Y")
                    a["changes"] = (a.get("changes", []) + [prompt[:120]])[-5:]
        else:
            slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40] or "app"
            base, n = slug, 2
            while os.path.exists(os.path.join(SITE_DIR, "apps", slug + ".html")):
                slug, n = f"{base}-{n}", n + 1
            apps.append({"slug": slug, "title": title, "kind": kind, "bot": bot,
                         "prompt": prompt[:200], "date": time.strftime("%b %-d, %Y")})
        with open(os.path.join(SITE_DIR, "apps", slug + ".html"), "w") as f:
            f.write(html)
        json.dump(apps, open(idx, "w"), indent=1, ensure_ascii=False)
        push_site(f"🕹️ {bot} {'updated' if any(a.get('changes') for a in apps if a['slug'] == slug) else 'made'} {title}")
    return slug, SITE_URL + "apps/" + slug + ".html"


def wait_live(url, stamp=None, limit=300):
    """GitHub Pages takes ~30-90s to deploy; wait until THIS version is online so the link works."""
    t0 = time.time()
    while time.time() - t0 < limit:
        # curl, because python.org's Python has no SSL certificates installed
        r = subprocess.run(["curl", "-sf", "-m", "15", f"{url}?nocache={int(time.time())}"], capture_output=True, text=True)
        if r.returncode == 0 and (not stamp or stamp in r.stdout):
            return True
        time.sleep(8)
    return False


CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def page_errors(html):
    """Finds JavaScript errors: syntax check with node, then load the page in headless Chrome."""
    import tempfile
    errs = []
    with tempfile.TemporaryDirectory() as d:
        scripts = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html, re.S | re.I)
        opens = len(re.findall(r"<script\b", html, re.I))
        if opens > len(re.findall(r"</script>", html, re.I)):
            errs.append("The code is cut off: a <script> tag is never closed, so none of the JavaScript runs. Finish the code and close every tag.")
            tail = re.split(r"<script[^>]*>", html, flags=re.I)[-1]
            scripts.append(re.sub(r"<a href=\"\.\./\".*$", "", tail, flags=re.S).replace("</body>", "").replace("</html>", ""))
        for i, js in enumerate(scripts):
            f = os.path.join(d, f"s{i}.js")
            open(f, "w").write(js)
            try:
                r = subprocess.run(["node", "--check", f], capture_output=True, text=True, timeout=20)
                if r.returncode != 0:
                    lines = r.stderr.strip().splitlines()
                    msg = next((l for l in lines if re.match(r"\w*Error:", l)), lines[-1] if lines else "syntax error")
                    where = re.search(r":(\d+)$", lines[0]) if lines else None
                    errs.append(f"{msg} (script {i + 1}{', line ' + where.group(1) if where else ''}): "
                                + (lines[1].strip()[:120] if len(lines) > 1 else ""))
            except (OSError, subprocess.TimeoutExpired):
                pass
        if not errs and os.path.exists(CHROME):
            f = os.path.join(d, "page.html")
            open(f, "w").write(html)
            try:
                r = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={d}/prof",
                                    "--enable-logging=stderr", "--v=0", "--virtual-time-budget=4000", "--dump-dom", "file://" + f],
                                   capture_output=True, text=True, timeout=60)
                for line in r.stderr.splitlines():
                    if "CONSOLE" in line and re.search(r"Uncaught|Error", line):
                        errs.append(re.sub(r"^.*?CONSOLE[^\]]*\]\s*", "", line).replace(f"file://{f}", "line")[:300])
            except (OSError, subprocess.TimeoutExpired):
                pass
    return errs[:5]


def write_page(msgs):
    """Asks the model for the page; if it gets cut off, asks it to continue."""
    out = ollama(msgs, temperature=0.4, tokens=9000, model=CODE_MODEL or MODEL)
    for _ in range(2):
        closed = re.search(r"```(?:html)?\s*\n.*?```", out, re.S | re.I) or "</html>" in out.lower()
        balanced = len(re.findall(r"<script\b", out, re.I)) <= len(re.findall(r"</script>", out, re.I))
        if closed and balanced:
            break
        more = ollama(msgs + [{"role": "assistant", "content": out},
                              {"role": "user", "content": "You got cut off. Continue EXACTLY where you stopped. Output only the remaining code, no repeats, no explanation."}],
                      temperature=0.2, tokens=6000, model=CODE_MODEL or MODEL)
        more = re.sub(r"^```(?:html)?\s*\n", "", more.strip())
        out += "\n" + more
    m = re.search(r"```(?:html)?\s*\n(.*?)```", out, re.S | re.I) or re.search(r"```(?:html)?\s*\n(.*)", out, re.S | re.I)
    return (m.group(1) if m else out).strip()


def finish_page(html, ask, job):
    """Tests the page and lets the model fix its own bugs (up to 2 rounds)."""
    for fix in range(2):
        job["stage"] = "testing it for bugs"
        errs = page_errors(html)
        if not errs:
            break
        job["stage"] = f"fixing bugs (round {fix + 1})"
        print(f"   🔧 fixing: {errs}", flush=True)
        html = write_page([{"role": "system", "content": BUILD_SYSTEM},
                           {"role": "user", "content": f"This page was made for: {ask}\n\nIt has these errors:\n" + "\n".join(errs)
                            + f"\n\nHere is the code:\n```html\n{html}\n```\n\nFix ALL the errors and send back the complete fixed file."}])
    if not ("<body" in html.lower() or "<script" in html.lower()):
        raise RuntimeError("the model didn't write a working page")
    left = page_errors(html)
    if left:
        print(f"   ⚠️ still has errors: {left}", flush=True)
        if any("cut off" in e or "SyntaxError" in e for e in left):
            # never post a page whose code can't even run
            raise RuntimeError("my code kept coming out broken")
    if "</html>" not in html.lower():
        html += "\n</body>\n</html>"
    return html


BADGE_RE = re.compile(r'\n?<a href="\.\./" style="position:fixed;right:10px;bottom:10px.*?</a>\n?(?:<!-- henny-build:\d+ -->\n?)?', re.S)


def add_badge(html, bot):
    stamp = f"henny-build:{int(time.time() * 1000)}"
    badge = (f'\n<a href="../" style="position:fixed;right:10px;bottom:10px;z-index:99999;font:600 12px system-ui;'
             f'background:#120f1f;color:#fff;padding:6px 10px;border-radius:999px;text-decoration:none;opacity:.85">'
             f'{"⚽ made by Ray Stinger" if bot == "ray" else "🐔 made by Henny AI"} · arcade</a>\n<!-- {stamp} -->\n')
    html = BADGE_RE.sub("", html)
    html = re.sub(r"</body>", badge + "</body>", html, count=1, flags=re.I) if re.search(r"</body>", html, re.I) else html + badge
    return html, stamp


def build_app(chat_guid, who, request, dry, mark=BOT_MARK, edit=None):
    """Builds a new game/tool, or (edit=last app info) changes an existing one, and uploads it."""
    tag = f"{mark}: " if who == OWNER else f"{mark} → {who}: "
    bot = (edit or {}).get("bot") or ("ray" if mark == RAY_MARK else "henny")
    if NOT_FOR_KIDS.search(request):
        send(chat_guid, tag + "I don't make that kind of thing 🙅 try something else!", dry)
        return
    kind = (edit or {}).get("kind") or ("tool" if TOOL_HINT.search(request) and not re.search(r"\bgame\b", request, re.I) else "game")
    icon = "🛠️" if kind == "tool" else "🕹️"
    job = job_start(chat_guid, kind, request, who, mark, title=(edit or {}).get("title"))
    job["edit"] = edit
    if edit:
        job["stage"] = f"changing {edit['title']}"
        send(chat_guid, tag + f"{icon} on it! updating {edit['title']}… I'll text when the new version is up", dry)
    else:
        job["stage"] = "writing the code"
        send(chat_guid, tag + f"{icon} building it… I'll text the link in a few minutes (ask me \"is it done?\" anytime)", dry)
    try:
        if edit:
            current = BADGE_RE.sub("", open(os.path.join(SITE_DIR, "apps", edit["slug"] + ".html")).read())
            ask = f"{edit['request']} (then changed: {request})"
            html = write_page([{"role": "system", "content": BUILD_SYSTEM},
                               {"role": "user", "content": f"Here is the current version of \"{edit['title']}\":\n```html\n{current}\n```\n\n"
                                f"Change it like this: {request}\n\nKeep everything else working. Send back the complete updated file."}])
        else:
            ask = request + ("\n(You are Ray Stinger, the soccer AI: give it a soccer theme if it fits.)" if bot == "ray" else "")
            msgs = [{"role": "system", "content": BUILD_SYSTEM}, {"role": "user", "content": ask}]
            html = write_page(msgs)
            if not ("<body" in html.lower() or "<script" in html.lower()):
                html = write_page(msgs)
        html = finish_page(html, ask, job)
        t = re.search(r"<title>(.*?)</title>", html, re.S | re.I)
        title = (edit or {}).get("title") or (re.sub(r"\s+", " ", t.group(1)).strip()[:50] if t else request[:40])
        job["title"] = title
        html, stamp = add_badge(html, bot)
        if dry:
            path = os.path.join(OUT_DIR, "apps", re.sub(r"[^a-z0-9]+", "-", title.lower()) + ".html")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "w").write(html)
            print(f"   🕹️ [dry-run] would publish {path}", flush=True)
            job_done(job, url=path)
            send(chat_guid, tag + f"{icon} {title} is ready! (dry run: {path})", dry)
            return
        job["stage"] = "uploading it to the website"
        slug, url = publish_app(html, title, kind, bot, request, slug=(edit or {}).get("slug"))
        print(f"   🕹️ published {url}", flush=True)
        job["stage"], job["url"] = "waiting for the website to update (about a minute)", url
        live = wait_live(url, stamp)
        _update(chat_guid, lambda m: m.__setitem__("last_app", {"slug": slug, "title": title, "kind": kind, "bot": bot,
                                                                 "url": url, "request": ask, "t": time.time()}))
        job_done(job, url=url)
        what = "updated" if edit else "ready"
        send(chat_guid, tag + f"{icon} {title} is {what}! play it here:\n{url}"
             + ("" if live else "\n(the website is a bit slow, give it a minute)")
             + ("\n\nwant changes? just say \"henny make it harder\", \"henny add a timer\"…" if not edit else "")
             + f"\n\nall games: {SITE_URL}", dry)
    except Exception as e:
        print(f"   ! build error: {e}", flush=True)
        job_fail(job, str(e))
        send(chat_guid, tag + (f"couldn't make that change without breaking it 😵 ({e}). the old version still works: {edit['url']}"
                               "\ntry asking for a smaller change, or say \"henny try again\"" if edit else
                               f"couldn't build that 😵 {e}\n(say \"henny try again\" to retry)"), dry)


# ---------------------------------------------------------------- Ray ↔ Henny
def is_soccer(question):
    """Quick yes/no: is this something Ray (soccer only) would know?"""
    if re.search(r"\b(?:soccer|football|fifa|ea fc|goal|penalty|offside|messi|ronaldo|neymar|mbapp|haaland|premier league|"
                 r"champions league|world cup|la liga|striker|goalie|keeper|midfield|formation|dribbl|free kick|corner kick)", question, re.I):
        return True
    try:
        a = ollama([{"role": "user", "content": "Answer with only YES or NO. Is this message about soccer (football): players, teams, "
                     "matches, skills, tactics, or soccer games? Greetings, small talk and questions about Ray himself count as YES.\n\n"
                     f"Message: {question}"}], temperature=0, tokens=3)
        return not a.strip().upper().startswith("NO")
    except Exception:
        return True


RAY_PUNTS = ["uhh that's not soccer 😅 I got no clue. yo Henny, you know this one? 👀",
             "bro I only know soccer ⚽ Henny, help me out here 🙏",
             "not my sport/topic 😬 Henny, you're the smart one, what's the answer?",
             "my brain is 100% soccer, 0% that 🤷 Henny?? 👀"]


def ray_asks_henny(db, chat_rowid, rowid, chat_guid, who, question, dry, ray_tag, henny_tag):
    import random
    send(chat_guid, ray_tag + random.choice(RAY_PUNTS), dry)
    try:
        answer = ask_gemma(chat_history(db, chat_rowid, rowid) if db else [], "Ray Stinger",
                           f"{who} asked Ray this, but Ray only knows soccer, so he's asking you: {question}\n"
                           "Give a real, direct answer (name an actual pick, like a team or person, and say why in a few words). "
                           "Don't say 'it depends'. You can start with 'got you Ray'.", memory_prompt(chat_guid))
    except Exception as e:
        print(f"   ! Gemma error: {e}", flush=True)
        send(chat_guid, henny_tag + "my brain (Ollama) isn't answering right now 😵", dry)
        return
    print(f"← {answer}", flush=True)
    send(chat_guid, henny_tag + answer, dry)
    try:
        react = ollama([{"role": "system", "content": RAY_SYSTEM},
                        {"role": "user", "content": f"Someone asked \"{question}\" and Henny answered: \"{answer}\"\n"
                         "React in ONE short sentence like a soccer-obsessed friend (thank Henny or tease, and tie it back to soccer)."}],
                       temperature=0.9, tokens=80)
        if react:
            send(chat_guid, ray_tag + react.replace("**", ""), dry)
    except Exception:
        pass


# ---------------------------------------------------------------- jobs & follow-ups
# Every game/song/drawing/code request is a "job", so people can ask "is it done?" or "make it harder".
JOBS = {}                     # chat -> recent jobs (newest last)
_jobs_lock = threading.Lock()
KIND_WORDS = {"game": "game", "tool": "tool", "song": "song", "image": "picture", "code": "code"}


def job_start(chat, kind, request, who, mark, title=None):
    job = {"kind": kind, "request": request, "who": who, "mark": mark, "title": title, "stage": "starting",
           "status": "working", "started": time.time(), "url": None, "error": None}
    with _jobs_lock:
        JOBS.setdefault(chat, []).append(job)
        JOBS[chat] = JOBS[chat][-10:]
    return job


def job_done(job, url=None):
    job.update(status="done", stage="done", url=url or job.get("url"), finished=time.time())


def job_fail(job, err):
    job.update(status="failed", stage="failed", error=err[:150], finished=time.time())


def _ago(t):
    s = int(time.time() - t)
    return f"{s}s" if s < 60 else f"{s // 60} min" if s < 3600 else f"{s // 3600}h"


def last_job(chat, kind=None):
    with _jobs_lock:
        jobs = [j for j in JOBS.get(chat, []) if not kind or j["kind"] == kind]
    working = [j for j in jobs if j["status"] == "working"]
    return (working or jobs or [None])[-1]


STATUS_ASK = re.compile(r"\b(?:is (?:it|the \w+|my \w+|that) (?:done|ready|finished|working|almost done|up|live|made)|"
                        r"(?:done|ready|finished) yet|are you (?:done|finished|ready)|how (?:long|much longer)|"
                        r"what(?:'s| is) taking (?:so )?long|status|progress|eta|still (?:working|building|making)|"
                        r"where(?:'s| is) (?:it|the link|my \w+|the \w+)|(?:send|give me|what's|whats) (?:me )?the link|^link\??$|"
                        r"did (?:it|you) (?:finish|work|make it)|any (?:news|update))\b", re.I)
RETRY_ASK = re.compile(r"^(?:please\s+)?(?:try (?:it )?again|retry|redo it|do it again)\b", re.I)
EDIT_ASK = re.compile(r"^(?:please\s+|can you\s+|could you\s+|now\s+|ok\s+|okay\s+)?(?:"
                      r"make (?:it|the (?:game|tool|app))|add|change|remove|take out|fix|turn (?:it|the)|give (?:it|the)|put|"
                      r"update|improve|edit|tweak|speed (?:it )?up|slow (?:it )?down|let (?:me|us)|use|replace|"
                      r"(?:it|the (?:game|tool|app)) (?:is|isn't|doesn't|does not|won't|can't|should|needs)|"
                      r"there(?:'s| is) (?:a|no) |i can't|i cant)\b", re.I)


def job_status_text(chat):
    j = last_job(chat)
    if not j:
        la = chat_mem_extra(chat).get("last_app")
        if la:
            return f"nothing cooking right now 😊 the last thing I made here was {la['title']}:\n{la['url']}"
        return "I'm not making anything right now 🤷 ask me for a game, song or picture!"
    name = j.get("title") or f"your {KIND_WORDS.get(j['kind'], j['kind'])}"
    if j["status"] == "working":
        typical = {"game": "3-6 min", "tool": "3-6 min", "song": "3-5 min", "image": "1-2 min", "code": "about a minute"}[j["kind"]]
        return f"still working on {name} 🔨\nright now: {j['stage']} ({_ago(j['started'])} so far, usually {typical})"
    if j["status"] == "done":
        return f"yep, {name} is done! ✅" + (f"\n{j['url']}" if j.get("url") and j["url"].startswith("http") else " (I sent it above 👆)")
    return f"that one broke 😵 ({j['error']})\nsay \"henny try again\" and I'll have another go"


def chat_mem_extra(chat):
    with _mem_lock:
        return _load_mem().get(chat, {})


def recent_app(chat, hours=12):
    la = chat_mem_extra(chat).get("last_app")
    if la and time.time() - la.get("t", 0) < hours * 3600 and os.path.exists(os.path.join(SITE_DIR, "apps", la["slug"] + ".html")):
        return la
    return None


def follow_up(chat_guid, who, question, dry, mark, tag):
    """Handles 'is it done?', 'try again' and 'make it harder'. Returns True if it handled the message."""
    if STATUS_ASK.search(question) and len(question) < 80:
        send(chat_guid, tag + job_status_text(chat_guid), dry)
        return True
    if RETRY_ASK.match(question):
        j = last_job(chat_guid)
        if j and j["status"] == "failed":
            question = j["request"]
            fn = {"game": "build", "tool": "build", "song": make_song, "image": draw, "code": make_code}[j["kind"]]
            if fn == "build":
                threading.Thread(target=build_app, args=(chat_guid, who, question, dry, j["mark"], j.get("edit")), daemon=True).start()
            else:
                threading.Thread(target=fn, args=(chat_guid, who, question, dry, j["mark"]), daemon=True).start()
            return True
    app = recent_app(chat_guid)
    # "make a new game…" is a new build; "add a timer" / "make it harder" changes the last one
    new_build = BUILD_ASK.match(question) and re.search(r"\b(?:a|an|new|another)\s+(?:\w+\s+)?" + BUILD_WORDS + r"\b", question, re.I)
    if app and EDIT_ASK.match(question) and not new_build:
        working = last_job(chat_guid)
        if working and working["status"] == "working" and working["kind"] in ("game", "tool"):
            send(chat_guid, tag + f"hold on, I'm still {working['stage']} 🔨 ask me again when it's done!", dry)
            return True
        threading.Thread(target=build_app, args=(chat_guid, who, question, dry, mark, app), daemon=True).start()
        return True
    return False


# ---------------------------------------------------------------- music (ACE-Step 1.5)
MUSIC_API = _cfg.get("music_url", "http://127.0.0.1:8001")
MUSIC_ENGINE = os.path.join(HERE, "music-engine")
MUSIC_WORDS = r"(?:song|songs|music|beat|tune|jingle|anthem|rap|track|melody|chant|lullaby|ballad|theme song)"
MUSIC_VERB = re.compile(r"^(?:please\s+|can you\s+|could you\s+)?(?:make|create|write|compose|generate|produce|sing|play|drop|cook up)\b", re.I)
MUSIC_NOUN = re.compile(r"\b" + MUSIC_WORDS + r"\b", re.I)
_music_lock = threading.Lock()   # one song at a time (it uses a lot of memory)


def wants_music(q):
    """'make a song about pizza', 'sing about my dog', 'song about soccer' -> True.
    'make a music quiz game' -> False (that's a game)."""
    if re.match(r"^(?:a\s+|an\s+)?" + MUSIC_WORDS + r"\b", q, re.I):
        return True
    if not MUSIC_VERB.match(q):
        return False
    if re.match(r"^(?:please\s+)?sing\b", q, re.I):
        return True
    mn, bw = MUSIC_NOUN.search(q), re.search(r"\b" + BUILD_WORDS + r"\b", q, re.I)
    if not mn:
        return False
    if bw and mn.start() < bw.start():
        between = q[mn.end():bw.start()]
        # "music quiz game" / "song guessing app": the music word just describes the game
        if not re.search(r"\b(?:about|for|of|that|where|with|like|called)\b", between, re.I) and len(between.split()) <= 2:
            return False
    return not bw or mn.start() < bw.start()


def start_music_engine():
    try:
        urllib.request.urlopen(f"{MUSIC_API}/health", timeout=3)
        return True
    except Exception:
        pass
    sh = os.path.join(MUSIC_ENGINE, "start-music.sh")
    if not os.path.exists(sh):
        return False
    log = open(os.path.join(MUSIC_ENGINE, "music.log"), "a")
    subprocess.Popen(["/bin/bash", sh], stdout=log, stderr=log, start_new_session=True)
    print("   🎵 started music engine", flush=True)
    return True


def _post(url, data, timeout=30):
    req = urllib.request.Request(url, data=json.dumps(data).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


SONG_SYSTEM = """You write songs for a music AI. Given a request, reply with ONLY JSON like:
{"title": "short song title", "style": "genre, mood, instruments, tempo, vocal type (comma separated tags)", "lyrics": "[Verse]\\n...\\n[Chorus]\\n...\\n[Verse]\\n...\\n[Chorus]\\n..."}
Rules: lyrics are fun, clean and kid-friendly (no swearing, nothing mean about real people), rhyme, and fit the requested length
(about 4 short lines per section; a 30-second song needs only one verse and one chorus). If they ask for an instrumental or a beat,
make lyrics "[Instrumental]". Write in English unless they ask for another language."""


def make_song(chat_guid, who, request, dry, mark=BOT_MARK):
    tag = f"{mark}: " if who == OWNER else f"{mark} → {who}: "
    if NOT_FOR_KIDS.search(request):
        send(chat_guid, tag + "I don't make songs about that 🙅 try something else!", dry)
        return
    secs = 60
    m = re.search(r"(\d+)\s*(?:-|\s)?(sec|second|s\b|min|minute)", request, re.I)
    if m:
        secs = int(m.group(1)) * (60 if m.group(2).lower().startswith("m") else 1)
    secs = max(15, min(secs, 180))
    if not start_music_engine():
        send(chat_guid, tag + "my music studio isn't installed 😵", dry)
        return
    job = job_start(chat_guid, "song", request, who, mark)
    job["stage"] = "writing the lyrics"
    send(chat_guid, tag + f"🎵 writing a {secs}-second song… I'll send it in a few minutes (ask me \"is it done?\" anytime)", dry)
    try:
        ask = request + (" (Ray Stinger the soccer AI is making this: make it a hype soccer/stadium vibe if it fits.)" if mark == RAY_MARK else "")
        raw = ollama([{"role": "system", "content": SONG_SYSTEM}, {"role": "user", "content": f"{ask}\nLength: {secs} seconds."}],
                     temperature=0.8, tokens=800)
        j = re.search(r"\{.*\}", raw, re.S)
        try:
            song = json.loads(j.group(0)) if j else {}
        except ValueError:
            song = {}
        title = str(song.get("title") or request[:40]).strip()
        job["title"], job["stage"] = f'"{title}"', "waiting for the music studio"
        style = str(song.get("style") or request)
        lyrics = str(song.get("lyrics") or "[Instrumental]")
        with _music_lock:
            for _ in range(60):                      # engine may still be starting
                try:
                    urllib.request.urlopen(f"{MUSIC_API}/health", timeout=3)
                    break
                except Exception:
                    time.sleep(5)
            task = _post(f"{MUSIC_API}/release_task", {"prompt": style, "lyrics": lyrics, "audio_duration": secs,
                                                       "thinking": True, "batch_size": 1, "audio_format": "wav"})["data"]["task_id"]
            t0, res = time.time(), None
            while time.time() - t0 < 1500:
                time.sleep(5)
                r = _post(f"{MUSIC_API}/query_result", {"task_id_list": [task]})["data"][0]
                try:
                    info = json.loads(r["result"])[0] if isinstance(r.get("result"), str) else {}
                    pct = info.get("progress") or 0
                    job["stage"] = (f"singing it ({int(pct * 100)}%)" if pct else
                                    "waiting in line" if info.get("stage") == "queued" else "singing it")
                except Exception:
                    pass
                if r.get("status") == 1:
                    res = json.loads(r["result"])[0] if isinstance(r["result"], str) else r["result"][0]
                    break
                if r.get("status") == 2:
                    raise RuntimeError(str(r.get("result") or r.get("error") or "music engine failed")[:200])
            if not res:
                raise RuntimeError("the song took too long")
        if not res.get("file"):
            raise RuntimeError("the music engine finished but didn't save the song")
        url = res["file"] if res["file"].startswith("http") else MUSIC_API + res["file"]
        folder = os.path.join(OUT_DIR, "music")
        os.makedirs(folder, exist_ok=True)
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40] or "song"
        base = os.path.join(folder, f"{time.strftime('%Y%m%d-%H%M%S')}-{slug}")
        with urllib.request.urlopen(url, timeout=120) as r, open(base + ".wav", "wb") as f:
            f.write(r.read())
        # WAV is huge; macOS's built-in afconvert makes a small M4A that plays in iMessage and browsers
        path = base + ".m4a"
        if subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", "-b", "192000", base + ".wav", path],
                          capture_output=True).returncode == 0:
            os.remove(base + ".wav")
        else:
            path = base + ".wav"
        print(f"   🎵 made {path} in {time.time()-t0:.0f}s", flush=True)
        first = "\n".join(l for l in lyrics.splitlines() if l.strip() and not l.startswith("["))[:200]
        send(chat_guid, tag + f"🎵 {title}\n({style[:80]})" + (f"\n\n{first}…" if first else "")
             + (f"\n\n🎧 also on the songs page: {SITE_URL}#songs" if not dry else ""), dry)
        send_file(chat_guid, path, dry)
        job_done(job)
        if not dry:
            upload_later("song", path, title, "ray" if mark == RAY_MARK else "henny", request,
                         {"style": style[:150], "lyrics": lyrics[:3000], "seconds": secs})
    except Exception as e:
        print(f"   ! music error: {e}", flush=True)
        job_fail(job, str(e))
        send(chat_guid, tag + f"couldn't make that song 😵 {e}", dry)


# ---------------------------------------------------------------- /models
def installed_models(host=None):
    with urllib.request.urlopen(f"{host or OLLAMA}/api/tags", timeout=10) as r:
        ms = json.load(r)["models"]
    return sorted((m["name"], m.get("size", 0)) for m in ms)


def models_command(arg):
    """'/models' lists models, '/models 3' or '/models gemma3:1b' switches."""
    global MODEL
    try:
        ms = installed_models()
    except Exception as e:
        return f"couldn't reach Ollama 😵 ({e})"
    names = [n for n, _ in ms]
    if not arg:
        lines = [f"{i}. {n} ({sz/1e9:.1f} GB){'  ← using' if n == MODEL else ''}" for i, (n, sz) in enumerate(ms, 1)]
        return "my brains 🧠\n" + "\n".join(lines) + "\n\nswitch with /models <number or name>"
    pick = None
    if arg.isdigit() and 1 <= int(arg) <= len(names):
        pick = names[int(arg) - 1]
    else:
        a = arg.lower()
        pick = next((n for n in names if n.lower() == a), None) or \
            next((n for n in names if n.lower() == a + ":latest"), None) or \
            next((n for n in names if n.lower().startswith(a)), None) or \
            next((n for n in names if a in n.lower()), None)
    if not pick:
        return f"I don't have a model called \"{arg}\". Send /models to see the list."
    MODEL = pick
    try:                                       # remember the choice for next time
        path = os.path.join(HERE, "settings.json")
        cfg = json.load(open(path)) if os.path.exists(path) else {}
        cfg["model"] = pick
        json.dump(cfg, open(path, "w"), indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"   (couldn't save model choice: {e})", flush=True)
    print(f"   🔁 model → {pick}", flush=True)
    return f"switched my brain to {pick} 🔁"


# ---------------------------------------------------------------- main loop
def handle(db, row, dry):
    rowid, _, _, from_me, sender, chat_guid, chat_rowid, chat_name = row
    text = row_text(row)
    if not text or text.startswith(ALL_MARKS):
        return
    m = re.match(r"^/imagemodels?\b\s*(.*)$", text, re.I | re.S)
    if m:
        if from_me:
            print(f"→ {OWNER}: {text}", flush=True)
            send(chat_guid, PREFIX + imagemodels_command(chat_guid, m.group(1).strip(), dry), dry)
        return
    m = re.match(r"^/models?\b\s*(.*)$", text, re.I | re.S)
    if m:
        if from_me:                              # only Henry can switch models
            print(f"→ {OWNER}: {text}", flush=True)
            send(chat_guid, PREFIX + models_command(m.group(1).strip()), dry)
        return
    ray = False
    ryan = None
    m = re.match(r"^/(image|draw|code|game|tool|app|build|song|music)\b\s*(.*)$", text, re.I | re.S)
    if m:
        c = m.group(1).lower()
        question = ("make a song " if c in ("song", "music") else "code " if c == "code" else "draw " if c in ("image", "draw") else
                    "make a game " if c == "game" else "make a tool ") + m.group(2)
    else:
        ryan = wake_ryan(text)
        question = None if ryan is not None else wake_ray(text)
        ray = question is not None
        if ryan is None and not ray:
            question = wake(text)
    if ryan is not None:
        question = ryan
    if question is None:
        return
    # you can use it anywhere; other people only in the open group chats
    if not from_me and not EVERYONE and chat_name.strip().lower() not in OPEN_GROUPS:
        return
    who = OWNER if from_me else (sender or "Someone")
    print(f"→ {who} in {chat_name or chat_guid}: {text}", flush=True)
    tag = PREFIX if from_me else f"{BOT_MARK} → {who}: "   # others see their number/email
    if ryan is not None:
        ryan_tag = RYAN_PREFIX if from_me else f"{RYAN_MARK} → {who}: "
        try:
            reply = ask_gemma(chat_history(db, chat_rowid, rowid, mark=RYAN_MARK), who, question or "(just said your name)",
                              memory_prompt(chat_guid), system=RYAN_SYSTEM)
        except Exception as e:
            print(f"   ! Gemma error: {e}", flush=True)
            reply = "brb my roblox is lagging (Ollama isn't answering) 😤"
        print(f"🎮 {reply}", flush=True)
        send(chat_guid, ryan_tag + reply, dry)
        return
    if ray:
        ray_tag = RAY_PREFIX if from_me else f"{RAY_MARK} → {who}: "
        # Ray can draw and code too, answering as Ray
        m = IMAGE_ASK.match(question)
        if m:
            prompt = re.sub(r"^(?:of|for)\s+", "", m.group(1).strip(), flags=re.I)
            threading.Thread(target=draw, args=(chat_guid, who, prompt, dry, RAY_MARK, soccerize(prompt)),
                             daemon=True).start()
            return
        if follow_up(chat_guid, who, question, dry, RAY_MARK, ray_tag):
            return
        if wants_music(question):
            threading.Thread(target=make_song, args=(chat_guid, who, question, dry, RAY_MARK), daemon=True).start()
            return
        m = BUILD_ASK.match(question)
        if m:
            threading.Thread(target=build_app, args=(chat_guid, who, m.group(1).strip(), dry, RAY_MARK), daemon=True).start()
            return
        m = CODE_ASK.match(question)
        if m:
            threading.Thread(target=make_code, args=(chat_guid, who, m.group(1).strip(), dry, RAY_MARK), daemon=True).start()
            return
        if question and not is_soccer(question):
            ray_asks_henny(db, chat_rowid, rowid, chat_guid, who, question, dry, ray_tag, tag)
            return
        try:
            reply = ask_gemma(chat_history(db, chat_rowid, rowid, mark=RAY_MARK), who, question,
                              memory_prompt(chat_guid), system=RAY_SYSTEM)
        except Exception as e:
            print(f"   ! Gemma error: {e}", flush=True)
            reply = "my boots are untied (Ollama isn't answering) 😵 try again in a bit"
        print(f"⚽ {reply}", flush=True)
        send(chat_guid, ray_tag + reply, dry)
        return

    # ---- pictures & code (background so chat keeps flowing)
    m = IMAGE_ASK.match(question)
    if m:
        prompt = re.sub(r"^(?:of|for)\s+", "", m.group(1).strip(), flags=re.I)
        threading.Thread(target=draw, args=(chat_guid, who, prompt, dry), daemon=True).start()
        return
    if follow_up(chat_guid, who, question, dry, BOT_MARK, tag):
        return
    if wants_music(question):
        threading.Thread(target=make_song, args=(chat_guid, who, question, dry), daemon=True).start()
        return
    m = BUILD_ASK.match(question)
    if m:
        threading.Thread(target=build_app, args=(chat_guid, who, m.group(1).strip(), dry), daemon=True).start()
        return
    m = CODE_ASK.match(question)
    if m:
        threading.Thread(target=make_code, args=(chat_guid, who, m.group(1).strip(), dry), daemon=True).start()
        return

    if question.lower() in ("help", "?"):
        send(chat_guid, HELP, dry)
        return
    q = question.lower().rstrip("?!. ")

    # ---- memory commands
    m = re.match(r"(?:please\s+)?remember(?:\s+that)?[\s:,]+(.+)", question, re.I | re.S)
    if m:
        fact = m.group(1).strip()
        if who != OWNER:
            fact = f"{who}: {fact}"
        add_facts(chat_guid, [fact])
        print(f"   🧠 remembered: {fact}", flush=True)
        send(chat_guid, tag + "got it, I'll remember that 🧠", dry)
        return
    m = re.match(r"forget(?:\s+about)?[\s:,]+(.+)", question, re.I | re.S)
    if m:
        what = m.group(1).strip().rstrip("?!. ").lower()
        n = forget(chat_guid, what)
        msg = ("ok, my memory of this chat is wiped clean 🫧" if what in ("everything", "all", "it all", "all of it")
               else f"forgot {n} thing{'s' if n != 1 else ''} about \"{what}\" 🫧" if n else f"I didn't remember anything about \"{what}\"")
        send(chat_guid, tag + msg, dry)
        return
    if q in ("what do you remember", "what do you know", "memory", "memories", "what do you remember about us",
             "what do you know about us", "show memory"):
        facts, _ = chat_mem(chat_guid)
        msg = ("here's what I remember 🧠\n" + "\n".join(f"- {x}" for x in facts)) if facts \
            else "I don't remember anything about this chat yet. Tell me: henny remember <thing>"
        send(chat_guid, tag + msg, dry)
        return

    if q in ("summarize", "summary", "catch me up", "tldr"):
        question = "Summarize the recent conversation in this chat in a few short lines."

    try:
        reply = ask_gemma(chat_history(db, chat_rowid, rowid), who, question, memory_prompt(chat_guid))
        ok = True
    except Exception as e:                       # Ollama down, model missing, etc.
        print(f"   ! Gemma error: {e}")
        reply = "my brain (Ollama) isn't answering right now 😵 try again in a bit"
        ok = False
    print(f"← {reply}", flush=True)
    send(chat_guid, tag + reply, dry)
    if ok and question:
        log_exchange(chat_guid, who, question, reply)
        threading.Thread(target=learn, args=(chat_guid, who, question, reply), daemon=True).start()


def main():
    ap = argparse.ArgumentParser(description=f"{NAME} — iMessage bot powered by Gemma")
    ap.add_argument("--dry-run", action="store_true", help="print replies instead of sending them")
    ap.add_argument("--service", action="store_true", help=argparse.SUPPRESS)  # started by Henny AI.app
    ap.add_argument("--ask", metavar="TEXT", help="just ask Gemma once in the terminal and exit")
    args = ap.parse_args()

    if args.ask is not None:
        print(PREFIX + ask_gemma([], OWNER, args.ask))
        return

    try:
        db = open_db()
        last = db.execute("SELECT COALESCE(MAX(ROWID), 0) FROM message").fetchone()[0]
    except sqlite3.OperationalError as e:
        open(FDA_FLAG, "w").close()           # Henny AI.app sees this and helps you fix it
        sys.exit(f"Can't read {CHAT_DB} ({e}).\n"
                 "Turn on Full Disk Access for Henny AI (or Terminal, if you started it there):\n"
                 "System Settings → Privacy & Security → Full Disk Access.\n"
                 "Then choose Restart from the 🐔 menu.")

    if os.path.exists(FDA_FLAG):
        os.remove(FDA_FLAG)
    start_image_engine()
    threading.Thread(target=start_music_engine, daemon=True).start()
    print(f"🐔 {NAME} is listening on your Messages account (model: {MODEL}).")
    print(f"   You: '{TRIGGER}', 'henny', 'ai' work in any chat. Everyone: "
          + ("in every chat" if EVERYONE else f"only in {', '.join(OPEN_GROUPS)}") + ".\n", flush=True)
    while True:
        try:
            for row in new_messages(db, last):
                last = max(last, row[0])
                handle(db, row, args.dry_run)
        except sqlite3.OperationalError as e:      # db busy while Messages writes
            print(f"   (db busy: {e})")
        except KeyboardInterrupt:
            raise
        except Exception as e:
            print(f"   ! {e}")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n👋 {NAME} stopped.")
