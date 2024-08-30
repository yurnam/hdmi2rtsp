import subprocess
import re
import os
from flask import Flask, render_template_string

# Path to the RTSP server configuration file
RTSP_CONFIG_FILE = "rtsp-simple-server.yml"

# Configuration template for RTSP paths
CONFIG_TEMPLATE = """
  {stream_name}:
    runOnDemand: ffmpeg -f v4l2 -input_format yuyv422 -i {device_path} -c:v nvenc -preset fast -b:v 1M -r 25  -pix_fmt yuv420p -f rtsp rtsp://localhost:8554/{stream_name}
    
    runOnDemandRestart: yes
"""

# Flask app setup
app = Flask(__name__)

# Global variable to store the device streams
device_streams = {}


# Function to enumerate video devices using v4l2-ctl
def enumerate_devices():
    try:
        output = subprocess.run(['v4l2-ctl', '--list-devices'], capture_output=True, text=True)
        if output.returncode != 0:
            print(f"Warning: v4l2-ctl returned an error, but we will still process available devices.")
            print(f"v4l2-ctl error output: {output.stderr}")
    except subprocess.CalledProcessError as e:
        print(f"Error running v4l2-ctl: {e}")
        return {}

    device_pattern = re.compile(r"^(.*?): (.*?)$")
    video_node_pattern = re.compile(r"\s+(/dev/video\d+)")
    devices = {}
    current_device = None

    for line in output.stdout.splitlines():
        device_match = device_pattern.match(line)
        if device_match:
            # Capture the HDMI device name (e.g., HDMI1, HDMI2, etc.)
            current_device = device_match.group(1).strip()
        elif current_device:
            video_node_match = video_node_pattern.match(line)
            if video_node_match:
                device_path = video_node_match.group(1)
                # Only add even numbered video devices (i.e., ignore /dev/video1, /dev/video3, etc.)
                if int(device_path[-1]) % 2 == 0:
                    devices[current_device] = device_path
                    current_device = None  # Move to the next device after capturing an even-numbered node

    return devices


# Function to generate RTSP server configuration based on the detected devices
def generate_rtsp_config(devices):
    config_content = "###############################################\n"
    config_content += "# Generated RTSP Simple Server Configuration\n"
    config_content += "###############################################\n\n"

    config_content += "logLevel: info\n"
    config_content += "rtspDisable: no\n"
    config_content += "rtspAddress: :8554\n"
    config_content += "paths:\n"

    for stream_name, device_path in devices.items():
        # Use the HDMI device name as the stream name (e.g., HDMI1, HDMI2)
        config_content += CONFIG_TEMPLATE.format(stream_name=stream_name.lower(), device_path=device_path)

    return config_content


# Function to write the RTSP configuration file
def write_config_file(config_content):
    with open(RTSP_CONFIG_FILE, 'w') as config_file:
        config_file.write(config_content)
    print(f"RTSP server configuration file '{RTSP_CONFIG_FILE}' has been generated.")


# Function to start the RTSP server
import subprocess
import os

def start_rtsp_server():
    # Open the log file in append mode
    with open("/var/log/rtsp.log", "a", buffering=1) as log_file:
        # Ensure the log file is updated in real-time
        process = subprocess.Popen(
            ["./rtsp-simple-server", RTSP_CONFIG_FILE],
            stdout=log_file,
            stderr=log_file
        )

        print(f"RTSP server started with PID {process.pid}")

        return process



# Route to display the available RTSP streams
@app.route('/')
def index():
    return render_template_string("""
        <h1>Available RTSP Streams</h1>
        <ul>
        {% for name, url in streams.items() %}
            <li><a href="{{ url }}">{{ name }}</a></li>
        {% endfor %}
        </ul>
    """, streams=device_streams)


# Main function to enumerate devices, generate config, and start the server
def main():
    global device_streams

    devices = enumerate_devices()
    if not devices:
        print("No HDMI devices detected.")
        return

    # Generate the RTSP server configuration
    config_content = generate_rtsp_config(devices)
    write_config_file(config_content)

    # Start the RTSP server
    rtsp_process = start_rtsp_server()

    # Store the RTSP URLs for the HTTP page
    device_streams = {name: f"rtsp://localhost:8554/{name.lower()}" for name in devices.keys()}

    # Start the Flask server
    app.run(host='0.0.0.0')

    # Stop the RTSP server when Flask app exits
    rtsp_process.terminate()


if __name__ == "__main__":
    main()
