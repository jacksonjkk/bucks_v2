#!/usr/bin/env python3
"""Run portable policy/protocol tests without Android or network access."""
import os
from pathlib import Path
import shutil
import subprocess

root = Path(__file__).resolve().parents[1]
output = root/'app/build/policy-tests'
output.mkdir(parents=True, exist_ok=True)
java_home = Path(os.environ['JAVA_HOME']) if 'JAVA_HOME' in os.environ else Path('/opt/android-studio/jbr')
def executable(name):
    candidate = java_home/'bin'/name
    return str(candidate) if candidate.exists() else shutil.which(name) or name
source = root/'app/src/main/java/com/buckshots/signals'
subprocess.run([executable('javac'), '--release', '8', '-Xlint:-options', '-d', str(output),
                str(source/'FeedPolicy.java'), str(source/'WebSocketFrames.java'),
                str(source/'DisplayTime.java'),
                str(source/'SignalSearch.java'),
                str(root/'tests/ClientPolicyTest.java')], check=True)
subprocess.run([executable('java'), '-cp', str(output), 'ClientPolicyTest'], check=True)
