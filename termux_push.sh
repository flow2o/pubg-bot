#!/data/data/com.termux/files/usr/bin/bash
# Ishlatish:  bash termux_push.sh /sdcard/Download/pubg-bot-v6.zip ~/pubg-bot
# zip ichidagi yangi fayllarni GitHub repo papkasiga ko'chiradi, commit qiladi va push qiladi.
set -e
ZIP="${1:-/sdcard/Download/pubg-bot-v6.zip}"
REPO="${2:-$HOME/pubg-bot}"

[ -f "$ZIP" ] || { echo "Zip topilmadi: $ZIP"; exit 1; }
[ -d "$REPO/.git" ] || { echo "Git repo topilmadi: $REPO"; exit 1; }

TMP="$(mktemp -d)"
unzip -q -o "$ZIP" -d "$TMP"
SRC="$TMP/pubg-bot"
[ -d "$SRC" ] || SRC="$TMP"

# bot.db, .env, .session_key GitHub'ga chiqmasin
cp -r "$SRC"/. "$REPO"/
rm -rf "$TMP"
cd "$REPO"
rm -f bot.db.bak
git add -A
git reset -q bot.db .env .session_key 2>/dev/null || true
git status --short
git commit -m "Rangli tugmalar, ID mono, AI chat" || echo "O'zgarish yo'q"
git push
