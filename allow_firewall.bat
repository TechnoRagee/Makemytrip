@echo off
echo =========================================================
echo Allowing Inbound Port 8000 in Windows Defender Firewall
echo =========================================================
netsh advfirewall firewall delete rule name="Allow Port 8000 Web Server" >nul 2>&1
netsh advfirewall firewall add rule name="Allow Port 8000 Web Server" dir=in action=allow protocol=TCP localport=8000 profile=private
echo.
if %errorlevel% equ 0 (
    echo [SUCCESS] Port 8000 is now open for Private networks only!
) else (
    echo [NOTE] Please right-click this file and choose "Run as administrator" to grant firewall permission.
)
echo.
pause
