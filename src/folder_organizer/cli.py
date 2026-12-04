import argparse
import json
import os
import shutil
import sys
import tempfile
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

from . import __version__


CATEGORIES = {
    "Images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff"},
    "Videos": {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v"},
    "Audio": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a"},
    "Docs": {".pdf", ".txt", ".doc", ".docx", ".md", ".rtf", ".odt"},
    "Sheets": {".csv", ".xls", ".xlsx", ".ods"},
    "Slides": {".ppt", ".pptx", ".odp"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "Code": {".py", ".js", ".ts", ".html", ".css", ".json", ".xml", ".yml", ".yaml"},
}


def load_categories_from_json(config_path: Path) -> dict[str, set[str]]:
    """
    Load categories from a JSON file.

    Expected JSON format:
    {
      "Images": [".png", ".jpg"],
      "Docs": [".pdf", ".txt"]
    }
    """
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    data = json.loads(config_path.read_text(encoding="utf-8"))

    if not isinstance(data, dict):
        raise ValueError("Config JSON must be an object/dictionary at the top level.")

    categories: dict[str, set[str]] = {}
    for category, exts in data.items():
        if not isinstance(category, str) or not category.strip():
            raise ValueError("Category names in config must be non-empty strings.")

        label = category.strip()
        if (label.startswith(".") or label.casefold() == "other"
                or any(c in label for c in '<>:"/\\|?*')
                or any(not c.isprintable() for c in label)
                or label.endswith(".") or PureWindowsPath(label).is_reserved()):
            raise ValueError(f"Invalid category folder name: {label!r}")
        if any(label.casefold() == key.casefold() for key in categories):
            raise ValueError(f"Duplicate category folder name: {label!r}")
        if not isinstance(exts, list):
            raise ValueError(f"Extensions for '{category}' must be a list.")

        clean_exts = set()
        for ext in exts:
            if not isinstance(ext, str) or not ext.strip():
                raise ValueError(f"Invalid extension value in '{category}': {ext!r}")
            e = ext.strip().lower()
            if not e.startswith("."):
                e = "." + e
            clean_exts.add(e)

        categories[label] = clean_exts

    return categories



def pick_category(ext: str, categories: dict[str, set[str]]) -> str:
    ext = ext.lower()
    for category, exts in categories.items():
        if ext in exts:
            return category
    return "Other"



def unique_destination(dest: Path, reserved: set[str] | None = None) -> Path:
    """Choose a free filename, considering earlier moves in this plan."""
    candidate, n = dest, 2
    while path_present(candidate) or (reserved is not None and str(candidate).casefold() in reserved):
        candidate = dest.with_name(f"{dest.stem} ({n}){dest.suffix}")
        n += 1
    if reserved is not None:
        reserved.add(str(candidate).casefold())
    return candidate


def is_inside_category_folder(item: Path, root: Path, category_names: set[str]) -> bool:
    """True if item is already under a top-level category folder inside root."""
    try:
        rel_parts = item.relative_to(root).parts
    except ValueError:
        return False

    if not rel_parts:
        return False

    return rel_parts[0] in category_names



HISTORY = ".folder-organizer"
LEGACY_LOG = "organize_log.txt"


def path_present(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def scan_files(root: Path, recursive: bool, categories: set[str]):
    def raise_error(error):
        raise error

    for directory, dirs, names in os.walk(root, onerror=raise_error):
        parent = Path(directory)
        dirs[:] = sorted(
            name for name in dirs
            if recursive and not name.startswith(".")
            and not (parent == root and name.casefold() in categories)
            and not (parent / name).is_symlink()
        )
        for name in sorted(names):
            source = parent / name
            if not name.startswith(".") and not source.is_symlink() and source.is_file():
                yield source


def safe_path(root: Path, path: Path) -> bool:
    if not path.is_relative_to(root) or path == root:
        return False
    current = root
    for part in path.relative_to(root).parts:
        if part == "..":
            return False
        current = current / part
        if current.is_symlink():
            return False
    return True


def display(path: Path, root: Path) -> str:
    # Escape control characters so filenames cannot add lines to the preview.
    return str(path.relative_to(root)).encode("unicode_escape").decode("ascii") if any(
        not char.isprintable() for char in str(path.relative_to(root))
    ) else str(path.relative_to(root))


def move_plan(root: Path, recursive: bool, categories, excluded):
    reserved = set()
    names = {name.casefold() for name in categories} | {"other"}
    for source in scan_files(root, recursive, names):
        if source in excluded:
            continue
        category = pick_category(source.suffix, categories)
        target = root / category
        if category == "Other":
            target /= source.suffix.lower().lstrip(".") or "no_extension"
        if not safe_path(root, target):
            raise ValueError(f"Destination is not a regular folder inside the selected folder: {target}")
        for parent in (target, *target.parents):
            if parent == root:
                break
            if parent.exists() and not parent.is_dir():
                raise ValueError(f"Destination folder is blocked by a file: {parent}")
        dest = unique_destination(target / source.name, reserved)
        yield source, dest


def fingerprint(path: Path) -> list[int]:
    info = path.stat()
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def write_event(handle, event):
    handle.write(json.dumps(event) + "\n")
    handle.flush()
    os.fsync(handle.fileno())


def organize(folder: Path, dry_run: bool, recursive: bool, categories,
             config_path: Path | None = None) -> int:
    if not folder.is_dir():
        raise ValueError(f"Not a directory: {folder}")

    excluded = {folder / LEGACY_LOG, Path(__file__).resolve(), config_path}
    plan = list(move_plan(folder, recursive, categories, excluded))
    if not plan:
        print("Nothing to organize.")
        return 0
    print(f"{'Preview' if dry_run else 'Organizing'}: {folder}")
    if dry_run:
        for source, dest in plan:
            print(f"  {display(source, folder)} -> {display(dest, folder)}")
        print(f"\n{len(plan)} file(s) would move. Nothing changed. Add --apply to move them.")
        return 0

    history = folder / HISTORY
    if not safe_path(folder, history):
        raise ValueError(f"Cannot use a symlink for undo history: {history}")
    history.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=history,
                                     prefix=f"{stamp}-", suffix=".jsonl", delete=False) as journal:
        print(f"Undo log: {journal.name}", flush=True)
        for source, dest in plan:
            if not safe_path(folder, source) or not safe_path(folder, dest) or path_present(dest):
                raise ValueError(f"Files changed since planning. Stopped before overwriting: {dest}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(dest))
            write_event(journal, {
                "source": str(source.relative_to(folder)),
                "destination": str(dest.relative_to(folder)),
                "fingerprint": fingerprint(dest),
            })
            print(f"  Moved: {display(source, folder)} -> {display(dest, folder)}")
    print(f"\nMoved {len(plan)} file(s). Run with --undo-latest to preview reversing this run.")
    return 0


def undo_moves(log_file: Path, dry_run: bool = True) -> int:
    if log_file.is_symlink():
        raise ValueError("Refusing to use a symlink as an undo log.")
    modern = log_file.suffix == ".jsonl" and log_file.parent.name == HISTORY
    root = log_file.parent.parent.resolve() if modern else log_file.parent.resolve()
    if not safe_path(root, log_file.absolute()):
        raise ValueError("Undo log must be in the folder it belongs to.")
    moves = []
    restored = set()
    for line in log_file.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        if modern:
            record = json.loads(line)
            if "restored" in record:
                restored.add(record["restored"])
                continue
            src, dst = root / record["source"], root / record["destination"]
            old_fingerprint = record["fingerprint"]
        else:
            a, b = line.split("\t", 1)
            src, dst = Path(a), Path(b)
            old_fingerprint = None
        if not safe_path(root, src) or not safe_path(root, dst):
            raise ValueError("Undo log contains a path outside the folder or through a symlink.")
        moves.append((src, dst, old_fingerprint))

    reserved = set()
    plan = []
    skipped = 0
    for src, dst, old_fingerprint in reversed(moves):
        if str(dst.relative_to(root)) in restored:
            continue
        if not dst.is_file() or (old_fingerprint is not None and fingerprint(dst) != old_fingerprint):
            print(f"  Skipped (missing or changed): {display(dst, root)}")
            skipped += 1
            continue
        plan.append((dst, unique_destination(src, reserved), old_fingerprint))
    if dry_run:
        for dest, original, _ in plan:
            print(f"  {display(dest, root)} -> {display(original, root)}")
        print(f"{len(plan)} file(s) would be restored; {skipped} skipped. Nothing changed.")
    elif plan:
        with log_file.open("a", encoding="utf-8") if modern else nullcontext() as journal:
            for dest, original, old_fingerprint in plan:
                if (not safe_path(root, original) or not safe_path(root, dest)
                        or path_present(original) or not dest.is_file()
                        or (old_fingerprint is not None and fingerprint(dest) != old_fingerprint)):
                    raise ValueError("Files changed since planning. Stopped the undo.")
                original.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(dest), str(original))
                if journal is not None:
                    write_event(journal, {"restored": str(dest.relative_to(root))})
                print(f"  Restored: {display(original, root)}")
        print(f"Restored {len(plan)} file(s); {skipped} skipped.")
    else:
        print("Nothing to restore.")
    return int(bool(skipped))


def parse_args():
    parser = argparse.ArgumentParser(
        description="Sort files into folders by type. Preview is the default.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=("Examples:\n"
                "  organize ~/Downloads                      Preview\n"
                "  organize ~/Downloads --apply              Move files\n"
                "  organize ~/Downloads --undo-latest        Preview undo\n"
                "  organize ~/Downloads --undo-latest --apply  Restore files"),
    )
    parser.add_argument("folder", nargs="?", default=".", metavar="FOLDER", help="folder to organize (default: current folder)")
    parser.add_argument("--config", metavar="JSON", help="use a custom category rules file")
    undo = parser.add_mutually_exclusive_group()
    undo.add_argument("--undo", metavar="LOG", help="undo the run recorded in a specific log")
    undo.add_argument("--undo-latest", action="store_true", help="undo the most recent run in FOLDER")
    parser.add_argument("--apply", action="store_true", help="make changes instead of previewing")
    parser.add_argument("--recursive", action="store_true", help="include subfolders, excluding hidden folders and symlinks")
    parser.add_argument("--version", action="version", version=f"folder-organizer {__version__}")
    args = parser.parse_args()
    if (args.undo or args.undo_latest) and (args.config or args.recursive):
        parser.error("--config and --recursive are only for organizing, not undo")
    return args


def main():
    args = parse_args()
    try:
        folder = Path(args.folder).expanduser().resolve()
        if args.undo:
            raw_log = Path(args.undo).expanduser().absolute()
            return undo_moves(raw_log.parent.resolve() / raw_log.name, dry_run=not args.apply)
        if args.undo_latest:
            history = folder / HISTORY
            if not safe_path(folder, history):
                raise ValueError("Refusing to use a symlink for undo history.")
            logs = sorted((p for p in history.glob("*.jsonl") if not p.is_symlink()
                           and p.is_file() and p.stat().st_size), reverse=True)
            if not logs and path_present(folder / LEGACY_LOG):
                logs = [folder / LEGACY_LOG]
            if not logs:
                raise ValueError(f"No undo history found in {folder}.")
            print(f"Undo log: {logs[0]}")
            return undo_moves(logs[0], dry_run=not args.apply)
        config = Path(args.config).expanduser().resolve() if args.config else None
        categories = load_categories_from_json(config) if config else CATEGORIES
        return organize(folder, not args.apply, args.recursive, categories, config)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
