@echo off
setlocal
rem Atualiza o Pajau para a ultima versao da main, sem mexer nos seus videos e configuracoes.
rem O Windows se perde se um .bat for trocado enquanto roda: por isso ele roda de uma copia temporaria.
if /i "%~1"=="--rodar" goto rodar
for %%I in ("%~dp0.") do set "DEST=%%~fI"
copy /y "%~f0" "%TEMP%\pajau-atualizar.bat" >nul
"%TEMP%\pajau-atualizar.bat" --rodar "%DEST%"

:rodar
set "DEST=%~2"
set "TRAB=%TEMP%\pajau-atualizacao"
set "NOVO=%TRAB%\editor-video-pajau-main"
set "LINK=https://github.com/FabricioPatrocinio/editor-video-pajau/archive/refs/heads/main.zip"
set "SYS=%SystemRoot%\System32"
title Pajau - atualizacao
echo.
echo  ===============================
echo    Pajau - atualizacao
echo  ===============================
echo.
echo  Pasta: "%DEST%"
echo.
cd /d "%DEST%" || goto pasta_errada
if not exist "%DEST%\Pajau.bat" goto pasta_errada
if not exist "%DEST%\highlights\web\app.py" goto pasta_errada
if exist "%DEST%\.git" goto tem_git
"%SYS%\netstat.exe" -an | "%SYS%\findstr.exe" /r /c:"127\.0\.0\.1:7860 *0\.0\.0\.0:0" >nul && goto aberto

echo  [1/3] Baixando a versao nova...
if exist "%TRAB%" rmdir /s /q "%TRAB%"
mkdir "%TRAB%"
"%SYS%\curl.exe" -fL --retry 2 -sS -o "%TRAB%\pajau.zip" "%LINK%" || goto sem_download
"%SYS%\tar.exe" -xf "%TRAB%\pajau.zip" -C "%TRAB%" || goto sem_download
if not exist "%NOVO%\Pajau.bat" goto sem_download
if not exist "%NOVO%\highlights\web\app.py" goto sem_download

echo  [2/3] Trocando os arquivos do programa...
rem robocopy: de 0 a 7 deu certo, 8 ou mais e erro.
"%SYS%\robocopy.exe" "%NOVO%\highlights" "%DEST%\highlights" /MIR /R:2 /W:1 /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 goto sem_copia
"%SYS%\robocopy.exe" "%NOVO%" "%DEST%" /E /XD highlights output data cache .venv /XF .env /R:2 /W:1 /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 goto sem_copia
rmdir /s /q "%TRAB%"

if not exist "%DEST%\.venv\Scripts\python.exe" goto sem_instalacao
echo  [3/3] Conferindo os pacotes...
set PYTHONUTF8=1
"%DEST%\.venv\Scripts\python.exe" -m pip install -q -e ".[transcricao]"
if errorlevel 1 goto sem_pacotes
echo.
echo  Pronto, Pajau atualizado! Seus videos, analises e configuracoes continuam iguais.
echo  Para abrir: dois cliques no Pajau.bat
goto fim

:pasta_errada
echo  Esta nao parece ser a pasta do Pajau. O atualizar.bat precisa ficar junto do Pajau.bat.
goto fim
:tem_git
echo  Esta pasta foi baixada com o Git. Atualize com: git pull
goto fim
:aberto
echo  O Pajau esta aberto. Feche a janela preta dele e rode este arquivo de novo.
goto fim
:sem_download
echo.
echo  Nao deu para baixar a versao nova. Nada foi trocado. Confira a internet e tente de novo.
goto fim
:sem_copia
echo.
echo  Nao deu para trocar todos os arquivos. Feche o Pajau e programas que usam a pasta, e rode de novo.
goto fim
:sem_instalacao
echo.
echo  Arquivos atualizados. Falta instalar: dois cliques no instalar.bat
goto fim
:sem_pacotes
echo.
echo  Arquivos atualizados, mas faltou instalar um pacote. Rode o instalar.bat.
goto fim

:fim
echo.
pause
exit
