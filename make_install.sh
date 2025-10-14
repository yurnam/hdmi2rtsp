#!/bin/bash

# Build the Python script into a single executable
pyinstaller --add-binary /usr/lib/x86_64-linux-gnu/libpython3.12.so.1.0:. --onefile streamhandler.py

# Define the remote hosts
HOSTS=("10.10.10.198")

# Iterate over each host
for HOST in "${HOSTS[@]}"; do
    # Copy the files to a temporary location on the remote host
    scp rtsp-simple-server administrator@$HOST:/tmp/rtsp-simple-server
    scp dist/streamhandler administrator@$HOST:/tmp/streamhandler
    scp streamhandler.service administrator@$HOST:/tmp/streamhandler.service

    # Move the files to the target directories using sudo
    ssh administrator@$HOST 'sudo mv /tmp/rtsp-simple-server /opt/streamhandler/rtsp-simple-server'
    ssh administrator@$HOST 'sudo mv /tmp/streamhandler /opt/streamhandler/streamhandler'
    ssh administrator@$HOST 'sudo mv /tmp/streamhandler.service /etc/systemd/system/streamhandler.service'

    # Reload the systemd daemon to apply the new service file
    ssh administrator@$HOST 'sudo systemctl daemon-reload'

    # Restart the streamhandler service
    ssh administrator@$HOST 'sudo systemctl restart streamhandler'
    ssh administrator@$HOST 'sudo systemctl enable streamhandler'

done
