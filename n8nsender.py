import requests
import subprocess
from pathlib import Path

FORM_URL = "https://n8n.digikex.com/form/a240f4c0-5687-417a-b800-9845b8629155"

def ffmpeg_rtsp_snapshot(url: str,
                         out_path: str = "snapshot.jpg",
                         force_tcp: bool = True,
                         timeout_sec: float = 30.0) -> str:
    """
    Grab a single frame from an RTSP source using FFmpeg and save it as JPEG.
    """
    out_path = str(Path(out_path))
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error"]
    if force_tcp:
        cmd += ["-rtsp_transport", "tcp"]
    cmd += ["-y", "-i", url, "-frames:v", "1", "-q:v", "2", out_path]

    try:
        subprocess.run(cmd, check=True, timeout=timeout_sec)
    except subprocess.TimeoutExpired:
        raise RuntimeError("FFmpeg timed out while grabbing snapshot.")
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"FFmpeg failed: {e}")
    return out_path

def send_image_to_n8n(image_path: str, station: int | str, form_url: str = FORM_URL, timeout_sec: float = 20.0):
    """
    Send the snapshot to n8n Form Trigger.
    Fields must match your form labels:
      - 'image'   -> file upload
      - 'station' -> number (safe to send as string)
    """
    data = {"station": str(station)}  # n8n parses numbers from strings fine
    with open(image_path, "rb") as f:
        files = {
            "image": (Path(image_path).name, f, "image/jpeg"),
        }
        resp = requests.post(form_url, data=data, files=files, timeout=timeout_sec)
    if resp.status_code != 200:
        raise RuntimeError(f"n8n responded {resp.status_code}: {resp.text}")
    print("[+] Sent image to n8n successfully")

# --- Example usage ---
img = ffmpeg_rtsp_snapshot("rtsp://10.10.10.198:8554/hdmi001", "snapshot.jpg")
send_image_to_n8n(img, station=1)
