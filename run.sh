#!/usr/bin/env bash
# Dubzo'ni ishga tushirish:  bash run.sh
# Termux'da avtomatik "yengil rejim" (LIGHT=1): bot, katalog, mini app, premium va bulut dublyaj ishlaydi;
# lokal dublyaj (Whisper/librosa) faqat to'liq Linux serverda ishlaydi.
set -e
cd "$(dirname "$0")"
PID_FILE=".dubzo.pid"
kill_tree() {
  local p="$1" c
  for c in $(pgrep -P "$p" 2>/dev/null || true); do
    kill_tree "$c"
  done
  kill "$p" 2>/dev/null || true
}
cleanup() {
  local c
  for c in $(pgrep -P $$ 2>/dev/null || true); do
    kill_tree "$c"
  done
  if [ -f "$PID_FILE" ] && [ "$(cat "$PID_FILE" 2>/dev/null || true)" = "$$" ]; then
    rm -f "$PID_FILE"
  fi
  echo
  echo "To'xtatildi."
  exit 0
}
trap cleanup INT TERM

IS_TERMUX=0
case "${PREFIX:-}" in *com.termux*) IS_TERMUX=1 ;; esac
HAS_GROQ=0
if [ -n "${GROQ_API_KEY:-}" ]; then
  HAS_GROQ=1
elif [ -f .env ] && grep -Eq '^[[:space:]]*GROQ_API_KEY[[:space:]]*=[[:space:]]*[^[:space:]#]+' .env; then
  HAS_GROQ=1
fi
if [ -z "${LIGHT:-}" ]; then
  if [ "$IS_TERMUX" = "1" ] || [ "$HAS_GROQ" = "1" ]; then
    LIGHT=1
  else
    LIGHT=0
  fi
fi

# Umumiy xotirada (sdcard) venv va SQLite ishlamaydi
case "$PWD" in
  /storage/*|/sdcard/*|/mnt/sdcard/*)
    echo "⚠️ Loyiha umumiy xotirada: $PWD"
    echo "Bu yerda venv (symlink) va baza ishlamaydi. Uy papkasiga ko'chiring:"
    echo "   cp -r \"$PWD\" ~/dubzo && cd ~/dubzo && bash run.sh"
    exit 1 ;;
esac

command -v python3 >/dev/null || { echo "❌ python3 topilmadi (Termux: pkg install python)"; exit 1; }
if ! command -v ffmpeg >/dev/null; then
  if [ "$LIGHT" = "1" ]; then
    echo "ℹ️ ffmpeg topilmadi — bulut dublyaj uchun kerak (Termux: pkg install ffmpeg)."
  else
    echo "❌ ffmpeg topilmadi. Linux: sudo apt install ffmpeg | Termux: pkg install ffmpeg"
    exit 1
  fi
fi

if [ "$IS_TERMUX" = "1" ] && ! command -v cloudflared >/dev/null; then
  echo "🌐 Mini App avto-tunnel uchun cloudflared o'rnatilmoqda..."
  pkg install -y cloudflared >/dev/null 2>&1 || true
fi

# .env FAYLI AVTOMATIK YARATILMAYDI. BOT_TOKEN muhitdan, .env (o'zingiz yaratgan bo'lsa) dan yoki shu yerda so'ralib olinadi.
# Qolgan kalitlar (GROQ/GEMINI/VOICELAB/GAPI/ELEVENLABS...) va sozlamalarni botga chatda berasiz: /importkeys, /setkey, /set.
if [ -z "$BOT_TOKEN" ] && ! { [ -f .env ] && grep -Eq '^[[:space:]]*BOT_TOKEN[[:space:]]*=[[:space:]]*[0-9]+:[A-Za-z0-9_-]+' .env; }; then
  if [ -t 0 ]; then
    printf "🤖 BOT_TOKEN (@BotFather) ni kiriting: "
    read -r BOT_TOKEN
    export BOT_TOKEN
  fi
  if [ -z "$BOT_TOKEN" ]; then
    echo "❌ BOT_TOKEN kerak: BOT_TOKEN=... bash run.sh  (yoki o'zingiz .env yarating)."
    exit 1
  fi
  printf "ℹ️  ADMIN_IDS ni bilmasangiz bo'sh qoldiring (birinchi /start bosgan odam emas — keyin /set bilan kiriting): "
  [ -z "$ADMIN_IDS" ] && read -r ADMIN_IDS && export ADMIN_IDS
fi

REQ="requirements.txt"
if [ "$LIGHT" = "1" ]; then
  REQ="requirements-light.txt"
  echo "☁️ Yengil/bulut rejim: og'ir ML kutubxonalarsiz (bulut dublyaj uchun GROQ_API_KEY kiriting)."
fi

if [ ! -d .venv ]; then
  if [ "$IS_TERMUX" = "1" ]; then
    python3 -m venv --system-site-packages .venv
  else
    python3 -m venv .venv
  fi
elif [ "$IS_TERMUX" = "1" ] && grep -q 'include-system-site-packages = false' .venv/pyvenv.cfg 2>/dev/null; then
  sed -i 's/include-system-site-packages = false/include-system-site-packages = true/' .venv/pyvenv.cfg
fi
# shellcheck disable=SC1091
source .venv/bin/activate
MARK=".venv/.installed_${REQ%.txt}"
if [ ! -f "$MARK" ] || [ "$REQ" -nt "$MARK" ]; then
  echo "📦 Kutubxonalar o'rnatilmoqda ($REQ)..."
  pip install -q --upgrade pip
  pip install -q -r "$REQ"
  touch "$MARK"
fi

# Avvalgi nusxa ishlayotgan bo'lsa (port band bo'lmasligi uchun) to'xtatamiz
if [ -f "$PID_FILE" ]; then
  OLD_PID=$(cat "$PID_FILE" 2>/dev/null || true)
  if [ -n "$OLD_PID" ] && [ "$OLD_PID" != "$$" ] && kill -0 "$OLD_PID" 2>/dev/null; then
    echo "♻️ Avvalgi Dubzo jarayoni (PID $OLD_PID) to'xtatilmoqda..."
    kill_tree "$OLD_PID"
    for _ in 1 2 3 4 5; do
      kill -0 "$OLD_PID" 2>/dev/null || break
      sleep 1
    done
  fi
fi
echo "$$" > "$PID_FILE"

# Xato bilan to'xtasa 5 soniyadan keyin avtomatik qayta ishga tushadi
while true; do
  python main.py || true
  echo "⚠️ Bot to'xtadi. 5 soniyadan keyin qayta ishga tushadi (Ctrl+C — chiqish)"
  sleep 5
done
