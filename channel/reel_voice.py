"""Voice-over for Tech Snipe short videos: German text -> WAV via Gemini TTS.

Runs only by hand (.github/workflows/reel_voice.yml); one request per voice. TTS models have their own quota,
separate from the model that reads RAM listings (photo_check.py).
"""
import base64
import io
import os
import sys
import time
import wave

import requests

BASE = "https://generativelanguage.googleapis.com/v1beta/models"
def models(key):
    r = requests.get(BASE, headers={"x-goog-api-key": key}, params={"pageSize": 200}, timeout=30)
    r.raise_for_status()
    names = [m["name"].split("/")[-1] for m in r.json().get("models", [])]
    tts = [n for n in names if "tts" in n]
    return sorted(tts, key=lambda n: ("flash" not in n, "lite" in n, [-ord(c) for c in n]))   # flash first, newest first


def say(key, model, text, voice):
    body = {"contents": [{"parts": [{"text": text}]}],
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
    key, text = os.environ["GEMINI_API_KEY"], os.environ["REEL_TEXT"]
    names = models(key)
    print("tts models:", names)
    os.makedirs("out", exist_ok=True)
    lines, bad = [x.strip() for x in text.split("|") if x.strip()], 0
    for voice in os.environ.get("REEL_VOICES", "Puck").split(","):
        voice = voice.strip()
        for i, line in enumerate(lines):          # one sentence per request: exact cut points for the video
            got = None
            for m in names[:4] * 2:
                got = say(key, m, line, voice)
                time.sleep(7)                     # free tier: a few requests per minute
                if got:
                    break
            if not got:
                bad += 1
                continue
            with wave.open(f"out/{voice}_{i}.wav", "wb") as f:
                f.setnchannels(1); f.setsampwidth(2); f.setframerate(got[0]); f.writeframes(got[1])
            print("ok", m, voice, i, round(len(got[1]) / 2 / got[0], 1), "s |", heard(key, got))
    sys.exit(1 if bad else 0)


def heard(key, got):
    """What a listener hears: the spoken text must match the sentence (the voice sometimes adds or reads extra words)."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(got[0]); f.writeframes(got[1])
    body = {"contents": [{"parts": [{"text": "Transkribiere wortgenau, nur den Text."},
                                    {"inlineData": {"mimeType": "audio/wav", "data": base64.b64encode(buf.getvalue()).decode()}}]}]}
    r = requests.post(f"{BASE}/{os.environ.get('REEL_CHECK_MODEL', 'gemini-flash-lite-latest')}:generateContent",
                      headers={"x-goog-api-key": key}, json=body, timeout=60)
    if r.status_code != 200:
        return f"(check HTTP {r.status_code})"
    return " ".join(x.get("text", "") for x in r.json()["candidates"][0].get("content", {}).get("parts", [])).strip()


if __name__ == "__main__":
    main()
