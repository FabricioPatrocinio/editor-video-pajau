@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
title Pajau - instalacao
echo.
echo  ===============================
echo    Pajau - instalacao
echo  ===============================
echo.

where winget >nul 2>nul
if errorlevel 1 (
  echo  Falta o "Instalador de Aplicativos" do Windows.
  echo  Abra a Microsoft Store, procure "Instalador de Aplicativos", atualize e rode este arquivo de novo.
  pause
  exit /b 1
)

call :achar_python
if not defined PY (
  echo  [1/3] Instalando o Python...
  winget install -e --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements
  call :atualizar_path
  call :achar_python
)
if not defined PY (
  echo  Nao deu para instalar o Python. Reinicie o PC e rode este arquivo de novo.
  pause
  exit /b 1
)
echo  [1/3] Python ok.

where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo  [2/3] Instalando o FFmpeg...
  winget install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements
  call :atualizar_path
)
echo  [2/3] FFmpeg ok.

echo  [3/3] Preparando o Pajau. Na primeira vez leva alguns minutos...
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv
".venv\Scripts\python.exe" -m pip install -q --upgrade pip
".venv\Scripts\python.exe" -m pip install -q -e ".[transcricao]"
if errorlevel 1 (
  echo  Falhou a instalacao dos pacotes. Veja a mensagem acima e rode este arquivo de novo.
  pause
  exit /b 1
)
if not exist ".env" copy ".env.example" ".env" >nul
echo  [3/3] Pajau pronto.

".venv\Scripts\python.exe" -m highlights.setup
echo.
pause
exit /b 0

:achar_python
set "PY="
py -3.12 --version >nul 2>nul && set "PY=py -3.12" && exit /b 0
py -3 --version >nul 2>nul && set "PY=py -3" && exit /b 0
python --version >nul 2>nul && set "PY=python"
exit /b 0

:atualizar_path
rem Programas recem-instalados so aparecem no PATH de janelas novas; aqui buscamos o PATH atualizado.
for /f "usebackq tokens=*" %%p in (`powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')"`) do set "PATH=%%p"
exit /b 0
