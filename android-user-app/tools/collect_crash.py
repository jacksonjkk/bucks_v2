#!/usr/bin/env python3
"""Collect only Buckshots crash details; does not install/restart or clear logs."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = 'com.buckshots.signals'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial')
    args = parser.parse_args()
    sdk = Path(os.environ.get('ANDROID_HOME', os.environ.get('ANDROID_SDK_ROOT', str(Path.home()/'Android/Sdk'))))
    adb = str(sdk/'platform-tools/adb') if (sdk/'platform-tools/adb').exists() else shutil.which('adb')
    if not adb:
        raise SystemExit('ADB is not installed.')
    devices = subprocess.run([adb,'devices'], capture_output=True, text=True, timeout=15)
    if devices.returncode:
        raise SystemExit(devices.stderr+'\nRun this in your normal PC terminal with USB access.')
    serials = [row.split()[0] for row in devices.stdout.splitlines()[1:] if len(row.split()) >= 2 and row.split()[1] == 'device']
    serial = args.serial or (serials[0] if len(serials) == 1 else None)
    if serial not in serials:
        raise SystemExit('Connect one authorized phone or select it with --serial.\n'+devices.stdout)
    command = [adb,'-s',serial]
    def read(*parts):
        return subprocess.run(command+list(parts), capture_output=True, text=True, timeout=20)
    sections = []
    saved = read('shell','run-as',PACKAGE,'cat','files/last-crash.txt')
    if saved.returncode == 0 and saved.stdout.strip():
        sections.append('APP CRASH REPORT\n'+saved.stdout)
    log = read('logcat','-b','crash','-d','-v','threadtime')
    # Find the app's crashed PIDs, including processes no longer running.
    pids = set(re.findall(r'Process: '+re.escape(PACKAGE)+r', PID: (\d+)', log.stdout))
    selected = []
    for line in log.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 6 and fields[2] in pids and 'AndroidRuntime' in line:
            selected.append(line)
    if selected:
        sections.append('ANDROID JAVA CRASH BUFFER\n'+'\n'.join(selected))
    exit_info = read('shell','dumpsys','activity','exit-info',PACKAGE)
    if exit_info.returncode == 0 and PACKAGE in exit_info.stdout:
        sections.append('APP EXIT HISTORY\n'+exit_info.stdout)
    if not sections:
        raise SystemExit('No Buckshots crash record found. Reproduce the crash and run this again before reinstalling.')
    destination = ROOT/'app/build/device/buckshots-crash-report.txt'
    destination.parent.mkdir(parents=True,exist_ok=True)
    destination.write_text('\n\n'.join(sections)+'\n')
    print(destination.read_text())
    print('\nSaved: '+str(destination))


if __name__ == '__main__':
    try:
        main()
    except (subprocess.TimeoutExpired,subprocess.CalledProcessError) as error:
        raise SystemExit(str(error))
