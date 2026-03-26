import re, os
from pathlib import Path
from flask import Flask, render_template_string
import subprocess

# Path to the RTSP server configuration file
RTSP_CONFIG_FILE = "rtsp-simple-server.yml"
APP_DIR = Path("/opt/streamhandler")  # adjust if different
RTSP_BIN = str(APP_DIR / "rtsp-simple-server")  # absolute path


# Configuration template for RTSP paths
CONFIG_TEMPLATE_NVIDIA = """
  {stream_name}:
    runOnDemand: ffmpeg -f v4l2 -input_format yuyv422 -i {device_path} -c:v nvenc -preset fast -b:v 1M -r 15  -pix_fmt yuv420p -f rtsp rtsp://localhost:8554/{stream_name}
    
    runOnDemandRestart: yes
"""


# Configuration template for RTSP paths
# Configuration template for RTSP paths
CONFIG_TEMPLATE = """
  {stream_name}:
    runOnDemand: >
      /usr/bin/ffmpeg -f v4l2 -input_format mjpeg -framerate 30 -video_size 960x540 -i {device_path}
             -vf format=yuv420p
             -c:v libx264 -preset veryfast -tune zerolatency -b:v 2M -g 60
             -rtsp_transport tcp -f rtsp rtsp://127.0.0.1:8554/{stream_name}
    runOnDemandRestart: yes
"""


CONFIG_TEMPLATE_OPTIMIZED = """
  {stream_name}:
    runOnDemand: >
      /usr/bin/ffmpeg -f v4l2 -input_format mjpeg -framerate 15 -video_size 1920x1080 -i {device_path}
      -vf "format=yuv420p"
      -c:v libx264 -preset ultrafast -tune zerolatency
      -profile:v baseline -level 3.1
      -pix_fmt yuv420p
      -g 30 -keyint_min 30 -sc_threshold 0
      -b:v 1.5M -maxrate 1.5M -bufsize 3M
      -fflags nobuffer -flags low_delay
      -rtsp_transport tcp
      -f rtsp rtsp://127.0.0.1:8554/{stream_name}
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
        config_content += CONFIG_TEMPLATE_OPTIMIZED.format(stream_name=stream_name.lower(), device_path=device_path)

    return config_content


# Function to write the RTSP configuration file
def write_config_file(config_content):
    with open(RTSP_CONFIG_FILE, 'w') as config_file:
        config_file.write(config_content)
    print(f"RTSP server configuration file '{RTSP_CONFIG_FILE}' has been generated.")


# Function to start the RTSP server


def start_rtsp_server():
    # Build a clean environment (avoid PyInstaller's LD_LIBRARY_PATH & friends)
    clean_env = os.environ.copy()
    for var in ("LD_LIBRARY_PATH", "PYTHONHOME", "PYTHONPATH", "PYTHONCASEOK"):
        clean_env.pop(var, None)
    # Ensure a sane PATH so runOnDemand can find /usr/bin/ffmpeg if you didn't hardcode it
    clean_env["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    # (Optional) lock HOME to something predictable
    clean_env.setdefault("HOME", "/root")

    log_path = "/var/log/rtsp.log"
    APP_DIR.mkdir(parents=True, exist_ok=True)

    with open(log_path, "a", buffering=1) as log_file:
        process = subprocess.Popen(
            [RTSP_BIN, RTSP_CONFIG_FILE],
            stdout=log_file,
            stderr=log_file,
            cwd=str(APP_DIR),          # run from app dir
            env=clean_env,             # scrubbed env
            start_new_session=True,    # detach from PyInstaller process group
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
