#!/bin/bash
# Starts Henny AI. Makes sure Ollama + Gemma are ready first.
cd "$(dirname "$0")"
export PATH="/Library/Frameworks/Python.framework/Versions/Current/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
MODEL="$(python3 -c 'import json;print(json.load(open("settings.json")).get("model","gemma3:latest"))' 2>/dev/null || echo gemma3:latest)"
if ! curl -s http://localhost:11434/api/tags >/dev/null; then
  echo "Starting Ollama..."
  if [ -d /Applications/Ollama.app ]; then open -ga Ollama; else (ollama serve >/dev/null 2>&1 &); fi
  for i in $(seq 1 30); do curl -s http://localhost:11434/api/tags >/dev/null && break; sleep 1; done
fi
ollama list | grep -q "^$MODEL" || ollama pull "$MODEL"
# only one Henny at a time: stop any older copy first
for pid in $(pgrep -f "henny.py --service"); do [ "$pid" != "$$" ] && kill "$pid" 2>/dev/null; done
caffeinate -i -w $$ &          # keep the Mac from idle-sleeping while Henny runs
exec python3 -u henny.py "$@"
