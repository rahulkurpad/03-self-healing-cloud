#!/bin/sh
# pids_hog.sh TARGET
# Resource exhaustion: a process inside the target container starts idle threads until the container's pids limit
# refuses more, and holds them. The service process stays alive but cannot start a thread per connection. A
# restart ends the hog with the rest of the container.
. "$(dirname "$0")/_lib.sh"
TARGET=$1
$NERDCTL exec -d "$TARGET" python3 -c '
import threading, time
ev = threading.Event()
while True:
    try:
        threading.Thread(target=ev.wait, daemon=True).start()
    except RuntimeError:
        break
time.sleep(1e9)
'
