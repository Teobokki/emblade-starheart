#!/bin/sh
# ONE Windows build: PyInstaller onedir -> Inno Setup installer, plus a standalone one-file portable .exe (no zip)
set -e
export PATH=/workspace/wine-portable/current/bin:$PATH WINEPREFIX=/workspace/exwifi/.wine WINEDEBUG=-all
cd /workspace/emblade-starheart
V=1.1.0
python3 apply_copyright.py
rm -rf build dist build1f
wine 'C:\Python311\python.exe' -m PyInstaller --noconfirm "Emblade Starheart.spec" > pyi.log 2>&1; echo PYI_DONE
wine 'C:\InnoSetup\ISCC.exe' installer.iss > iss.log 2>&1; echo ISS_DONE
AOC_ONEFILE=1 wine 'C:\Python311\python.exe' -m PyInstaller --noconfirm --workpath build1f "Emblade Starheart.spec" > pyi1f.log 2>&1; echo PYI1F_DONE
cd dist && mv -f "Emblade Starheart Portable.exe" "Emblade-Starheart-Portable-$V.exe"
ls -la "Emblade-Starheart-Setup-$V.exe" "Emblade-Starheart-Portable-$V.exe"
sha256sum "Emblade-Starheart-Setup-$V.exe" "Emblade-Starheart-Portable-$V.exe"
