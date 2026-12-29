@echo off
title Konverter Dokumen
cd /d "%~dp0Web" || goto gagal
if not exist .venv\Scripts\python.exe (
  echo Menyiapkan untuk pertama kali. Perlu internet dan Python 3.13.
  py -3.13 -m venv .venv || goto gagal
  .venv\Scripts\python -m pip install -r requirements.txt || goto gagal
)
.venv\Scripts\python server.py || goto gagal
exit /b
:gagal
echo.
echo Tidak berhasil dibuka. Baca pesan di atas.
pause
