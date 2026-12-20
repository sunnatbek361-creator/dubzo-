"""Yorliqlash uchun shablon: videolardan nutq segmentlarini kesib wav klip + labels_template.csv yaratadi.
  python3 scripts/make_label_template.py out_dir video1.mp4 [video2.mp4 ...]
Siz: klipni tinglab, 'speaker' (bir odam = bir nom) va 'gender' (male|female|child) ustunlarini to'ldirasiz; keyin
  python3 scripts/calibrate_gender.py --labels out_dir/labels_template.csv --out model_dir
Yorliq faqat SIZ ishonchli bilgan ovozlarga qo'yilsin (bilmasangiz qatorni o'chiring)."""
import csv, os, subprocess, sys, wave
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np  # noqa: E402
import audiodiag  # noqa: E402


def main(out, vids):
    os.makedirs(out, exist_ok=True)
    rows = []
    for vi, v in enumerate(vids):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", v, "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, check=True).stdout
        pcm = np.frombuffer(raw[:len(raw) // 2 * 2], dtype="<i2")
        for k, (s, e) in enumerate(audiodiag.vad_segments(pcm.astype(np.float64) / 32768.0, 8000, min_len=1.5, max_len=8.0, gap=0.3)):
            wavp = os.path.join(out, f"v{vi}_s{k:03d}.wav")
            with wave.open(wavp, "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
                w.writeframes(pcm[int(s * 8000):int(e * 8000)].tobytes())
            rows.append({"wav": wavp, "start": 0.0, "end": round(e - s, 2), "speaker": "", "gender": "", "source": os.path.basename(v)})
    with open(os.path.join(out, "labels_template.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["wav", "start", "end", "speaker", "gender", "source"]); w.writeheader(); w.writerows(rows)
    print(f"{len(rows)} segment -> {out}/labels_template.csv (speaker/gender ustunlarini to'ldiring)")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
