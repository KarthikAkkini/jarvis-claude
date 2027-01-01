@echo off
cd /d "%~dp0"
echo Upgrading Jarvis: better hearing, Telugu, and the Qwen 3 offline brain.
echo This downloads about 6.5 GB, so use Wi-Fi.
echo.
py -3.13 -m pip install --user -r requirements.txt || goto bad
py -3.13 get_models.py || goto bad
ollama pull qwen3:4b-instruct || goto bad
ollama pull gemma3:4b || goto bad
echo.
echo All done. Right-click the orb to quit Jarvis, then run START JARVIS.
pause
exit /b 0
:bad
echo.
echo Something did not finish. Jarvis still works as before. Check the internet and run this again.
pause
exit /b 1
