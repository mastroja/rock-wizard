"""The shelf: songs kept for training the models but taken out of the game.

A shelved song is its whole folder, moved to "shelved songs" next to the "songs" folder: no game
scans it there, Syncthing takes it off the Deck, and bringing it back moves it back unchanged.
Nothing is ever deleted."""
from pathlib import Path

from . import library, tidy

NAME = "shelved songs"


def dir_for(live: Path) -> Path:
    return library.backup_root(live).with_name(NAME)


def moved_path(folder: Path) -> Path | None:
    """Where a live song's folder is once shelved: <x>/songs/<live folder>/a -> <x>/shelved songs/a.
    None for a path that isn't inside a folder under "songs"."""
    parts = Path(folder).parts
    at = [i for i, part in enumerate(parts) if part.lower() == "songs"]
    if not at or len(parts) < at[-1] + 3:
        return None
    return Path(*parts[:at[-1]]) / NAME / Path(*parts[at[-1] + 2:])


def move(folders, src: Path, dst: Path) -> tuple[list[Path], list[str]]:
    """Move song folders from under src to the same place under dst. Returns (where they went,
    what couldn't move and why). A folder is renamed, so it moves whole or not at all."""
    src, dst = Path(src).resolve(), Path(dst)
    done, errors = [], []
    for folder in map(Path, folders):
        try:
            rel = folder.resolve().relative_to(src)
        except ValueError:
            errors.append(f"{folder.name}: it isn't in “{src.name}”")
            continue
        to = dst / rel
        if not folder.is_dir() or not tidy.is_song_folder(folder):
            errors.append(f"{folder.name}: not a song folder")
        elif to.exists():
            errors.append(f"{folder.name}: a folder with this name is already there")
        else:
            try:
                to.parent.mkdir(parents=True, exist_ok=True)
                folder.rename(to)
                done.append(to)
            except OSError:
                errors.append(f"{folder.name}: couldn't move it (close the game if it has the song open)")
    return done, errors
