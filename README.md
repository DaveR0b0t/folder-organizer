# folder-organizer

[![Tests](https://github.com/DaveR0b0t/folder-organizer/actions/workflows/tests.yml/badge.svg)](https://github.com/DaveR0b0t/folder-organizer/actions/workflows/tests.yml)

Folder Organizer sorts files by type from the command line. It previews changes by default and saves a separate undo log for each run.

It helps you organize folders such as Downloads, Desktop, or project directories by file type without moving anything until you explicitly apply the changes.

## Features

- Dry run by default
- Undo the latest run or pick an older run by log
- Optional recursive mode
- Custom rules through JSON config files
- Numbered filenames when names collide
- Installable CLI command: `organize`

## Installation

### Option 1: Install with pipx

```bash
pipx install git+https://github.com/DaveR0b0t/folder-organizer.git
```

### Option 2: Development install

```bash
git clone https://github.com/DaveR0b0t/folder-organizer.git
cd folder-organizer

python -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Quick Start

### Dry run

```bash
organize ~/Downloads
```

### Apply changes

```bash
organize ~/Downloads --apply
```

### Recursive organization

```bash
organize ~/Downloads --recursive
```

This still only previews. Add `--apply` after reviewing the list. Recursive mode skips hidden folders (including `.git` and `.venv`), symlinks, and top-level category folders. Use `organize --help` to see all options. On Windows PowerShell, use a Windows path such as `organize "$HOME\Downloads"`.

## Undo a Run

Each apply that moves files saves a separate log in the target folder's hidden `.folder-organizer/` directory and prints its path. Keep that folder if you want to undo later. Runs with nothing to move don't replace your history.

```bash
organize ~/Downloads --undo-latest            # Preview the latest run's undo
organize ~/Downloads --undo-latest --apply    # Restore the files
organize --undo "/path/to/a/saved/log.jsonl"  # Preview an older run
```

To restore an older run after previewing, add `--apply`. Older `organize_log.txt` logs still work with `--undo` when kept in their original target folder. Undo keeps both files if the original name is taken. For new logs, it skips files that are missing or have changed since they were moved. Undo does not remove empty folders and is not a substitute for backups.

## Custom Rules

You can define your own categories and file extensions in a JSON file.

Example:

```json
{
  "Images": [".png", ".jpg", ".jpeg"],
  "Docs": [".pdf", ".txt", ".md"],
  "Code": [".py", ".js", ".ts"]
}
```

Run with a custom config:

```bash
organize ~/Downloads --config rules.json
```

If a file does not match any category, it is placed into:

```text
Other/<extension>/
```

Files without an extension are placed into:

```text
Other/no_extension/
```

## Safety Notes

- Files are not moved unless `--apply` is used
- Dry run is the default behavior
- Undo logs are only written during apply mode
- Existing destinations get numbered alternatives; don't change the folder while a move is running

## Recommended Workflow

1. Run a dry run
2. Review the output
3. Apply changes if the result looks correct
4. Preview `--undo-latest` if you want to reverse the run

## Requirements

- Python 3.10+

## Running Tests

```bash
python -m unittest discover -s tests
```

## License

MIT License. See the LICENSE file for details.

## Author

DaveR0b0t

Built as a learning project and expanded into a reusable CLI tool.

