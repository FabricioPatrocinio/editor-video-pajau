@echo off
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
title Pajau
if not exist ".venv\Scripts\python.exe" (
  echo  O Pajau ainda nao foi instalado. De dois cliques no instalar.bat primeiro.
  pause
  exit /b 1
)
echo.
echo  Abrindo o Pajau no navegador...
echo  Deixe esta janela aberta enquanto usa. Para fechar o Pajau, feche esta janela.
echo.
".venv\Scripts\python.exe" main.py ui
pause
