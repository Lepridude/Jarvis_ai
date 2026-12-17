"""OpenUltron find_files adapted to Linux home folders. Names only."""

import os
import re
from pathlib import Path

_FOLDERS = (
    "Documents",
    "Downloads",
    "Desktop",
    "Pictures",
    "Music",
    "Videos",
    "Документы",
    "Загрузки",
    "Рабочий стол",
    "Изображения",
    "Музыка",
    "Видео",
)
_SKIP_DIRS = {"node_modules", "__pycache__", "venv"}
_SECRET_FILE = re.compile(
    r"(\.env$|\.pem$|\.key$|\.pfx$|\.p12$|\.kdbx$|id_rsa|id_ed25519|password|passwd|secret|"
    r"credential|wallet|seed|recovery|cloud-keys|token|парол|секрет|кошел[её]к|ключ)",
    re.IGNORECASE,
)


def find_files(name):
    words = [w for w in re.split(r"\W+", name.casefold()) if w]
    if not words:
        return []
    home = Path.home()
    hits = []
    scanned = 0
    for folder in _FOLDERS:
        root = home / folder
        if not root.is_dir() or root.is_symlink():
            continue
        for dirpath, dirs, files in os.walk(root):
            base = Path(dirpath)
            dirs[:] = [
                d
                for d in dirs
                if d not in _SKIP_DIRS
                and not d.startswith(".")
                and not _SECRET_FILE.search(d)
                and len(base.parts) - len(root.parts) < 4
            ]
            for f in files:
                scanned += 1
                low = f.casefold()
                if (
                    not f.startswith(".")
                    and not _SECRET_FILE.search(f)
                    and all(w in low for w in words)
                ):
                    p = base / f
                    try:
                        if not p.is_symlink() and p.is_file():
                            hits.append((p.stat().st_mtime, str(p.relative_to(home))))
                    except OSError:
                        pass
                if scanned >= 60000:
                    break
            if scanned >= 60000:
                break
        if scanned >= 60000:
            break
    return [p for _, p in sorted(hits, reverse=True)[:10]]
