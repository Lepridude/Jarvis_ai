"""User installation from a trusted source checkout. Python 3.11–3.14."""

import argparse
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def shortcut(python):
    if sys.platform == "darwin":
        bundle = Path.home() / "Applications" / "Jarvis AI.app" / "Contents"
        (bundle / "MacOS").mkdir(parents=True, exist_ok=True)
        (bundle / "Info.plist").write_bytes(
            plistlib.dumps(
                {
                    "CFBundleExecutable": "Jarvis",
                    "CFBundleName": "Jarvis AI",
                    "CFBundleIdentifier": "io.github.lepridude.jarvis",
                    "CFBundlePackageType": "APPL",
                    "CFBundleVersion": "0.7.0",
                    "NSMicrophoneUsageDescription": "Для голосового чата с Джарвисом",
                    "NSLocationUsageDescription": "Для погоды по запросу пользователя",
                }
            )
        )
        launcher = bundle / "MacOS" / "Jarvis"
        launcher.write_text(
            f"#!/bin/sh\ncd {shlex.quote(str(ROOT))} || exit 1\nexec {shlex.quote(str(python))} -m jarvis --desktop\n"
        )
        launcher.chmod(0o755)
    elif sys.platform == "win32":
        from jarvis.platforms import powershell

        script = r"""
$ErrorActionPreference='Stop'
$link = Join-Path ([Environment]::GetFolderPath('Programs')) 'Jarvis AI.lnk'
$shortcut=(New-Object -ComObject WScript.Shell).CreateShortcut($link)
$shortcut.TargetPath=$env:JARVIS_EXE
$shortcut.WorkingDirectory=$env:JARVIS_ROOT
$shortcut.Arguments='-m jarvis --desktop'
$shortcut.Save()
"""
        subprocess.run(
            [powershell(), "-NoProfile", "-NonInteractive", "-Command", script],
            env={
                **os.environ,
                "JARVIS_ROOT": str(ROOT),
                "JARVIS_EXE": str(python.with_name("pythonw.exe")),
            },
            check=True,
        )
    else:
        subprocess.run(["sh", "install-menu.sh"], check=True)


def main():
    parser = argparse.ArgumentParser(description="Установка Jarvis AI")
    launch = parser.add_mutually_exclusive_group()
    launch.add_argument("--no-start", action="store_true")
    launch.add_argument(
        "--xcode", action="store_true", help="подготовить проект и открыть Xcode на Mac"
    )
    args = parser.parse_args()
    project = ROOT / "JarvisAI.xcodeproj"
    if args.xcode:
        if sys.platform != "darwin":
            parser.error("Для Xcode нужна macOS.")
        if not (project / "project.pbxproj").is_file():
            parser.error("В этой копии проекта нет JarvisAI.xcodeproj.")

    if not (3, 10) <= sys.version_info[:2] < (3, 15) or (
        sys.platform == "darwin" and sys.version_info[:2] < (3, 11)
    ):
        parser.error("Установите 64-разрядный Python 3.11–3.14.")
    os.chdir(ROOT)
    env = ROOT / ".venv"
    python = env / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if not python.is_file():
        venv.create(env, with_pip=True)
    subprocess.run(
        [str(python), "-m", "pip", "install", "-r", "requirements.txt"], check=True
    )
    subprocess.run([str(python), "-m", "jarvis.voice"], check=True)
    subprocess.run([str(python), "-m", "jarvis.speech"], check=True)
    if args.xcode:
        subprocess.run(["/usr/bin/open", "-a", "Xcode", str(project)], check=True)
        return
    shortcut(python)
    if sys.platform.startswith("linux") and not shutil.which("espeak-ng"):
        print("Для озвучки установите espeak-ng.")
    if not args.no_start:
        subprocess.run([str(python), "-m", "jarvis", "--desktop"], check=True)


if __name__ == "__main__":
    main()
