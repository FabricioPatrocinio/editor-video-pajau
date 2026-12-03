"""Assistente de configuração (instalar.bat no Windows, `make setup` no Linux/Mac).

Pergunta qual IA usar, grava no .env e, se for a assinatura do Claude, instala e faz o login do Claude Code.
"""
from __future__ import annotations

import getpass
import os
import shutil
import subprocess
from pathlib import Path

ENV = Path(".env")
EXAMPLE = Path(".env.example")
WINDOWS = os.name == "nt"
ABRIR = "dois cliques no Pajau.bat" if WINDOWS else "make pajau"
DE_NOVO = "instalar.bat" if WINDOWS else "make setup"

OPCOES = {
    "1": ("Claude pela assinatura (Pro/Max)", {"PAJAU_USE_CLAUDE": "true", "PAJAU_CLAUDE_VIA": "assinatura"}),
    "2": ("Claude com créditos de API", {"PAJAU_USE_CLAUDE": "true", "PAJAU_CLAUDE_VIA": "api"}),
    "3": ("OpenAI com créditos de API", {"PAJAU_USE_CLAUDE": "false"}),
}


def gravar(valores: dict[str, str]) -> None:
    if not ENV.exists():
        ENV.write_text(EXAMPLE.read_text(encoding="utf-8") if EXAMPLE.exists() else "", encoding="utf-8")
    linhas = ENV.read_text(encoding="utf-8").splitlines()
    faltando = dict(valores)
    for i, linha in enumerate(linhas):
        chave = linha.split("=", 1)[0].strip()
        if chave in faltando and not linha.lstrip().startswith("#"):
            linhas[i] = f"{chave}={faltando.pop(chave)}"
    linhas += [f"{k}={v}" for k, v in faltando.items()]
    ENV.write_text("\n".join(linhas) + "\n", encoding="utf-8")


def ok(texto: str) -> None:
    print(f"  ✔ {texto}")


def falta(texto: str) -> None:
    print(f"  ✘ {texto}")


def sim(pergunta: str) -> bool:
    return (input(f"  {pergunta} [S/n]: ").strip().lower() or "s") in ("s", "sim", "y", "yes")


def checar_ffmpeg() -> bool:
    if shutil.which("ffmpeg"):
        ok("FFmpeg instalado")
        return True
    dica = {"nt": "rode o instalar.bat de novo", "posix": "Linux: sudo apt install ffmpeg | Mac: brew install ffmpeg"}
    falta(f"FFmpeg não encontrado ({dica.get(os.name, 'instale o FFmpeg')})")
    return False


def achar_claude() -> str | None:
    """O Claude Code recém-instalado fica em ~/.local/bin, que pode ainda não estar no PATH desta janela."""
    nome = "claude.exe" if WINDOWS else "claude"
    for caminho in (shutil.which("claude"), Path.home() / ".local" / "bin" / nome):
        if caminho and Path(caminho).exists():
            return str(caminho)
    return None


def instalar_claude() -> None:
    if WINDOWS:
        # No Windows, o Claude Code precisa do Git (ele usa o Git Bash por baixo).
        if not shutil.which("git"):
            subprocess.run(["winget", "install", "-e", "--id", "Git.Git", "--accept-source-agreements",
                            "--accept-package-agreements"])
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                        "irm https://claude.ai/install.ps1 | iex"])
    else:
        subprocess.run(["bash", "-c", "curl -fsSL https://claude.ai/install.sh | bash"])


def logado(claude: str) -> bool:
    try:
        teste = subprocess.run([claude, "-p", "responda só: ok"], capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return teste.returncode == 0


def checar_claude_code() -> bool:
    claude = achar_claude()
    if not claude:
        falta("Claude Code ainda não está instalado.")
        if not sim("Instalar agora?"):
            print("    Instale depois em https://claude.com/claude-code e rode o", DE_NOVO, "de novo.")
            return False
        instalar_claude()
        claude = achar_claude()
        if not claude:
            falta(f"Não deu para instalar o Claude Code. Feche esta janela e rode o {DE_NOVO} de novo.")
            return False
    if logado(claude):
        ok("Claude Code instalado e logado")
        return True
    print("\n  Agora entre com a sua conta do Claude (plano Pro ou Max).")
    print("  O navegador vai abrir para o login. Depois de entrar, digite /exit e aperte Enter.\n")
    input("  Aperte Enter para começar... ")
    subprocess.run([claude])
    if logado(claude):
        ok("Claude Code instalado e logado")
        return True
    falta(f"Login não confirmado. Rode o {DE_NOVO} de novo para tentar outra vez.")
    return False


def pedir_chave(nome: str, link: str) -> None:
    print(f"\n  Crie a chave em: {link}")
    print("  (é preciso ter créditos pré-pagos na conta)")
    chave = getpass.getpass(f"  Cole a {nome} (não aparece na tela, Enter para pular): ").strip()
    if chave:
        gravar({nome: chave})
        ok(f"{nome} salva no .env (o .env não vai para o Git)")
    else:
        falta(f"Sem chave. Depois coloque {nome}= no arquivo .env")


def main() -> int:
    print("\nPajau — configuração\n")
    print("Qual IA você vai usar?")
    for numero, (nome, _) in OPCOES.items():
        print(f"  {numero}) {nome}")
    escolha = input("Escolha [1]: ").strip() or "1"
    if escolha not in OPCOES:
        print("Opção inválida.")
        return 1
    nome, valores = OPCOES[escolha]
    gravar(valores)
    print(f"\n{nome}:")

    tudo_ok = checar_ffmpeg()
    if escolha == "1":
        tudo_ok &= checar_claude_code()
    elif escolha == "2":
        pedir_chave("ANTHROPIC_API_KEY", "https://platform.claude.com/settings/keys")
    else:
        pedir_chave("OPENAI_API_KEY", "https://platform.openai.com/api-keys")

    print(f"\nPronto! Para abrir o Pajau: {ABRIR}" if tudo_ok else
          f"\nResolva o que está com ✘ e rode o {DE_NOVO} de novo.")
    return 0 if tudo_ok else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyboardInterrupt, EOFError):
        print(f"\nCancelado. Rode o {DE_NOVO} quando quiser.")
        raise SystemExit(1)
