#!/usr/bin/env python3
"""Build this dependency-free Android app using an installed SDK, even offline."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    result = subprocess.run([str(a) for a in args], check=True, text=True, capture_output=True)
    if result.stdout.strip():
        print(result.stdout.strip())
    if result.stderr.strip():
        print(result.stderr.strip())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk', type=Path, default=Path(os.environ.get('ANDROID_HOME', os.environ.get('ANDROID_SDK_ROOT', str(Path.home()/'Android/Sdk')))))
    parser.add_argument('--java-home', type=Path, default=Path(os.environ['JAVA_HOME']) if 'JAVA_HOME' in os.environ else None)
    args = parser.parse_args()
    sdk = args.sdk.resolve()
    build_tools = sdk/'build-tools/35.0.0'
    android = sdk/'platforms/android-35/android.jar'
    for tool in ('aapt2', 'd8', 'zipalign', 'apksigner'):
        if not (build_tools/tool).exists():
            raise SystemExit('Missing Android SDK build-tools 35.0.0. Install it in Android Studio.')
    if not android.exists():
        raise SystemExit('Missing Android SDK platform 35. Install it in Android Studio.')
    java_home = args.java_home
    if java_home is None and Path('/opt/android-studio/jbr/bin/javac').exists():
        java_home = Path('/opt/android-studio/jbr')
    if java_home:
        os.environ['JAVA_HOME'] = str(java_home)
        os.environ['PATH'] = str(java_home/'bin')+os.pathsep+os.environ.get('PATH','')
    javac, keytool = shutil.which('javac'), shutil.which('keytool')
    if not javac or not keytool:
        raise SystemExit('Install JDK 17+ or specify --java-home.')
    work = ROOT/'app/build/manual'
    output = ROOT/'app/build/outputs/apk/debug'
    for folder in (work, output, work/'gen', work/'classes', work/'dex'):
        folder.mkdir(parents=True, exist_ok=True)
    # Remove previous generated class files, not source or SDK files.
    for item in (work/'classes').rglob('*.class'):
        item.unlink()
    ns = 'http://schemas.android.com/apk/res/android'
    ET.register_namespace('android', ns)
    tree = ET.parse(ROOT/'app/src/main/AndroidManifest.xml')
    manifest = tree.getroot()
    manifest.set('package', 'com.buckshots.signals')
    application = manifest.find('application')
    application.set('{'+ns+'}debuggable', 'true')
    application.set('{'+ns+'}usesCleartextTraffic', 'true')
    tree.write(work/'AndroidManifest.xml', encoding='utf-8', xml_declaration=True)
    run(build_tools/'aapt2', 'compile', '--dir', ROOT/'app/src/main/res', '-o', work/'resources.zip')
    run(build_tools/'aapt2', 'link', '-o', work/'resources.apk', '--manifest', work/'AndroidManifest.xml',
        '-I', android, '-R', work/'resources.zip', '--java', work/'gen', '--min-sdk-version', '26',
        '--target-sdk-version', '35', '--version-code', '3', '--version-name', '0.1.2', '--auto-add-overlay')
    sources = sorted((ROOT/'app/src/main/java').rglob('*.java'))+sorted((work/'gen').rglob('*.java'))
    run(javac, '--release', '8', '-encoding', 'UTF-8', '-classpath', android, '-d', work/'classes', *sources)
    run(build_tools/'d8', '--lib', android, '--min-api', '26', '--output', work/'dex', *sorted((work/'classes').rglob('*.class')))
    shutil.copy2(work/'resources.apk', work/'unaligned.apk')
    with zipfile.ZipFile(work/'unaligned.apk', 'a', compression=zipfile.ZIP_STORED) as archive:
        for dex in sorted((work/'dex').glob('*.dex')):
            archive.write(dex, dex.name)
    run(build_tools/'zipalign', '-f', '-p', '4', work/'unaligned.apk', work/'aligned.apk')
    keystore = Path.home()/'.android'/'debug.keystore'
    if not keystore.exists():
        keystore = work/'debug.keystore'
    if not keystore.exists():
        run(keytool, '-genkeypair', '-keystore', keystore, '-alias', 'androiddebugkey',
            '-storepass', 'android', '-keypass', 'android', '-dname', 'CN=Android Debug,O=Android,C=US',
            '-keyalg', 'RSA', '-keysize', '2048', '-validity', '10000', '-noprompt')
    apk = output/'buckshots-signals-debug.apk'
    run(build_tools/'apksigner', 'sign', '--ks', keystore, '--ks-key-alias', 'androiddebugkey',
        '--ks-pass', 'pass:android', '--key-pass', 'pass:android', '--out', apk, work/'aligned.apk')
    run(build_tools/'apksigner', 'verify', '--verbose', apk)
    run(build_tools/'zipalign', '-c', '4', apk)
    print(f'\nAPK: {apk}\nSize: {apk.stat().st_size:,} bytes')


if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as exc:
        print(exc.stdout or '')
        print(exc.stderr or '')
        raise SystemExit(exc.returncode)
