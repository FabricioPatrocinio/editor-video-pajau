"""Escolher a live sem copiar nada: o Pajau roda no seu PC, então abre ele mesmo a janela "Abrir arquivo"
do sistema e lê o vídeo onde ele está. Também lista os vídeos recentes da pasta do OBS."""
from __future__ import annotations

import configparser
import os
import platform
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".webm", ".flv"}
MIN_SIZE = 10 * 1024 * 1024  # menos que isso quase nunca é gravação
MADE_HERE = re.compile(r"video-final-\d{6}")  # vídeo que o próprio Pajau gerou: não é para editar de novo


def windows_path_on_linux(path: str) -> str:
    """No Linux com dual boot: "C:\\Users\\fabri\\Videos" vira "/mnt/windows/Users/fabri/Videos", se o disco estiver montado."""
    if platform.system() == "Windows" or len(path) < 3 or path[1] != ":":
        return path
    rest = path[3:].replace("\\", "/")
    for mount in sorted(Path("/mnt").glob("*")) + sorted(Path("/media").glob("*/*")):
        candidate = mount / rest
        if candidate.exists():
            return str(candidate)
    return path


def _obs_config_dirs() -> list[Path]:
    home = Path.home()
    dirs = [home / "AppData" / "Roaming" / "obs-studio", home / ".config" / "obs-studio",
            home / "Library" / "Application Support" / "obs-studio"]
    if os.getenv("APPDATA"):
        dirs.insert(0, Path(os.environ["APPDATA"]) / "obs-studio")
    # Dual boot: a configuração do OBS do Windows, vista pelo Linux.
    dirs += list(Path("/mnt").glob("*/Users/*/AppData/Roaming/obs-studio"))
    return [d for d in dirs if d.exists()]


def obs_folders() -> list[Path]:
    """Pastas onde o OBS grava, lidas dos perfis do OBS."""
    folders = []
    for config in _obs_config_dirs():
        for ini in config.glob("basic/profiles/*/basic.ini"):
            parser = configparser.ConfigParser(strict=False, interpolation=None)
            try:
                parser.read(ini, encoding="utf-8-sig")
            except (configparser.Error, UnicodeDecodeError):
                continue
            for section in ("SimpleOutput", "AdvOut"):
                for key in ("FilePath", "RecFilePath"):
                    value = parser.get(section, key, fallback="")
                    if value:
                        folders.append(Path(windows_path_on_linux(value.replace("\\\\", "\\"))))
    return folders


def video_folders() -> list[Path]:
    home = Path.home()
    folders = obs_folders() + [home / "Videos", home / "Vídeos", home / "Movies", home / "Downloads", home]
    folders += list(Path("/mnt").glob("*/Users/*/Videos"))
    seen, result = set(), []
    for folder in folders:
        try:
            key = folder.resolve()
        except OSError:
            continue
        if key not in seen and folder.is_dir():
            seen.add(key)
            result.append(folder)
    return result


def size_text(size: int) -> str:
    return f"{size / 1e9:.1f} GB".replace(".", ",") if size >= 1e9 else f"{size / 1e6:.0f} MB"


def recent_videos(limit: int = 6) -> list[dict]:
    """Os vídeos grandes mais novos das pastas do OBS e de vídeos (só olha o primeiro nível de cada pasta)."""
    found = {}
    for folder in video_folders():
        try:
            entries = list(folder.iterdir())
        except OSError:
            continue
        for path in entries:
            try:
                if path.suffix.lower() in VIDEO_EXTENSIONS and not MADE_HERE.match(path.name) and path.is_file() and path.stat().st_size >= MIN_SIZE:
                    found[path.resolve()] = path
            except OSError:
                continue
    videos = sorted(found.values(), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
    return [{"path": str(p), "name": p.name, "where": _where(p), "size": size_text(p.stat().st_size),
             "when": datetime.fromtimestamp(p.stat().st_mtime).strftime("%d/%m %H:%M")} for p in videos]


def _where(path: Path) -> str:
    """De onde vem o vídeo, em poucas palavras (ex.: "Windows · Videos", "Downloads")."""
    if str(path).startswith("/mnt/"):
        return f"no Windows · {path.parent.name}"
    return "pasta pessoal" if path.parent == Path.home() else path.parent.name


def can_choose() -> bool:
    """Dá para abrir a janela "Abrir arquivo"? No Linux depende do zenity ou do kdialog."""
    return platform.system() in ("Windows", "Darwin") or bool(shutil.which("zenity") or shutil.which("kdialog"))


def choose_file() -> str:
    """Abre a janela "Abrir arquivo" do sistema e devolve o caminho escolhido ("" se cancelar)."""
    start = next(iter(video_folders()), Path.home())
    system = platform.system()
    try:
        if system == "Windows":
            script = (
                "Add-Type -AssemblyName System.Windows.Forms;"
                "$owner = New-Object System.Windows.Forms.Form -Property @{TopMost=$true};"
                "$d = New-Object System.Windows.Forms.OpenFileDialog;"
                "$d.Title = 'Escolha a live';"
                "$d.Filter = 'Videos|*.mp4;*.mkv;*.mov;*.webm;*.flv|Todos os arquivos|*.*';"
                f"$d.InitialDirectory = '{start}';"
                "if ($d.ShowDialog($owner) -eq 'OK') { [Console]::Out.Write($d.FileName) }"
            )
            command = ["powershell", "-NoProfile", "-STA", "-Command", script]
        elif system == "Darwin":
            command = ["osascript", "-e", 'POSIX path of (choose file with prompt "Escolha a live")']
        elif shutil.which("zenity"):
            command = ["zenity", "--file-selection", "--title=Escolha a live", f"--filename={start}/",
                       "--file-filter=Vídeos | *.mp4 *.mkv *.mov *.webm *.flv *.MP4 *.MKV"]
        elif shutil.which("kdialog"):
            command = ["kdialog", "--getopenfilename", str(start), "*.mp4 *.mkv *.mov *.webm *.flv"]
        else:
            return ""
        run = subprocess.run(command, capture_output=True, text=True, timeout=600)
        return run.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""
