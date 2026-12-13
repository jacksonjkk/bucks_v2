#!/usr/bin/env python3
"""Install on an authorized phone, preserving the server unless explicitly set."""
import argparse
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = 'com.buckshots.signals'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial', help='ADB serial when more than one device is connected')
    parser.add_argument('--port', type=int, default=8001, help='Backend port on this PC')
    connection = parser.add_mutually_exclusive_group()
    connection.add_argument('--server', help='Configure an explicit server, e.g. https://serialbucks.duckdns.org')
    connection.add_argument('--usb', action='store_true', help='Forward the PC backend over USB; otherwise preserve the saved server')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        raise SystemExit('Port must be between 1 and 65535.')
    if args.server:
        url = urlsplit(args.server)
        if url.scheme not in ('http','https') or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise SystemExit('Use a valid HTTP(S) server URL without credentials, query or fragment.')
    sdk = Path(os.environ.get('ANDROID_HOME', os.environ.get('ANDROID_SDK_ROOT', str(Path.home()/'Android/Sdk'))))
    adb = str(sdk/'platform-tools/adb') if (sdk/'platform-tools/adb').exists() else shutil.which('adb')
    if not adb:
        raise SystemExit('ADB not found. Install Android SDK platform-tools.')
    apk = ROOT/'app/build/outputs/apk/debug/buckshots-signals-debug.apk'
    if not apk.exists():
        raise SystemExit('Build the APK first: python3 tools/build_debug.py')
    result = subprocess.run([adb, 'devices', '-l'], capture_output=True, text=True, timeout=15)
    if result.returncode:
        raise SystemExit(result.stderr.strip()+'\nRun this helper in a normal PC terminal with access to USB and the ADB server.')
    devices = [line.split() for line in result.stdout.splitlines()[1:] if line.strip()]
    authorized = [row[0] for row in devices if len(row) > 1 and row[1] == 'device']
    if args.serial:
        if args.serial not in authorized:
            raise SystemExit('Requested phone is not authorized. Unlock it and accept the USB debugging prompt.\n'+result.stdout)
        serial = args.serial
    elif len(authorized) == 1:
        serial = authorized[0]
    else:
        raise SystemExit('Connect/unlock one phone with USB debugging, or pass --serial. Accept its debugging prompt.\n'+result.stdout)
    command = [adb, '-s', serial]
    print('Installing on '+serial, flush=True)
    subprocess.run(command+['install', '-r', str(apk)], check=True, timeout=90)
    if args.usb:
        subprocess.run(command+['reverse', f'tcp:{args.port}', f'tcp:{args.port}'], check=True, timeout=15)
    # Force-stop only this development app so the new launch extra is handled by onCreate.
    subprocess.run(command+['shell', 'am', 'force-stop', PACKAGE], check=True, timeout=15)
    launch = command+['shell', 'am', 'start', '-n', PACKAGE+'/.MainActivity']
    address = f'http://127.0.0.1:{args.port}' if args.usb else args.server
    if address:
        launch += ['--es', 'debug_server', shlex.quote(address)]
    subprocess.run(launch, check=True, timeout=15)
    time.sleep(3)
    output = ROOT/'app/build/device'
    output.mkdir(parents=True, exist_ok=True)
    state = subprocess.run(command+['shell', 'dumpsys', 'activity', 'activities'], capture_output=True, text=True, timeout=15)
    foreground = any(PACKAGE in line and ('mResumedActivity' in line or 'topResumedActivity' in line) for line in state.stdout.splitlines())
    if foreground:
        picture = subprocess.run(command+['exec-out', 'screencap', '-p'], capture_output=True, timeout=15)
        if picture.returncode == 0 and picture.stdout.startswith(b'\x89PNG'):
            (output/'phone-screen.png').write_bytes(picture.stdout)
            print('App screenshot: '+str(output/'phone-screen.png'))
    print('App installed and launched.')
    if args.usb:
        print('Backend forwarded over USB. Confirm Docker is serving /api/status on port '+str(args.port)+'.')
    elif address:
        print('Configured server: '+address)
    else:
        print('Your saved server selection was preserved.')
    print('Share any AndroidRuntime crash output if the app closes unexpectedly. No other apps were stopped or installed.')


if __name__ == '__main__':
    try:
        main()
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(str(exc))
