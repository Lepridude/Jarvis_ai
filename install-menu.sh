#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 - <<'PY'
from pathlib import Path
import os

root=Path.cwd()
if any(ord(c)<32 for c in str(root)):
    raise SystemExit("Переместите проект в папку без управляющих символов в пути.")
folder=Path(os.environ.get("XDG_DATA_HOME") or Path.home()/".local/share")/"applications"
folder.mkdir(parents=True,exist_ok=True)
target=folder/"jarvis-ai.desktop"
path=str(root/"start.sh").replace("%","%%")
for char in ['\\','"','`','$']:
    path=path.replace(char,'\\'+char)
path=path.replace('\\','\\\\')
icon=str(root/"jarvis/static/mark.svg").replace('\\','\\\\')
target.write_text(f"""[Desktop Entry]
Type=Application
Name=Jarvis AI
Name[ru]=Джарвис
Comment=Локальный голосовой помощник
Exec="{path}"
Icon={icon}
Terminal=false
Categories=Utility;Accessibility;
""",encoding="utf-8")
print("Установлен ярлык",target)
PY
