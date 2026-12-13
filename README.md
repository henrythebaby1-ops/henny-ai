# 🐔 Henny AI

> **Setup:** copy `settings.example.json` to `settings.json` and fill in your name and group chats.

An iMessage AI (like olly.bot) that runs on **your own Messages account** and answers with **Gemma** in Ollama.

```
/hai what should we eat tonight
/hai summarize        ← catches you up on the chat
/hai help
```

## Who can use it
- **You:** in any chat, including group chats and DMs.
- **Everyone else:** only in the group chats listed under `open_group_chats` in `settings.json`.

Set `"everyone_everywhere": true` in `settings.json` to let anyone use Henny, Ray and Ryan Bot in every chat (`/models` and `/imagemodels` stay owner-only). To change which group chats are open to everyone, edit `settings.json`.

## Talking to Henny
Start a message with `/hai`, `henny` or `ai`, or just say "henny" anywhere in a message.
- `henny remember <thing>`: saves it for this chat.
- `henny what do you remember`: shows what it has saved for this chat.
- `henny forget <thing>` or `henny forget everything`: deletes saved facts.
- `henny draw <anything>` or `/image …`: makes a picture and sends it. It takes 1–2 minutes. Pictures are saved in `~/Pictures/Henny AI`.
- `henny make a game where…` or `henny build a tool that…` (also `/game …`, `/tool …`): builds a web game or tool, tests it for bugs, posts it on the **Henny Arcade** website (this repo's `docs/` folder) and texts the link. It takes a few minutes.
- `henny make a song about…` (also `/song …`, or "30 second" or "2 minute" in the request): Gemma writes the lyrics and ACE-Step 1.5 sings them. The MP3 is sent to the chat, and songs are saved in `~/Pictures/Henny AI/music`.
- `henny code <what it should do>`: writes the code and sends the file. Henny doesn't run it; you compile it yourself. Files are saved in `~/Pictures/Henny AI/code`.
- **Follow-ups:** `henny is it done?`, `where's the link`, `try again`, and changes to the last game like `make it harder`, `add a timer` or `it doesn't work when I tap`. Henny updates the same game page.
- `ryan bot <anything>` or `/ryan …`: **Ryan Bot 🎮** knows nothing, argues about everything and just wants to play Roblox. It uses `ryan bot`, not plain `ryan`, so talking to a real Ryan doesn't wake it.
- `ray <question>`, `/ray …`, or saying "ray stinger": asks **Ray Stinger ⚽**, a soccer-expert AI inspired by a friend. Ask Ray something that isn't soccer and he asks Henny in the chat. `ray draw …` and `ray code …` work too.
- `/imagemodels`: lists drawing models and switches between them. Only you can use this.
- `/models`: lists your AI models. `/models <number or name>` switches to one. Only you can use this.

When Henny answers someone else, its reply starts with that person's phone number or email, like `🐔 Henny AI → +15551234567:`.
Henny also picks up lasting facts on its own as people talk to it.
Memory is kept separately for each chat in `memory.json`, so nothing from one chat shows up in another.
Facts Henny always knows, like who made it and who your friends are, go in `settings.json` under `always_remember`.

## Turn it on (one time)
1. Double-click **Henny AI.app** in this folder. A 🐔 shows up in your menu bar (top right of the screen).
2. **Turn on Full Disk Access.** Go to System Settings → Privacy & Security → Full Disk Access and switch on **Henny AI**.
   If there's an old Henny AI entry in the list, remove it with **–** first, then add this app with **+**.
3. Click 🐔 → **Restart**.
4. Click **OK** when macOS asks whether Henny AI can control Messages.

After that, Henny AI starts by itself every time you log in. It restarts itself if it crashes, and it keeps the Mac from going to sleep when it's idle.
The 🐔 menu has **Open Log**, **Restart** and **Quit Henny AI**.

Leave the app inside this folder. It uses the files next to it. The app's source code is in `app-src/main.swift`.

## Running in Terminal (optional)
- `./start.sh` runs it in Terminal. Terminal needs Full Disk Access for this.
- `./start.sh --dry-run` prints replies instead of sending them.
- `./start.sh --ask "hi"` asks Gemma once, right in the terminal.

## Why it can't run "in the cloud"
iMessage only works on an Apple device signed in to your Apple ID. A normal cloud server can't send iMessages as you.
The only true 24/7 setups are:
- a Mac that stays on and plugged in (an old Mac or Mac mini works great), or
- a rented cloud Mac, which costs hundreds of dollars a month.

Either way, copy this folder to that Mac and open Henny AI.app.

## Drawing engine
Newer Ollama versions removed image generation, so Henny draws with its own copy of **Ollama 0.32.5** in `image-engine/`.
- It runs on port 11435, starts by itself with Henny, and keeps its models separately in `image-engine/models`.
- Your normal Ollama and chat models aren't touched.
- `/imagemodels 2` or `/imagemodels 3` downloads a bigger drawing model into the drawing engine.

## Henny Arcade website
It has three tabs: **🕹️ Games & Tools**, **🎨 Pictures** (every drawing) and **🎵 Songs** (every song, with a player and lyrics). Drawings and songs are uploaded automatically after they're sent to the chat.

**Play: https://henrythebaby1-ops.github.io/henny-ai/**

The website is the `docs/` folder of this repo, served by GitHub Pages.
- When Henny or Ray finishes a game or tool, it goes in `docs/apps/<name>.html` and gets listed in `docs/apps.json`.
- Henny commits and pushes only that folder. The game is playable about a minute later, and the link is texted to the chat.
- The site never shows phone numbers or emails, only which bot made each thing and what was asked for.
- To take something down, delete its file and its line in `docs/apps.json`, then commit and push.

## Music engine (ACE-Step 1.5)
`music-engine/ACE-Step-1.5` runs an API server on port 8001, started by `music-engine/start-music.sh`.
- Henny starts it automatically. It uses the 2B "turbo" music model with the small 0.6B helper model, sized for 16 GB of RAM.
- The models download on first use. Its log is `music-engine/music.log`.
