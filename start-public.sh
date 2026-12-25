#!/bin/zsh
# Notebeam: runs the app + a public tunnel, keeps the Mac awake, and keeps the fixed link
# https://notebeam.github.io/ pointing at it. Started automatically at login (launchd).
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd "$(dirname "$0")"
LINK=~/projects/notebeam-link
source .venv/bin/activate
pkill -f "uvicorn server.app" 2>/dev/null; pkill -x cloudflared 2>/dev/null
caffeinate -ims -w $$ &

start_server() {
  pkill -f "uvicorn server.app" 2>/dev/null
  uvicorn server.app:app --host 127.0.0.1 --port 8765 >> logs-server.txt 2>&1 &
  for i in {1..30}; do curl -sf http://127.0.0.1:8765/api/health >/dev/null && return; sleep 1; done
}
start_tunnel() {
  pkill -x cloudflared 2>/dev/null
  : > logs-tunnel.txt
  cloudflared tunnel --no-autoupdate --metrics 127.0.0.1:20241 --url http://127.0.0.1:8765 > logs-tunnel.txt 2>&1 &
  URL=""
  for i in {1..60}; do
    # -a: the log can hold stray binary bytes, and plain grep then prints "Binary file ... matches"
    URL=$(grep -aoE "https://[a-z0-9-]+\.trycloudflare\.com" logs-tunnel.txt | head -1)
    [ -n "$URL" ] && break; sleep 1
  done
  for i in {1..40}; do curl -sf http://127.0.0.1:20241/ready >/dev/null && break; sleep 3; done
  echo "$URL" > public-url.txt
  [[ "$URL" =~ '^https://[a-z0-9-]+\.trycloudflare\.com$' ]] || URL=""
  if [ -n "$URL" ] && [ "$(cat $LINK/url.txt 2>/dev/null)" != "$URL" ]; then
    echo "$URL" > $LINK/url.txt
    (cd $LINK && git commit -qam "update link" && git push -q) && echo "$(date) link -> $URL" || echo "$(date) could not update link"
  fi
}

start_server; start_tunnel
echo "Notebeam is live at https://notebeam.github.io/ (now $URL)"
fails=0
while true; do
  sleep 60
  curl -sf -m 10 http://127.0.0.1:8765/api/health >/dev/null || { echo "$(date) restarting server"; start_server; }
  # cloudflared's own "connected to Cloudflare" check (public DNS on this Mac can lag for new links)
  if curl -sf -m 10 http://127.0.0.1:20241/ready >/dev/null; then fails=0; else fails=$((fails+1)); fi
  if [ $fails -ge 3 ]; then echo "$(date) restarting tunnel"; start_tunnel; fails=0; fi
done
