import re
import os
from pathlib import Path
from flask import Flask, render_template_string, Response, request
import subprocess
import glob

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
      /usr/bin/ffmpeg -f v4l2 -input_format yuyv422 -framerate 30 -video_size 1920x1080 -i {device_path}
             -vf format=yuv420p
             -c:v libx264 -preset veryfast -tune zerolatency -b:v 2M -g 60
             -rtsp_transport tcp -f rtsp rtsp://127.0.0.1:8554/{stream_name}
    runOnDemandRestart: yes
"""



# Flask app setup
app = Flask(__name__)

# Global variable to store the device streams
device_streams = {}

# Global variable to store device paths for snapshot access
device_paths = {}




def detect_screens():
    """
    Detect available screens/displays on the system.
    Returns a list of screen indices (0, 1, 2, ...).
    """
    screens = []
    try:
        # Try using xrandr to detect screens
        result = subprocess.run(['xrandr', '--listmonitors'], 
                              capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            # Parse xrandr output to count monitors
            lines = result.stdout.strip().split('\n')
            # First line typically says "Monitors: N"
            for line in lines:
                if 'Monitors:' in line:
                    try:
                        count = int(line.split(':')[1].strip())
                        screens = list(range(count))
                        print(f"Detected {count} screen(s) via xrandr")
                        return screens
                    except (ValueError, IndexError):
                        pass
            
            # Fallback: count lines that start with a number (monitor entries)
            monitor_count = sum(1 for line in lines[1:] if line.strip() and line.strip()[0].isdigit())
            if monitor_count > 0:
                screens = list(range(monitor_count))
                print(f"Detected {monitor_count} screen(s) via xrandr line count")
                return screens
    except (subprocess.TimeoutExpired, FileNotFoundError, Exception) as e:
        print(f"xrandr detection failed: {e}")
    
    # Fallback: assume 2 screens (as per requirement for interceptor nodes)
    print("Using default: 2 screens")
    return [0, 1]


def cleanup_autostart_entries():
    """
    Remove all existing hdmi*.desktop autostart entries to ensure clean state.
    """
    autostart_dir = "/home/administrator/.config/autostart"
    if os.path.exists(autostart_dir):
        for desktop_file in glob.glob(os.path.join(autostart_dir, "hdmi*.desktop")):
            try:
                os.remove(desktop_file)
                print(f"Removed old autostart entry: {desktop_file}")
            except Exception as e:
                print(f"Failed to remove {desktop_file}: {e}")


def generate_autostart_entry(name: str, screen: int, rtsp_path: str):
    """
    Generate an autostart entry for displaying RTSP stream on a specific screen.
    """
    autostart_dir = "/home/administrator/.config/autostart"
    if not os.path.exists(autostart_dir):
        os.makedirs(autostart_dir)

    autostart_file = os.path.join(autostart_dir, f"{name}.desktop")

    autostart_content = f"""[Desktop Entry]
Type=Application
Name=View {name}
X-GNOME-Autostart-enabled=true
TryExec=mpv
Exec=sh -lc 'sleep 3; exec mpv --no-config --fs --fs-screen={screen} --ontop --keep-open=yes --no-osc --no-osd-bar --profile=low-latency --demuxer-lavf-o=rtsp_transport=tcp --vf=lavfi=[drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:text={name}:x=10:y=10:fontsize=36:fontcolor=white:box=1:boxcolor=black@0.7] {rtsp_path}'
OnlyShowIn=GNOME;
"""
    with open(autostart_file, "w") as f:
        f.write(autostart_content)
    
    try:
        # chown to administrator (uid 1000, gid 1000)
        os.chown(autostart_file, 1000, 1000)
        print(f"Created autostart entry: {autostart_file} for screen {screen}")
    except Exception as e:
        print(f"Warning: Could not chown {autostart_file}: {e}")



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
    device_list = []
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
                    device_list.append((current_device, device_path))
                    current_device = None  # Move to the next device after capturing an even-numbered node

    # Sort devices and assign standardized names (hdmi001, hdmi002, etc.)
    device_list.sort(key=lambda x: x[1])  # Sort by device path for consistency
    for idx, (original_name, device_path) in enumerate(device_list, start=1):
        standardized_name = f"hdmi{idx:03d}"
        devices[standardized_name] = device_path
        print(f"Mapped {original_name} ({device_path}) -> {standardized_name}")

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


# Function to capture a snapshot from a video device
def capture_snapshot(device_path):
    """
    Capture a single frame from the specified video device using FFmpeg.
    Returns the JPEG image data as bytes, or None if capture fails.
    """
    try:
        # Try to find FFmpeg in common locations
        ffmpeg_paths = ['/usr/bin/ffmpeg', '/usr/local/bin/ffmpeg', 'ffmpeg']
        ffmpeg_cmd = None
        
        for path in ffmpeg_paths:
            try:
                subprocess.run([path, '-version'], capture_output=True, check=True)
                ffmpeg_cmd = path
                break
            except (subprocess.CalledProcessError, FileNotFoundError):
                continue
        
        if not ffmpeg_cmd:
            print("FFmpeg not found in system")
            return None
        
        # Use FFmpeg to capture a single frame as JPEG
        cmd = [
            ffmpeg_cmd,
            '-f', 'v4l2',
            '-input_format', 'yuyv422',
            '-i', device_path,
            '-frames:v', '1',
            '-f', 'image2',
            '-c:v', 'mjpeg',
            '-q:v', '2',  # High quality JPEG
            '-'  # Output to stdout
        ]
        
        result = subprocess.run(
            cmd,
            capture_output=True,
            timeout=10  # 10 second timeout
        )
        
        if result.returncode == 0:
            return result.stdout
        else:
            print(f"FFmpeg error for device {device_path}: {result.stderr.decode()}")
            return None
            
    except subprocess.TimeoutExpired:
        print(f"Timeout while capturing snapshot from {device_path}")
        return None
    except Exception as e:
        print(f"Error capturing snapshot from {device_path}: {e}")
        return None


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
    # Get the host from the incoming request to generate proper RTSP URLs
    # This ensures the URLs work for remote users, not just localhost
    host = request.host.split(':')[0]  # Remove port if present
    
    # Generate RTSP URLs using the request host instead of localhost
    dynamic_streams = {name: f"rtsp://{host}:8554/{name.lower()}" 
                      for name in device_streams.keys()}
    
    return render_template_string("""
        <h1>Available RTSP Streams</h1>
        <ul>
        {% for name, url in streams.items() %}
            <li>
                <strong>{{ name }}</strong>: 
                <a href="{{ url }}" target="_blank">RTSP Stream</a> | 
                <a href="/snapshot/{{ name.lower() }}" target="_blank">Snapshot</a>
            </li>
        {% endfor %}
        </ul>
    """, streams=dynamic_streams)


# Route to capture and serve snapshots
@app.route('/snapshot/<stream_name>')
def snapshot(stream_name):
    """
    Capture and return a snapshot from the specified stream's video device.
    """
    # Find the device path for the requested stream
    device_path = device_paths.get(stream_name.upper())
    if not device_path:
        # Try with the exact case as provided
        device_path = device_paths.get(stream_name)
        if not device_path:
            return f"Stream '{stream_name}' not found", 404
    
    # Capture the snapshot
    image_data = capture_snapshot(device_path)
    if image_data is None:
        return f"Failed to capture snapshot from '{stream_name}'", 500
    
    # Return the image with appropriate headers
    return Response(
        image_data,
        mimetype='image/jpeg',
        headers={
            'Content-Disposition': f'inline; filename="{stream_name}_snapshot.jpg"',
            'Cache-Control': 'no-cache, no-store, must-revalidate',
            'Pragma': 'no-cache',
            'Expires': '0'
        }
    )


# Main function to enumerate devices, generate config, and start the server
def main():
    global device_streams, device_paths

    devices = enumerate_devices()
    if not devices:
        print("No HDMI devices detected.")
        return

    # Generate the RTSP server configuration
    config_content = generate_rtsp_config(devices)
    write_config_file(config_content)

    # Start the RTSP server
    rtsp_process = start_rtsp_server()

    # Store the RTSP URLs for the HTTP page and device paths for snapshots
    device_streams = {name: f"rtsp://localhost:8554/{name.lower()}" for name in devices.keys()}
    device_paths = devices.copy()  # Store device paths for snapshot access

    # Detect available screens
    screens = detect_screens()
    
    # Manage autostart entries: clean up old entries and create new ones
    cleanup_autostart_entries()
    
    # Map HDMI devices to screens
    device_names = sorted(devices.keys())  # e.g., ['hdmi001', 'hdmi002']
    for idx, device_name in enumerate(device_names):
        if idx < len(screens):
            screen_num = screens[idx]
            rtsp_url = f"rtsp://localhost:8554/{device_name}"
            generate_autostart_entry(device_name, screen_num, rtsp_url)
        else:
            print(f"Warning: No screen available for {device_name}")

    # Start the Flask server
    app.run(host='0.0.0.0')

    # Stop the RTSP server when Flask app exits
    rtsp_process.terminate()


if __name__ == "__main__":
    main()
