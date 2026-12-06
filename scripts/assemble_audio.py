"""把 docs/vo/s*.wav 按章节时间轴拼成旁白，并铺一条低音量垫乐。

用法：python3 -B -m scripts.assemble_audio
产出：docs/vo/master.wav（纯旁白）、docs/vo/final.wav（旁白＋垫乐）
"""
import array
import json
import math
import wave
from pathlib import Path

SR = 44100
VO_DIR = Path("docs/vo")
GAP, VO_LEAD, CARD_DUR = 0.9, 0.45, 6.4


def read_wav(path):
    w = wave.open(str(path))
    assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (SR, 2, 2), path
    a = array.array("h")
    a.frombytes(w.readframes(w.getnframes()))
    w.close()
    return a


def main():
    tl = json.loads((VO_DIR / "timeline.json").read_text())
    total = tl["total"]
    n = int(total * SR) * 2
    master = array.array("h", bytes(n * 2))

    for item in tl["starts"]:
        seg = read_wav(VO_DIR / f"{item['name']}.wav")
        pos = int(item["at"] * SR) * 2
        master[pos:pos + len(seg)] = seg

    with wave.open(str(VO_DIR / "master.wav"), "wb") as out:
        out.setnchannels(2); out.setsampwidth(2); out.setframerate(SR)
        out.writeframes(master.tobytes())

    # music bed: loop with 0.8s crossfade, low level, fade in/out
    bed_src = read_wav(VO_DIR / "bed.wav")
    bed_len = len(bed_src) // 2
    xf = int(0.8 * SR)
    bed = array.array("h", bytes((len(master) + xf * 2) * 2))
    pos = 0
    while pos < len(bed):
        for i in range(min(bed_len * 2, len(bed) - pos)):
            si = i // 2
            gain = 1.0
            if si < xf and pos > 0:
                gain = si / xf
            src = bed_src[i % (bed_len * 2)]
            cur = bed[pos + i]
            bed[pos + i] = max(-32768, min(32767, cur + int(src * gain)))
        pos += bed_len * 2 - xf * 2

    GAIN = 0.085
    fade_in = int(1.8 * SR) * 2
    fade_out = int(5.0 * SR) * 2
    total_len = len(master)
    final = array.array("h", bytes(total_len * 2))
    for i in range(total_len):
        g = GAIN
        if i < fade_in:
            g *= i / fade_in
        if i > total_len - fade_out:
            g *= max(0.0, (total_len - i) / fade_out)
        v = master[i] + int(bed[i] * g)
        final[i] = max(-32768, min(32767, v))

    with wave.open(str(VO_DIR / "final.wav"), "wb") as out:
        out.setnchannels(2); out.setsampwidth(2); out.setframerate(SR)
        out.writeframes(final.tobytes())
    print("final.wav", round(total_len / 2 / SR, 2), "s")


if __name__ == "__main__":
    main()
