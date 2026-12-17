"""Voice-over for Tech Snipe short videos: German text -> WAV via Gemini TTS.

Runs only by hand (.github/workflows/reel_voice.yml); one request per voice. TTS models have their own quota,
separate from the model that reads RAM listings (photo_check.py).
"""
import base64
import os
import sys
import time
import wave

import requests

BASE = "https://generativelanguage.googleapis.com/v1beta/models"
STYLE = ("Sprich wie ein junger deutscher Tech-YouTuber in einem kurzen Video: locker, lebendig, zuegig, natuerlich, "
         "nicht wie Werbung. Kurze Pause zwischen den Saetzen:\n\n")


def models(key):
    r = requests.get(BASE, headers={"x-goog-api-key": key}, params={"pageSize": 200}, timeout=30)
    r.raise_for_status()
    names = [m["name"].split("/")[-1] for m in r.json().get("models", [])]
    tts = [n for n in names if "tts" in n]
    return sorted(tts, key=lambda n: ("flash" not in n, "lite" in n, [-ord(c) for c in n]))   # flash first, newest first


def say(key, model, text, voice):
    body = {"contents": [{"parts": [{"text": STYLE + text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}
    r = requests.post(f"{BASE}/{model}:generateContent", headers={"x-goog-api-key": key}, json=body, timeout=120)
    if r.status_code != 200:
        print(model, voice, "HTTP", r.status_code, r.text[:200].replace(key, "***"))
        return None
    for p in (r.json().get("candidates") or [{}])[0].get("content", {}).get("parts", []):
        d = p.get("inlineData")
        if d:
            rate = int(d.get("mimeType", "").partition("rate=")[2].split(";")[0] or 24000)
            return rate, base64.b64decode(d["data"])
    print(model, voice, "no audio")
    return None


def main():
    key, text = os.environ["GEMINI_API_KEY"], os.environ["REEL_TEXT"].replace("|", "\n\n")
    names = models(key)
    print("tts models:", names)
    os.makedirs("out", exist_ok=True)
    done = 0
    for voice in os.environ.get("REEL_VOICES", "Puck").split(","):
        for m in names[:4]:
            got = say(key, m, text, voice.strip())
            if got:
                with wave.open(f"out/voice_{voice.strip()}.wav", "wb") as f:
                    f.setnchannels(1); f.setsampwidth(2); f.setframerate(got[0]); f.writeframes(got[1])
                print("ok", m, voice, round(len(got[1]) / 2 / got[0], 1), "s")
                done += 1
                break
            time.sleep(5)
    sys.exit(0 if done else 1)


if __name__ == "__main__":
    main()
