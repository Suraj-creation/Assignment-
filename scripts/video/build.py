"""Turns a capture folder (see capture.js) into a HyperFrames composition and its soundtrack.

    python scripts/video/build.py <capture folder> <kokoro folder> <gsap.min.js> [music.mp3]

Voices are synthesised with Kokoro. Everything shown as said or saved by the app comes from
capture.json; only the excerpts noted below are shortened, and only in the audio.
"""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

RATE = 24000
FPS = 30
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

work, voices_dir, gsap = (Path(a).resolve() for a in sys.argv[1:4])
music = Path(sys.argv[4]).resolve() if len(sys.argv) > 4 else None
data = json.loads((work / "capture.json").read_text(encoding="utf-8"))
out = work / "composition"
(out / "assets").mkdir(parents=True, exist_ok=True)
(work / "audio").mkdir(exist_ok=True)

kokoro = Kokoro(str(voices_dir / "kokoro-v1.0.onnx"), str(voices_dir / "voices-v1.0.bin"))

NARRATOR = ("am_michael", "en-us", 1.2)
AGENT = {"en": ("af_heart", "en-us", 1.24), "hi": ("hf_alpha", "hi", 1.24)}
CUSTOMER = {
    "1": ("hm_omega", "hi", 1.05),
    "7": ("am_puck", "en-us", 1.05),
    "6": ("bf_emma", "en-gb", 1.05),
    "3": ("bf_isabella", "en-gb", 1.05),
    "4": ("af_nova", "en-us", 1.05),
    "5": ("af_bella", "en-us", 1.08),
    "8": ("bm_george", "en-gb", 1.05),
}
# Spoken form only: symbols and Latin names inside Hindi that a voice would mangle.
SPOKEN = {"₹299": "299 rupees", "Rajesh": "राजेश", "Ravi Kumar": "रवि कुमार"}

TRANSLATIONS = {
    "नमस्ते": "Hello Rajesh, this is the repair service. Your fridge visit is on Tuesday "
    "29 December, 4 to 6 PM. Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to change the time.",
    "माफ़": "Sorry, 7 is not one of the choices. (The menu is repeated.)",
    "धन्यवाद": "Thank you, your visit is confirmed. What is wrong with your fridge?",
    "फ्रिज से": "Water is leaking from the fridge.",
    "आपके पते": "Please tell us a well-known place near your address.",
    "हनुमान": "Near the Hanuman temple.",
    "क्या मंगलवार": "Is Tuesday 29 December, 4 to 6 PM still fine, or would you like another time?",
    "हाँ": "Yes, that time is fine.",
    "मंगलवार 29 दिसंबर, शाम 4 से 6 बजे का समय पक्का": "Tuesday 29 December, 4 to 6 PM is "
    "confirmed. Ravi Kumar will visit you. Goodbye.",
}


def translate(text: str) -> str:
    keys = [k for k in TRANSLATIONS if text.startswith(k)]
    return TRANSLATIONS[max(keys, key=len)] if keys else ""


def excerpt(line: str) -> str:
    """Long agent lines are heard in part (whole sentences); the whole line stays on screen."""
    if line.startswith("नमस्ते"):  # greeting and menu, without the date in between
        parts = [p for p in line.split("।") if p.strip()]
        return parts[0] + "।" + parts[-1] + "।"
    if line.startswith("मंगलवार"):
        return line[: line.find("।") + 1]
    line = line.replace(" If you see fire or smoke, leave the house and call 112.", "")
    if line.startswith(("माफ़", "I need an exact time", "Done, you are booked")) or "full" in line:
        cut = line.find("।" if line.startswith("माफ़") else ".")
        return line[: cut + 1]
    return line.replace(" What is the problem with your air conditioner?", "") if "₹" in line else line


def speak(text: str, voice: tuple) -> np.ndarray:
    for seen, said in SPOKEN.items():
        if voice[1] == "hi" or seen == "₹299":
            text = text.replace(seen, said)
    name = hashlib.sha1(f"{voice}{text}".encode()).hexdigest()[:16]
    path = work / "audio" / f"{name}.wav"
    if not path.exists():
        samples, rate = kokoro.create(text, voice=voice[0], lang=voice[1], speed=voice[2])
        assert rate == RATE
        sf.write(path, samples, RATE)
    return sf.read(path, dtype="float32")[0]


def tone(freqs: tuple, seconds: float, level: float = 0.16) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    wave = sum(np.sin(2 * np.pi * f * t) for f in freqs) / len(freqs)
    fade = np.clip(np.minimum(t, seconds - t) / 0.012, 0, 1)
    return (level * wave * fade).astype("float32")


def ring() -> np.ndarray:
    """Indian ringback: 400 Hz modulated at 25 Hz, two short bursts."""
    burst = tone((375, 425), 0.4, 0.2)
    return np.concatenate([burst, np.zeros(int(0.2 * RATE), "float32"), burst])


DTMF = {"1": (697, 1209), "3": (697, 1477), "7": (852, 1209)}


class Timeline:
    def __init__(self):
        self.t = 0.0
        self.scenes, self.events, self.sounds = [], [], []

    def add(self, k: str, at: float | None = None, **fields):
        self.events.append({"k": k, "t": round(self.t if at is None else at, 3), **fields})

    def sound(self, samples: np.ndarray, voice: bool = False, at: float | None = None):
        self.sounds.append((self.t if at is None else at, samples, voice))

    def line(self, who: str, text: str, voice: tuple, *, heard: str | None = None,
             gap: float = 0.2, **fields):  # fmt: skip
        samples = speak(heard or text, voice)
        seconds = len(samples) / RATE
        step = RATE // FPS
        env = [float(np.sqrt(np.mean(samples[i : i + step] ** 2))) for i in range(0, len(samples), step)]
        peak = max(env) or 1
        self.add("line", who=who, text=text, end=round(self.t + seconds + gap, 3),
                 env=[round(v / peak, 2) for v in env], **fields)  # fmt: skip
        self.sound(samples, voice=True)
        self.t += seconds + gap

    def narrate(self, text: str, **kw):
        self.line("narrator", text, NARRATOR, **kw)

    def scene(self, kind: str, **fields):
        if self.scenes:
            self.scenes[-1]["end"] = round(self.t, 3)
        self.scenes.append({"kind": kind, "start": round(self.t, 3), **fields})


tl = Timeline()


def asset(relative: str) -> str:
    """Copies a capture into the composition and returns its path there."""
    target = out / "assets" / Path(relative).name
    shutil.copyfile(work / relative, target)
    return f"assets/{target.name}"


# ---------------------------------------------------------------- opening
tl.scene("title")
tl.t += 0.4
tl.narrate("This agent calls every customer the day before, so technicians do not reach locked homes.")
tl.t += 0.2

tl.scene("flow")
tl.narrate("Three agents built on LangGraph: calling, detail with F A Q retrieval, and decision. "
           "Urgent or unclear cases go to a person.", gap=0.3)  # fmt: skip

# ---------------------------------------------------------------- the eight test cases
CALLS = {
    "1": ("Presses 7, and speaks Hindi", [0, 1, 2, 3, 4], []),
    "7": ("“How much will the repair cost?”", [1], [2, 3, 4]),
    "6": ("Reports a burning smell", [1], []),
    "3": ("Presses 1, then “I will not be home”", [1, 2], []),
    "4": ("“Come sometime after lunch, maybe”", [1, 2], [3, 4]),
    "5": ("Asks for a slot that is already full", [1, 2], [3, 4]),
    "8": ("“Do not call me again”", [0], []),
    "2": ("Does not answer", [], []),
}
OUTCOME_TONE = {"confirmed": "ok", "rescheduled": "ok", "urgent": "bad"}


def show(state: dict):
    tl.add("shot", phone=asset(state["phone"]), cell=asset(state["cell"]))


def save(responses: list, turn: int):
    if turn < len(responses):
        row = responses[turn]
        key = f"key {row['key_pressed']}" if row["key_pressed"] else row["kind"]
        tl.add("saved", turn=row["turn"], did=key, meaning=row["meaning"])


def outcome(call: dict):
    record = call["transcript"]
    tl.add("outcome", text=record["outcome"].replace("_", " "), reason=" ".join(d["reason"] for d in call["decisions"] if d["action"] != "call_again"),
           tone=OUTCOME_TONE.get(record["outcome"], "warn"))  # fmt: skip
    tl.add("json", text=json.dumps(record["extracted_json"], ensure_ascii=False, indent=1))
    if call["caseShot"]:
        tl.add("case", img=asset(call["caseShot"]))


for number, (title, voiced, skipped) in CALLS.items():
    call = data["calls"][number]
    states, visit, record = call["states"], call["visit"], call["transcript"]
    language = visit["language"]
    responses = record["responses"]
    hero = number == "1"
    tl.scene("call", number=number, title=title, customer=visit["customer"],
             appliance=visit["appliance"], slot=visit["slot"],
             language="Hindi" if language == "hi" else "English")  # fmt: skip

    show(states[0])
    if number == "2":
        for attempt, state in enumerate([s for s in states if s["label"] == "reply"]):
            tl.add("status", text=f"Ringing, try {attempt + 1} of 3")
            tl.sound(ring())
            tl.t += 1.15
            show(state)
            tl.add("saved", turn=1, did=f"attempt {attempt + 1}", meaning="no_answer")
            tl.t += 0.2
        tl.add("status", text="Not reached")
        outcome(call)
        tl.t += 2.6
        continue

    greeting = states[1]
    if hero:
        tl.add("status", text="Ringing…")
        tl.sound(ring())
        tl.t += 1.3
    tl.add("status", text="Connected", live=True)
    show(greeting)
    said = len(greeting["agent"])
    if hero:
        tl.line("agent", greeting["agent"][-1], AGENT[language],
                heard=excerpt(greeting["agent"][-1]), sub=translate(greeting["agent"][-1]))  # fmt: skip
    else:
        tl.t += 0.5

    step, ended_fast = 0, False
    ends_on_reply = not skipped and number != "3"
    for state in states[2:]:
        if state["label"] == "typing":
            if step in voiced:
                show(state)
                text = state["input"]
                tl.line("customer", text, CUSTOMER[number], sub=translate(text), gap=0.12)
            continue
        entry = state["input"]
        reply = state["agent"][-1] if len(state["agent"]) > said else None
        said = len(state["agent"])
        if step in skipped:
            if not ended_fast:
                tl.add("cap", text="Problem, landmark and time slot collected", end=round(tl.t + 1.6, 3))
                ended_fast = True
            show(state)
            save(responses, step)
            tl.t += 0.35
        elif step not in voiced:  # already pressed when the excerpt starts
            show(state)
            save(responses, step)
            tl.t += 0.15
        else:
            if entry.startswith("key:"):
                tl.add("key", key=entry[4:])
                tl.sound(tone(DTMF[entry[4:]], 0.28))
                tl.t += 0.55
            elif entry == "hangup":
                tl.add("status", text="Customer hung up")
                tl.sound(tone((440,), 0.25))
                tl.t += 0.6
            show(state)
            save(responses, step)
            if ends_on_reply and step == max(voiced):  # result stays up while the agent closes
                outcome(call)
            if reply:
                tl.line("agent", reply, AGENT["hi" if reply[0] > "ऀ" and reply[0] < "ॿ" else "en"],
                        heard=excerpt(reply), sub=translate(reply))  # fmt: skip
        step += 1

    tl.add("status", text="Call ended")
    if not ends_on_reply:
        outcome(call)
    tl.t += (0.7 if hero else 0.5) if ends_on_reply else 2.6

# ---------------------------------------------------------------- the whole day
day = data["day"]
tl.scene("day")


def camera(image: str, cx: float, cy: float, zoom: float, caption: str | None = None):
    tl.add("cam", img=asset(day[image]), cx=cx, cy=cy, z=zoom)
    if caption:
        tl.add("head", text=caption)


camera("ready", 720, 450, 1.0, "One click: all ten visits, called in parallel")
tl.narrate("Now the whole day: ten calls in parallel.")
camera("paused", 440, 500, 1.1, "Freed slots filled from the waiting list")
tl.narrate("Freed slots go to the waiting list.")
camera("decisions", 510, 560, 1.25, "A one-line reason for every choice")
tl.t += 1.7
camera("cases", 330, 500, 1.6, "Urgent and unclear cases wait for a person")
tl.narrate("Urgent and unclear visits wait for a person.")
camera("refused", 480, 640, 1.3, "No double booking: a taken slot is refused")
tl.narrate("A taken slot is refused.", gap=0.5)
camera("final", 440, 500, 1.1, "Staff decide, the schedule is final")
tl.narrate("Staff decide, and the schedule is final.", gap=0.5)

# ---------------------------------------------------------------- databases
schema = (ROOT / "repair_agent" / "schema.sql").read_text(encoding="utf-8")
start = schema.index("CREATE TABLE IF NOT EXISTS schedule") if "IF NOT EXISTS schedule" in schema \
    else schema.index("CREATE TABLE schedule")  # fmt: skip
table = schema[start : schema.index(");", start) + 2]
query = (ROOT / "queries" / "schedule_by_technician.sql").read_text(encoding="utf-8")
query = query[query.index("SELECT") :].strip()
rows = [[c.strip() for c in r.split("|")] for r in day["sql"].splitlines() if r.count("|") > 5]
result = "\n".join(f"{r[0]:<13}| {r[1]:<6}| {r[2]:<10}| {r[4]:<13}| {r[5]}" for r in rows)
saved = data["calls"]["6"]["transcript"]
document = json.dumps(
    {k: saved[k] for k in ("_id", "customer", "outcome", "extracted_json")}
    | {"transcript": saved["transcript"][-2:-1]},
    ensure_ascii=False, indent=1,
)  # fmt: skip

tl.scene("db", title="PostgreSQL: facts that must agree",
         left={"label": "schema.sql", "text": table},
         right={"label": "psql -f queries/schedule_by_technician.sql (columns trimmed)",
                "text": result, "below": query})  # fmt: skip
tl.narrate("Postgres holds visits, responses and the schedule, with no double booking.", gap=0.6)
mongo_query = "db.decision_logs.find({sent_to_human: true}), fields trimmed"
tl.scene("db", title="MongoDB: what was said, and why",
         left={"label": "one saved document: call_transcripts (fields trimmed)", "text": document},
         right={"label": mongo_query, "text": day["mongo"].strip()})  # fmt: skip
tl.narrate("Mongo holds transcripts and decision logs. This finds the human cases.", gap=0.6)

# ---------------------------------------------------------------- integration and close
tl.scene("integration")
tl.narrate("For a booking platform: signed webhooks and an outbox with retries. This part is design only.",
           gap=0.5)  # fmt: skip

table_rows = []
for line in (ROOT / "docs" / "TEST_RESULTS.md").read_text(encoding="utf-8").splitlines():
    cells = [c.strip() for c in line.strip("|").split("|")]
    if len(cells) > 6 and cells[0].isdigit():
        result = "second call not made" if cells[2] == "suppressed" else cells[2].replace("_", " ")
        table_rows.append([cells[0], cells[1], result, cells[-1]])
assert len(table_rows) == 8 and all(r[3] == "pass" for r in table_rows)
tl.scene("end", rows=table_rows)
tl.narrate("All eight test cases pass. Code and results are in the repository.")
tl.t += 2.2
tl.scenes[-1]["end"] = duration = round(tl.t, 2)

# ---------------------------------------------------------------- soundtrack
total = int(duration * RATE) + RATE
voice_track, other_track = np.zeros(total, "float32"), np.zeros(total, "float32")
for at, samples, is_voice in tl.sounds:
    begin = int(at * RATE)
    target = voice_track if is_voice else other_track
    target[begin : begin + len(samples)] += samples[: total - begin]
mix = voice_track + other_track
if music and music.exists():
    wav = work / "audio" / "music.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-stream_loop", "-1", "-i", str(music),
                    "-t", str(duration), "-ac", "1", "-ar", str(RATE), str(wav)], check=True)  # fmt: skip
    bed = sf.read(wav, dtype="float32")[0]
    bed = np.pad(bed, (0, total - len(bed)))[:total]
    # Duck the music while anyone speaks: a smoothed "someone is talking" curve.
    window = int(0.35 * RATE)
    talking = (np.abs(voice_track) > 0.01).astype("float32")
    smooth = np.convolve(talking, np.ones(window) / window, mode="same")
    gain = 0.11 - 0.085 * np.clip(smooth * 6, 0, 1)
    gain *= np.clip(np.arange(total) / (1.5 * RATE), 0, 1)
    gain *= np.clip((duration * RATE - np.arange(total)) / (2.5 * RATE), 0, 1)
    mix += bed * gain
mix = mix[: int(duration * RATE)]
sf.write(work / "soundtrack.wav", mix / max(1.0, float(np.abs(mix).max()) / 0.97), RATE)

# ---------------------------------------------------------------- composition
timeline = {"duration": duration, "scenes": tl.scenes, "events": tl.events,
            "music": bool(music and music.exists())}  # fmt: skip
page = (HERE / "composition.html").read_text(encoding="utf-8")
page = page.replace("__DURATION__", str(duration))
page = page.replace("__DATA__", json.dumps(timeline, ensure_ascii=False).replace("</", "<\\/"))
(out / "index.html").write_text(page, encoding="utf-8")
shutil.copyfile(gsap, out / "assets" / "gsap.min.js")
print(f"duration {duration:.1f}s, {len(tl.events)} events")
for scene in tl.scenes:
    print(f"  {scene['start']:6.1f}-{scene['end']:6.1f} {scene['kind']} {scene.get('number', '')}")
