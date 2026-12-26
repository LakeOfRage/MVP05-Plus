@echo off
cd /d "%~dp0"
rem Opens the Launcher from the source code, with no command window. If nothing opens, change pythonw to python to see the error.
start "" pythonw tools\installer\install.py
