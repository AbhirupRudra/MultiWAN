@echo off
title MultiWAN Downloader
python "%~dp0..\multiwan_downloader.py" %*
if errorlevel 1 pause
