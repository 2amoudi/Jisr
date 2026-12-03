#!/usr/bin/env bash
# Builds the native helper for Linux and (cross-compiled) Windows.
# Needs: gcc, x86_64-w64-mingw32-gcc, and OpenH264 2.7 headers/libs from conda-forge in $OH.
set -euo pipefail
cd "$(dirname "$0")"
OH="${OH:-/tmp/oh}"
gcc -O3 -fPIC -shared -fvisibility=hidden -s -I"$OH/l/include" -o ../jisr/native/linux/libjisrcodec.so \
    jisrcodec.c -L../jisr/native/linux -l:libopenh264.so.8 -Wl,-rpath,'$ORIGIN'
x86_64-w64-mingw32-gcc -O3 -shared -s -I"$OH/w/Library/include" -o ../jisr/native/win64/jisrcodec.dll \
    jisrcodec.c ../jisr/native/win64/openh264-8.dll -ld3d11 -ldxgi -static-libgcc
echo built
