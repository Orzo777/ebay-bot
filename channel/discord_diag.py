"""19.12.2026: чому «опублікувати» (crosspost) у #deals-de дає 403. Лише читає: хто бот, де він, які права, повна відповідь
Discord на crosspost найсвіжішого поста (якщо пост уже розісланий — Discord відповість помилкою, нічого не зламається).
Запуск: workflow discord-diag (вручну). Токен — лише з секрету, у лог не друкується."""
import os

import requests

API = "https://discord.com/api/v10"
H = {"Authorization": f"Bot {os.environ['DISCORD_BOT_TOKEN']}"}


def get(path):
    r = requests.get(API + path, headers=H, timeout=15)
    print(f"GET {path.split('?')[0]} -> {r.status_code}")
    return r.json() if r.status_code == 200 else (print("   ", r.text[:300]) or None)


me = get("/users/@me") or {}
print("bot:", me.get("username"), me.get("id"), "bot" if me.get("bot") else "NOT A BOT ACCOUNT")
app = get("/oauth2/applications/@me") or {}
print("flags:", app.get("flags"))   # 1<<19 = message content intent (limited)
for g in get("/users/@me/guilds") or []:
    print("guild:", g["name"], g["id"], "perms:", g.get("permissions"))
    member = get(f"/guilds/{g['id']}/members/{me.get('id')}") or {}
    roles = {r["id"]: r for r in get(f"/guilds/{g['id']}/roles") or []}
    print("  roles:", [(roles.get(r, {}).get("name"), roles.get(r, {}).get("permissions")) for r in member.get("roles", [])])
    for c in get(f"/guilds/{g['id']}/channels") or []:
        if c.get("type") in (0, 5):
            for m in get(f"/channels/{c['id']}/messages?limit=4") or []:
                print(f"   [{c['name']}] {m['timestamp'][:16]} {m['author'].get('username')} webhook={bool(m.get('webhook_id'))} flags={m.get('flags')}")
        if c.get("name") in ("deals-de", "wunschliste"):
            print(f"  #{c['name']} type={c['type']} overwrites={[(o['id'], o['type'], o['allow'], o['deny']) for o in c.get('permission_overwrites', [])]}")
            if c["name"] == "deals-de":
                msgs = get(f"/channels/{c['id']}/messages?limit=3") or []
                for m in msgs:
                    print(f"   msg {m['id']} author={m['author'].get('username')} webhook={bool(m.get('webhook_id'))} flags={m.get('flags')}")
                if msgs:
                    r = requests.post(f"{API}/channels/{c['id']}/messages/{msgs[0]['id']}/crosspost", headers=H, timeout=15)
                    print("  crosspost ->", r.status_code, r.text[:300])
