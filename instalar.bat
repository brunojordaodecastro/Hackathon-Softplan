@echo off
rem Clique duas vezes para instalar tudo (venv, Java, Neo4j, llama.cpp e modelos).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0dependencias\install.ps1"
echo.
pause
