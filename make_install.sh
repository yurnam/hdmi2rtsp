#!/bin/bash

pyinstaller --onefile streamhandler.py

scp rtsp-simple-server administrator@192.168.19.29:/opt/streamhandler/
scp dist/streamhandler administrator@192.168.19.29:/opt/streamhandler/streamhandler
scp rtsp-simple-server administrator@192.168.19.31:/opt/streamhandler/
scp dist/streamhandler administrator@192.168.19.31:/opt/streamhandler/streamhandler

