@echo off
rem Double-click in File Explorer: lets PrintHub finish the Prusa sign-in in one click (current user only).
rem Undo: ..\.venv\Scripts\python -m printhub.prusa_link --unregister
"%~dp0..\.venv\Scripts\python.exe" -m printhub.prusa_link --register
if errorlevel 1 (echo Something went wrong. & pause & exit /b 1)
echo Done. Go back to PrintHub, press Start sign-in and open the Prusa page.
pause
