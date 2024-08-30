#!/bin/bash

pyinstaller --onefile streamhandler.py
mv dist/streamhandler streamhandler


scp rtsp-simple-server administrator@10.10.10.141:/opt/streamhandler/
scp streamhandler administrator@10.10.10.141:/opt/streamhandler/streamhandler