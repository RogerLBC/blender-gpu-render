"""RunPod Serverless worker: renders a Blender file with Cycles and returns the result."""
import base64, json, os, re, shutil, subprocess, tempfile, time, urllib.request, zipfile
from pathlib import Path

import runpod
from runpod.serverless.utils import rp_upload

BLENDER = os.environ.get("BLENDER_BIN", "/opt/blender/blender")
RENDER_PY = str(Path(__file__).resolve().parent / "render.py")
MAX_INPUT = int(os.environ.get("MAX_INPUT_MB", "4096")) << 20
MAX_INLINE = 7 << 20          # larger results need a bucket, because RunPod limits reply size


class Problem(Exception):
    """A mistake or limit the caller can act on."""


def whole(job, key, default, low, high):
    value = job.get(key, default)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise Problem(f"'{key}' must be a whole number from {low} to {high}.")
    return value


def fetch(job, folder):
    """Put the caller's file in folder and return the path of its .blend file."""
    raw = folder / "input"
    if job.get("blend_url"):
        url = str(job["blend_url"])
        if not url.lower().startswith(("https://", "http://")):
            raise Problem("'blend_url' must start with https:// or http://.")
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "blender-render-worker"})
            with urllib.request.urlopen(request, timeout=60) as src, raw.open("wb") as dst:
                size = 0
                while chunk := src.read(1 << 20):
                    size += len(chunk)
                    if size > MAX_INPUT:
                        raise Problem(f"The file is larger than {MAX_INPUT >> 20} MB.")
                    dst.write(chunk)
        except OSError as e:
            raise Problem(f"Could not download 'blend_url': {e}")
    elif job.get("blend_base64"):
        try:
            raw.write_bytes(base64.b64decode(job["blend_base64"], validate=True))
        except (ValueError, TypeError):
            raise Problem("'blend_base64' is not valid base64.")
    else:
        raise Problem("Send 'blend_url', 'blend_base64', or 'demo': true.")
    if not zipfile.is_zipfile(raw):
        return raw.rename(folder / "scene.blend")
    scene = folder / "scene"
    with zipfile.ZipFile(raw) as z:
        if sum(i.file_size for i in z.infolist()) > MAX_INPUT * 4:
            raise Problem("The zip file unpacks to too much data.")
        z.extractall(scene)
    raw.unlink()
    return pick(scene, job.get("blend_file"))


def pick(scene, wanted):
    """Choose which .blend in an unpacked zip to render. Projects often hold linked .blend files."""
    blends = sorted(p for p in scene.rglob("*.blend") if "__MACOSX" not in p.parts)
    names = [p.relative_to(scene).as_posix() for p in blends]
    if not blends:
        raise Problem("The zip has no .blend file in it.")
    if wanted:
        match = [p for p, n in zip(blends, names) if n == wanted or p.name == wanted]
        if len(match) != 1:
            raise Problem(f"'blend_file' must name one of: {', '.join(names[:20])}")
        return match[0]
    top = min(len(p.parts) for p in blends)
    main = [p for p in blends if len(p.parts) == top]
    if len(main) != 1:
        raise Problem(f"The zip has more than one .blend file. Set 'blend_file' to one of: {', '.join(names[:20])}")
    return main[0]


def command(blend, args):
    # -Y stops scripts saved inside the .blend file from running by themselves
    scene = [str(blend)] if blend else ["--factory-startup"]
    return [BLENDER, "-b", "-Y", *scene, "-P", RENDER_PY, "--", json.dumps(args)]


def scene_info(blend):
    out = subprocess.run(command(blend, {"mode": "info"}), capture_output=True, text=True,
                         errors="replace", timeout=900)
    found = re.search(r"^INFO (.*)$", out.stdout, re.M)
    if not found:
        raise Problem("Blender could not open that file. Last lines:\n" + (out.stdout + out.stderr)[-800:])
    return json.loads(found[1])


def render(event, blend, args, wanted):
    tail = []
    for device in ("OPTIX", "CUDA"):
        used, last = "", 0.0
        cmd = command(blend, dict(args, mode="render", device=device))
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, errors="replace") as proc:
            for line in proc.stdout:
                tail = (tail + [line])[-25:]
                if line.startswith("DEVICE "):
                    used = line[7:].strip()
                if time.time() - last > 5:
                    last = time.time()
                    done = sum(f.exists() for f in wanted)
                    runpod.serverless.progress_update(event, f"{done} of {len(wanted)} frames")
        if proc.returncode == 0 and all(f.exists() and f.stat().st_size for f in wanted):
            return used
    raise Problem("The render did not finish. Last lines from Blender:\n" + "".join(tail)[-1500:])


def video(frames, start, count, fps, out, crf):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-framerate", str(fps), "-start_number", str(start),
                    "-i", str(frames / "%05d.png"), "-frames:v", str(count),
                    "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-crf", str(crf),
                    "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)],
                   check=True, capture_output=True, text=True)


def deliver(event, path):
    if os.environ.get("BUCKET_ENDPOINT_URL"):
        return {"url": rp_upload.upload_file_to_bucket(path.name, str(path), prefix=event["id"])}
    if path.stat().st_size > MAX_INLINE:
        raise Problem(f"The result is {path.stat().st_size >> 20} MB, too big to send back directly. "
                      "Set the BUCKET_ settings on this endpoint, or render fewer frames at a time.")
    return {"base64": base64.b64encode(path.read_bytes()).decode()}


def run(event):
    job = event.get("input") or {}
    started = time.time()
    percent = whole(job, "percent", None, 1, 400)
    samples = whole(job, "samples", None, 1, 65536)
    start, end = whole(job, "start", None, 0, 99999), whole(job, "end", None, 0, 99999)
    kind = job.get("output", "video")
    if kind not in ("video", "frames"):
        raise Problem("'output' must be \"video\" or \"frames\".")
    fps = job.get("fps")
    if fps is not None and (isinstance(fps, bool) or not isinstance(fps, (int, float)) or not 1 <= fps <= 240):
        raise Problem("'fps' must be a number from 1 to 240.")
    folder = Path(tempfile.mkdtemp(prefix="render-"))
    try:
        blend = None if job.get("demo") is True else fetch(job, folder)
        info = scene_info(blend)
        if not info["camera"]:
            raise Problem("This scene has no active camera.")
        start = info["start"] if start is None else start
        end = info["end"] if end is None else end
        if end < start:
            raise Problem("'end' is before 'start'.")
        frames = folder / "frames"
        frames.mkdir()
        wanted = [frames / f"{n:05d}.png" for n in range(start, end + 1)]
        device = render(event, blend, dict(start=start, end=end, samples=samples, out=str(frames),
                                           percent=percent or info["percent"]), wanted)
        notes = []
        if info["engine"] != "CYCLES":
            notes.append(f"This file uses {info['engine']}. It was rendered in Cycles, so it may look different.")
        if info["missing"]:
            notes.append("Missing textures: " + ", ".join(info["missing"]))
        if len(wanted) == 1:
            kind, out = "image", wanted[0]
        elif kind == "frames":
            out = folder / "frames.zip"
            with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
                for f in wanted:
                    z.write(f, f.name)
        else:
            out = folder / "video.mp4"
            for crf in (16, 22, 28):
                video(frames, start, len(wanted), fps or info["fps"], out, crf)
                if os.environ.get("BUCKET_ENDPOINT_URL") or out.stat().st_size <= MAX_INLINE:
                    break
            if crf > 16:
                notes.append("The video was compressed more to fit in the reply. Set a bucket for full quality.")
        return {"type": kind, "filename": out.name, **deliver(event, out), "frames": len(wanted),
                "device": device, "seconds": round(time.time() - started, 1), "notes": notes}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def handler(event):
    try:
        return run(event)
    except Problem as e:
        return {"error": str(e)}
    except subprocess.TimeoutExpired:
        return {"error": "Blender took too long to open that file."}
    except subprocess.CalledProcessError as e:
        return {"error": "Making the video failed: " + (e.stderr or "")[-500:]}


if __name__ == "__main__":
    runpod.serverless.start({"handler": handler})
