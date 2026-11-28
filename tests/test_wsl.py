from pathlib import Path

from highlights.web.logic import windows_para_wsl


def test_converte_caminho_do_windows_no_wsl(monkeypatch):
    monkeypatch.setattr(Path, "exists", lambda self: str(self) == "/mnt/c")
    assert windows_para_wsl(r"C:\Users\Ana\Videos\live 1.mp4") == "/mnt/c/Users/Ana/Videos/live 1.mp4"
    assert windows_para_wsl("/home/ana/live.mp4") == "/home/ana/live.mp4"



def test_caminho_do_windows_visto_pelo_linux(tmp_path, monkeypatch):
    from highlights.web import files
    target = tmp_path / "mnt" / "windows" / "Users" / "ana" / "Videos"
    target.mkdir(parents=True)
    monkeypatch.setattr(files.platform, "system", lambda: "Linux")
    monkeypatch.setattr(files, "Path", lambda p="": tmp_path / p.lstrip("/") if p in ("/mnt", "/media") else Path(p))
    assert files.windows_path_on_linux(r"C:\Users\ana\Videos") == str(target)
