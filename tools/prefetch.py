"""Download the models that other projects host, so the first chart doesn't wait for them.
Run by the installer (installer/install.ps1); the app also downloads each one by itself the first
time it needs it, so a failure here only means a wait later.

    .venv/Scripts/python tools/prefetch.py main      speech model (Whisper turbo) and Demucs
    tools/sepenv/Scripts/python tools/prefetch.py sep   the BS-RoFormer SW stem separator"""
import logging
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main_models() -> None:
    import whisper  # openai-whisper
    print("Speech model (about 1.6 GB)...", flush=True)
    whisper._download(whisper._MODELS["turbo"], str(ROOT / "models" / "whisper"), False)
    from demucs.pretrained import get_model
    for name in ("htdemucs_ft", "htdemucs_6s"):
        print(f"Demucs {name}...", flush=True)
        get_model(name)


def sep_model() -> None:
    from audio_separator.separator import Separator
    from chc import sw_worker
    print("Stem separator (about 700 MB)...", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        s = Separator(model_file_dir=str(sw_worker.MODEL_DIR), output_dir=tmp, output_format="FLAC", log_level=logging.WARNING)
        s.load_model(model_filename=sw_worker.MODEL)


if __name__ == "__main__":
    {"main": main_models, "sep": sep_model}[sys.argv[1]]()
    print("done", flush=True)
