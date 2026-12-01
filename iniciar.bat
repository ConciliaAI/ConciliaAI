@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Concilia AI
if not exist ".venv\Scripts\python.exe" (
  echo Preparando a Concilia AI pela primeira vez. Isso leva alguns minutos...
  py -3 -m venv .venv || (echo Instale o Python 3.11 ou mais novo em python.org e tente de novo. & pause & exit /b 1)
  ".venv\Scripts\python.exe" -m pip install -q --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || (echo Falha ao instalar as bibliotecas. Verifique a internet. & pause & exit /b 1)
)
rem Bibliotecas novas depois de um git pull (rapido quando ja esta tudo instalado).
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt || (echo Falha ao atualizar as bibliotecas. Verifique a internet. & pause & exit /b 1)
rem Monta o front novo quando ele mudou; a propria API serve as telas em http://127.0.0.1:8000.
".venv\Scripts\python.exe" scripts\preparar_front.py
rem Cria a chave de criptografia no .env na primeira vez (nunca troca uma que ja existe).
".venv\Scripts\python.exe" scripts\preparar_chave.py || (pause & exit /b 1)
echo.
echo  Concilia AI rodando em http://127.0.0.1:8000
echo  Para parar, feche esta janela.
echo.
start "" http://127.0.0.1:8000
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause
