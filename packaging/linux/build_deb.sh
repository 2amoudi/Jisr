#!/usr/bin/env bash
# Builds dist/jisr_<version>_amd64.deb   (run from the project root on Ubuntu)
set -euo pipefail
VERSION=$(python3 -c "import jisr; print(jisr.VERSION)")
pyinstaller --noconfirm --clean jisr.spec
PKG=build/deb/jisr_${VERSION}_amd64
rm -rf "$PKG"
mkdir -p "$PKG/DEBIAN" "$PKG/opt" "$PKG/usr/bin" "$PKG/usr/share/applications" \
         "$PKG/usr/share/icons/hicolor/256x256/apps" "$PKG/usr/lib/udev/rules.d" \
         "$PKG/usr/lib/modules-load.d"
cp -r dist/jisr "$PKG/opt/jisr"
ln -s /opt/jisr/jisr "$PKG/usr/bin/jisr"
cp packaging/linux/jisr.desktop "$PKG/usr/share/applications/jisr.desktop"
cp assets/icon.png "$PKG/usr/share/icons/hicolor/256x256/apps/jisr.png"
python3 -c "from jisr.config import UDEV_RULES; print(UDEV_RULES, end='')" > "$PKG/usr/lib/udev/rules.d/70-jisr.rules"
echo uinput > "$PKG/usr/lib/modules-load.d/jisr-uinput.conf"
SIZE=$(du -sk "$PKG" | cut -f1)
cat > "$PKG/DEBIAN/control" <<CTRL
Package: jisr
Version: ${VERSION}
Architecture: amd64
Maintainer: Hassan Al-Amoudi <https://hadtcs.com>
Installed-Size: ${SIZE}
Depends: libegl1, libgl1, libxkbcommon0, libxkbcommon-x11-0, libfontconfig1, libdbus-1-3, libxcb-cursor0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-render-util0, libxcb-shape0, libxcb-xinerama0, libxcb-randr0, libxcb-xfixes0, libxcb-xkb1, libwayland-client0, libwayland-cursor0, libwayland-egl1
Recommends: pkexec | policykit-1
Section: utils
Priority: optional
Homepage: https://hadtcs.com
Description: Jisr - one mouse and keyboard for all your computers
 Free software to control several Windows and Ubuntu computers with a
 single mouse and keyboard over the local network. Move the cursor past
 the edge of the screen to continue on the next computer.
 Arabic, English and Urdu interface. Developed by Hassan Al-Amoudi.
CTRL
cat > "$PKG/DEBIAN/postinst" <<'POST'
#!/bin/sh
set -e
modprobe uinput 2>/dev/null || true
if command -v udevadm >/dev/null; then
  udevadm control --reload-rules || true
  udevadm trigger --action=change --subsystem-match=misc --subsystem-match=input || true
fi
command -v update-desktop-database >/dev/null && update-desktop-database -q || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q /usr/share/icons/hicolor || true
exit 0
POST
chmod 755 "$PKG/DEBIAN/postinst"
# xz compression: readable by every Ubuntu release, including 20.04
dpkg-deb -Zxz --root-owner-group --build "$PKG" "dist/jisr_amd64.deb"
echo "Built dist/jisr_amd64.deb (version ${VERSION})"
