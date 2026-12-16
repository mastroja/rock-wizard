"""python -m train.pick_ears <compare log> : which Blaze won run 17's head-to-head (plain = "old",
better ears = "new"), by the average of four test scores: notes at the right time, exact frets,
hammer-ons and sustains. Prints "mert" or "plain" on the last line."""
import sys
from pathlib import Path

ROWS = ["notes at the right time F1", "exact frets F1", "hammer-on F1", "sustain F1"]


def main():
    text = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace").splitlines()
    old, new = [], []
    for row in ROWS:
        line = next(ln for ln in text if ln.startswith(row))
        a, b = line[len(row):].split()[:2]
        old.append(float(a))
        new.append(float(b))
        print(f"{row:28s} plain {a}  better ears {b}")
    mo, mn = sum(old) / len(old), sum(new) / len(new)
    print(f"{'average of the four':28s} plain {mo:.3f}  better ears {mn:.3f}")
    print("mert" if mn > mo else "plain")


if __name__ == "__main__":
    main()
