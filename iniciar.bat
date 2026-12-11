@echo off
rem Clique duas vezes para iniciar o Neo4j e o servidor de embeddings.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0dependencias\start.ps1"
pause
