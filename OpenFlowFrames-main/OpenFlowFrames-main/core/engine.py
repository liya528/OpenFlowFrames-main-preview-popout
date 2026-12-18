"""Core interpolation pipeline: probe -> extract -> interpolate (rife-ncnn-vulkan) -> encode.

No GUI code in here; everything reports through a callback so it can run headless.
"""

import io
import json
import os
import queue
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

def _find_pkgs_dir() -> Path:
    """Locate the packages folder: next to a frozen (PyInstaller) exe for portable
    builds, otherwise at the repo root two levels up from this file."""
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "packages")
    candidates.append(Path(__file__).resolve().parents[1] / "packages")
    for c in candidates:
        if (c / "av").is_dir():
            return c
    return candidates[-1]


PACKAGES_DIR = _find_pkgs_dir()
AV_DIR = PACKAGES_DIR / "av"
RIFE_NCNN_DIR = PACKAGES_DIR / "rife-ncnn"

FFMPEG = AV_DIR / "ffmpeg.exe"
FFPROBE = AV_DIR / "ffprobe.exe"
RIFE_EXE = RIFE_NCNN_DIR / "rife-ncnn-vulkan.exe"

# Hide subprocess consoles on Windows
_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _ff_crc32(data: bytes) -> str:
    """CRC32 in Flowframes' on-server format: standard CRC32, byte-swapped
    (the C# app reads Crc32.NET's big-endian digest with BitConverter.ToUInt32)."""
    crc = zlib.crc32(data) & 0xFFFFFFFF
    return str(struct.unpack("<I", struct.pack(">I", crc))[0])


@dataclass
class VideoInfo:
    path: Path
    width: int
    height: int
    fps: Fraction
    frame_count: int
    has_audio: bool
    is_frames: bool = False   # input is a directory of images instead of a video
    needs_norm: bool = False  # frames have mixed resolutions or non-RGB8 pixel formats
    codec: str = ""
    size_bytes: int = 0

    @property
    def fps_float(self) -> float:
        return float(self.fps)


IMG_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def list_frames(path: Path) -> list[Path]:
    """Image files in a directory, naturally sorted (numeric filenames sort by value)."""
    import re
    def key(p: Path):
        return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", p.stem)]
    return sorted((p for p in path.iterdir() if p.suffix.lower() in IMG_EXTS), key=key)


@dataclass
class Progress:
    stage: str = ""        # human-readable stage name
    fraction: float = 0.0  # 0..1 within the whole job
    message: str = ""      # log line (optional)
    preview: object = None  # optional PIL.Image of the newest finished frame (GUI only)
    preview_label: str = ""  # "index/total" of the frame shown in `preview`
    preview_orig: object = None  # nearest earlier ORIGINAL frame (for before/after compare)
    done: int = 0
    total: int = 0


class Cancelled(Exception):
    pass


def load_preview(path: Path, max_side: int = 960):
    """Small RGB PIL image of a frame for GUI previews, or None (Pillow missing,
    file half-written or already gone). Never raises."""
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(path) as im:
            im.load()
            im = im.convert("RGB")
        im.thumbnail((max_side, max_side))
        return im
    except Exception:
        return None


def _grab_video_frame(path: Path, seconds: float, max_side: int):
    from PIL import Image
    r = subprocess.run(
        [str(FFMPEG), "-v", "error", "-ss", f"{max(seconds, 0):.3f}", "-i", str(path), "-frames:v", "1",
         "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "3", "-"],
        capture_output=True, timeout=20, creationflags=_CREATE_NO_WINDOW)
    if r.returncode == 0 and r.stdout:
        im = Image.open(io.BytesIO(r.stdout)).convert("RGB")
        im.thumbnail((max_side, max_side))
        return im
    return None


def frame_preview_at(video: "VideoInfo", fraction: float, max_side: int = 960):
    """Preview image at `fraction` (0..1) through the input. None on any failure."""
    try:
        fraction = min(max(fraction, 0.0), 1.0)
        if video.is_frames:
            frames = list_frames(video.path)
            return load_preview(frames[int(round(fraction * (len(frames) - 1)))], max_side) if frames else None
        duration = video.frame_count / video.fps_float if video.fps_float > 0 else 0.0
        seconds = fraction * max(duration - 0.1, 0.0)
        return _grab_video_frame(video.path, seconds, max_side) or (
            _grab_video_frame(video.path, 0, max_side) if seconds else None)
    except Exception:
        return None


def first_frame_preview(video: "VideoInfo", max_side: int = 960):
    """Preview of the input: first image of a frame folder, or a frame near the start of the
    video (skipping a possible black first frame). None on any failure."""
    if video.is_frames:
        return frame_preview_at(video, 0.0, max_side)
    try:
        return _grab_video_frame(video.path, 1, max_side) or _grab_video_frame(video.path, 0, max_side)
    except Exception:
        return None


def compose_compare(orig, gen, pos: float):
    """Wipe comparison: `orig` on the left of the divider, `gen` on the right."""
    from PIL import Image, ImageDraw
    gen = gen.convert("RGB")
    orig = orig.convert("RGB").resize(gen.size)
    w, h = gen.size
    x = int(round(w * min(max(pos, 0.0), 1.0)))
    out = gen.copy()
    if x > 0:
        out.paste(orig.crop((0, 0, x, h)), (0, 0))
    d = ImageDraw.Draw(out)
    d.line([(x, 0), (x, h)], fill=(255, 255, 255), width=3)
    r = max(10, h // 28)
    d.ellipse([x - r, h // 2 - r, x + r, h // 2 + r], fill=(255, 255, 255), outline=(0, 122, 255), width=3)
    return out


def estimate_output_bytes(video: "VideoInfo", factor: int, crf: int, out_mode: str) -> int:
    """Very rough size of the result: a bits-per-pixel model for H.264, or the average
    size of the input frames for PNG output."""
    frames_out = video.frame_count * factor
    if out_mode == "png":
        avg = None
        if video.is_frames:
            try:
                files = list_frames(video.path)
                sample = files[:: max(1, len(files) // 8)][:8]
                sizes = [f.stat().st_size for f in sample]
                avg = sum(sizes) / len(sizes) if sizes else None
            except Exception:
                avg = None
        if avg is None:
            avg = video.width * video.height * 1.6
        return int(avg * frames_out)
    bpp = 0.07 * 2 ** ((23 - crf) / 6)
    return int(frames_out * video.width * video.height * bpp / 8)


class FramePlayer:
    """Decodes a video into small RGB PIL frames on a worker thread (no audio).
    The GUI paces playback by calling get() on a timer."""

    def __init__(self, path: Path, width: int, height: int, fps: float, max_side: int = 640):
        scale = min(1.0, max_side / max(width, height))
        self.w, self.h = max(2, int(width * scale) // 2 * 2), max(2, int(height * scale) // 2 * 2)
        self.fps = fps if fps > 0 else 30.0
        self.path = path
        self.q: queue.Queue = queue.Queue(maxsize=6)
        self.finished = False
        self._stop = threading.Event()
        self._proc = None
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        from PIL import Image
        size = self.w * self.h * 3
        try:
            self._proc = subprocess.Popen(
                [str(FFMPEG), "-v", "error", "-i", str(self.path), "-vf", f"scale={self.w}:{self.h}",
                 "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_CREATE_NO_WINDOW)
            while not self._stop.is_set():
                buf = self._proc.stdout.read(size)
                if len(buf) < size:
                    break
                img = Image.frombytes("RGB", (self.w, self.h), buf)
                while not self._stop.is_set():
                    try:
                        self.q.put(img, timeout=0.1)
                        break
                    except queue.Full:
                        pass
        except Exception:
            pass
        finally:
            self._kill()
            self.finished = True

    def _kill(self):
        try:
            if self._proc and self._proc.poll() is None:
                self._proc.kill()
        except Exception:
            pass

    def get(self):
        try:
            return self.q.get_nowait()
        except queue.Empty:
            return None

    def stop(self):
        self._stop.set()
        self._kill()


def load_models() -> list[dict]:
    """Model list from the same models.json the C# app uses (tolerates trailing commas)."""
    raw = (RIFE_NCNN_DIR / "models.json").read_text(encoding="utf-8")
    import re
    raw = re.sub(r",\s*([}\]])", r"\1", raw)
    return json.loads(raw)


def default_model(models: list[dict]) -> dict:
    for m in models:
        if str(m.get("isDefault", "")).lower() == "true":
            return m
    return models[-1]


def model_files_valid(model: dict) -> bool:
    """Model weights ship with the repo; validate size + CRC32 against files.json."""
    mdl_dir = RIFE_NCNN_DIR / model["dir"]
    files_json = mdl_dir / "files.json"
    if not files_json.is_file():
        return False
    try:
        for entry in json.loads(files_json.read_text(encoding="utf-8")):
            f = mdl_dir / entry["dir"].strip("\\/") / entry["filename"]
            if not f.is_file() or f.stat().st_size != int(entry["size"]):
                return False
            if _ff_crc32(f.read_bytes()) != str(entry["crc32"]).strip():
                return False
    except (OSError, ValueError, KeyError):
        return False
    return True


def probe(path: Path) -> VideoInfo:
    cmd = [str(FFPROBE), "-v", "error", "-show_entries",
           "stream=index,codec_type,codec_name,width,height,r_frame_rate,nb_frames",
           "-count_packets", "-show_entries", "stream=nb_read_packets",
           "-of", "json", str(path)]
    out = subprocess.run(cmd, capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW).stdout
    data = json.loads(out)
    video = next(s for s in data["streams"] if s.get("codec_type") == "video")
    has_audio = any(s.get("codec_type") == "audio" for s in data["streams"])
    fps = Fraction(video["r_frame_rate"])
    frames = int(video.get("nb_frames") or video.get("nb_read_packets") or 0)
    try:
        size = path.stat().st_size
    except OSError:
        size = 0
    return VideoInfo(path, int(video["width"]), int(video["height"]), fps, frames, has_audio,
                     codec=str(video.get("codec_name") or ""), size_bytes=size)


def image_info(path: Path) -> tuple[int, int, bool]:
    """(width, height, is_plain_rgb8) of an image. rife-ncnn-vulkan crashes on
    mixed sizes and produces garbage on alpha/16-bit PNGs, so anything that is
    not 8-bit RGB needs conversion. Reads the PNG header directly; ffprobe
    otherwise (JPEG is always 8-bit no-alpha)."""
    if path.suffix.lower() == ".png":
        with open(path, "rb") as f:
            header = f.read(26)
        if header[:8] == b"\x89PNG\r\n\x1a\n" and header[12:16] == b"IHDR":
            w = int.from_bytes(header[16:20], "big")
            h = int.from_bytes(header[20:24], "big")
            bit_depth, color_type = header[24], header[25]
            return w, h, (bit_depth == 8 and color_type == 2)  # 2 = truecolor RGB
    first = probe(path)
    is_rgb8 = path.suffix.lower() in (".jpg", ".jpeg")
    return first.width, first.height, is_rgb8


def probe_image_dir(path: Path, fps: float) -> VideoInfo:
    """Treat a directory of images as an input clip at the given framerate.

    Frames that deviate from the most common resolution, or that aren't plain
    8-bit RGB (alpha channel, 16-bit), are rescaled/converted by the job.
    """
    frames = list_frames(path)
    if not frames:
        raise ValueError(f"No image files ({', '.join(sorted(IMG_EXTS))}) found in {path}")
    from collections import Counter
    infos = [image_info(p) for p in frames]
    sizes = Counter((w, h) for w, h, _ in infos)
    (w, h), _ = sizes.most_common(1)[0]
    info = VideoInfo(path, w, h, Fraction(fps).limit_denominator(10000),
                     len(frames), has_audio=False, is_frames=True)
    info.needs_norm = len(sizes) > 1 or not all(rgb8 for _, _, rgb8 in infos)
    info.codec = frames[0].suffix.lstrip(".").lower()
    try:
        info.size_bytes = sum(f.stat().st_size for f in frames)
    except OSError:
        info.size_bytes = 0
    return info


@dataclass
class InterpolationJob:
    video: VideoInfo
    model: dict
    factor: int
    out_path: Path
    crf: int = 17
    out_mode: str = "mp4"  # "mp4" or "png" (folder of interpolated frames)
    want_preview: bool = False  # GUI sets this; attaches preview images to Progress events
    gpu: "str | None" = None    # rife-ncnn-vulkan -g value: "0", "1", ... or "-1" for CPU; None = auto
    _cancel: threading.Event = field(default_factory=threading.Event)

    def cancel(self):
        self._cancel.set()

    def _check_cancel(self, proc=None):
        if self._cancel.is_set():
            if proc is not None:
                proc.kill()
            raise Cancelled()

    def _run_process(self, cmd, report, stage, span, total_frames, watch_dir=None, compare=None):
        """Run a subprocess; if watch_dir given, report progress by counting files in it.
        compare=(original_frame_paths, input_count) lets previews carry the nearest original frame."""
        start, end = span
        shown_name, shown_at = None, 0.0
        with tempfile.TemporaryFile() as errbuf:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=errbuf,
                                    creationflags=_CREATE_NO_WINDOW)
            while proc.poll() is None:
                self._check_cancel(proc)
                if watch_dir is not None and total_frames:
                    names = os.listdir(watch_dir)
                    done = len(names)
                    frac = start + (end - start) * min(1.0, done / total_frames)
                    preview, label, orig = None, "", None
                    now = time.monotonic()
                    if self.want_preview and done >= 2 and now - shown_at >= 0.2:
                        ordered = sorted(names)
                        newest_done = len(ordered) - 2  # the newest file may still be mid-write
                        pick = newest_done
                        if compare and total_frames > 1:
                            n_in = compare[1]
                            # prefer a generated frame that sits well between two originals
                            best = -1.0
                            for idx in range(max(0, newest_done - self.factor), newest_done + 1):
                                pos = idx * (n_in - 1) / (total_frames - 1)
                                if abs(pos - round(pos)) > best:
                                    best, pick = abs(pos - round(pos)), idx
                        if ordered[pick] != shown_name:
                            preview = load_preview(Path(watch_dir) / ordered[pick])
                            if preview is not None:
                                shown_name, shown_at = ordered[pick], now
                                label = f"{pick + 1}/{total_frames}"
                                if compare and total_frames > 1:
                                    k = min(int(pick * (compare[1] - 1) / (total_frames - 1)), len(compare[0]) - 1)
                                    orig = load_preview(compare[0][k])
                    report(Progress(stage, frac, preview=preview, preview_label=label, preview_orig=orig, done=done, total=total_frames))
                threading.Event().wait(0.25 if self.want_preview else 0.5)
            if proc.returncode != 0:
                errbuf.seek(0)
                tail = errbuf.read().decode(errors="replace")[-500:].strip()
                raise RuntimeError(f"{stage} failed (exit code {proc.returncode}): "
                                   f"{' '.join(map(str, cmd))}\n{tail}")

    def run(self, report) -> Path:
        v = self.video
        out_frames_expected = v.frame_count * self.factor
        with tempfile.TemporaryDirectory(prefix="openflowframes-") as tmp:
            out_dir = Path(tmp) / "out"
            out_dir.mkdir()

            if not model_files_valid(self.model):
                raise RuntimeError(
                    f"Model files for '{self.model['name']}' are missing or corrupt in "
                    f"{RIFE_NCNN_DIR / self.model['dir']} - re-clone the repository or "
                    f"restore the packages folder.")

            if v.is_frames and v.needs_norm:
                # rife-ncnn-vulkan crashes on frame pairs with mismatched dimensions and
                # produces garbage on alpha/16-bit PNGs - rescale/convert into a temp copy.
                in_dir = Path(tmp) / "in"
                in_dir.mkdir()
                frames = list_frames(v.path)
                report(Progress("Normalizing frames", 0.05,
                                f"Converting frames to {v.width}x{v.height} 8-bit RGB..."))
                from concurrent.futures import ThreadPoolExecutor

                def normalize(args):
                    i, f = args
                    self._check_cancel()
                    dest = in_dir / f"{i + 1:08d}.png"
                    w, h, rgb8 = image_info(f)
                    if (w, h) == (v.width, v.height) and rgb8:
                        shutil.copyfile(f, dest)
                    else:
                        r = subprocess.run(
                            [str(FFMPEG), "-y", "-i", str(f), "-vf", f"scale={v.width}:{v.height}",
                             "-pix_fmt", "rgb24", str(dest)],
                            capture_output=True, creationflags=_CREATE_NO_WINDOW)
                        if r.returncode != 0:
                            raise RuntimeError(f"Failed to convert {f.name}: {r.stderr.decode(errors='replace')[-300:]}")

                done = 0
                with ThreadPoolExecutor(max_workers=4) as pool:
                    for _ in pool.map(normalize, enumerate(frames)):
                        done += 1
                        report(Progress("Normalizing frames", 0.05 + 0.20 * done / len(frames), done=done, total=len(frames)))
            elif v.is_frames:
                in_dir = v.path  # use the image directory as-is
                report(Progress("Interpolating", 0.05, f"Using {v.frame_count} frames from {v.path.name}/"))
            else:
                in_dir = Path(tmp) / "in"
                in_dir.mkdir()
                report(Progress("Extracting frames", 0.05, f"Extracting {v.frame_count} frames..."))
                self._run_process(
                    [str(FFMPEG), "-y", "-i", str(v.path), "-fps_mode", "passthrough",
                     "-pix_fmt", "rgb24", str(in_dir / "%08d.png")],
                    report, "Extracting frames", (0.05, 0.25), v.frame_count, watch_dir=in_dir)

            in_count = len(list_frames(in_dir))
            target = in_count * self.factor
            report(Progress("Interpolating", 0.25, f"Interpolating {in_count} -> {target} frames ({self.model['name']})..."))
            rife_cmd = [str(RIFE_EXE), "-i", str(in_dir), "-o", str(out_dir), "-n", str(target),
                        "-m", str(RIFE_NCNN_DIR / self.model["dir"]), "-f", "%08d.png"]
            if self.gpu not in (None, ""):
                rife_cmd += ["-g", str(self.gpu)]
            compare = (list_frames(in_dir), in_count) if self.want_preview else None
            self._run_process(rife_cmd, report, "Interpolating", (0.25, 0.85), target,
                              watch_dir=out_dir, compare=compare)

            if self.out_mode == "png":
                report(Progress("Exporting frames", 0.85, f"Moving {target} frames to {self.out_path}..."))
                self.out_path.mkdir(parents=True, exist_ok=True)
                for f in out_dir.iterdir():
                    shutil.move(str(f), str(self.out_path / f.name))
            else:
                new_fps = v.fps * self.factor
                report(Progress("Encoding", 0.85, f"Encoding at {float(new_fps):.3f} fps..."))
                cmd = [str(FFMPEG), "-y",
                       "-framerate", f"{new_fps.numerator}/{new_fps.denominator}",
                       "-i", str(out_dir / "%08d.png")]
                if v.has_audio:
                    cmd += ["-i", str(v.path), "-map", "0:v", "-map", "1:a?", "-c:a", "copy"]
                cmd += ["-c:v", "libx264", "-crf", str(self.crf), "-pix_fmt", "yuv420p",
                        str(self.out_path)]
                self._run_process(cmd, report, "Encoding", (0.85, 1.0), out_frames_expected)

        report(Progress("Done", 1.0, f"Saved: {self.out_path}"))
        return self.out_path


def make_out_path(video: VideoInfo, factor: int, out_mode: str = "mp4",
                  out_dir: "Path | None" = None) -> Path:
    """Output path for a job. Goes next to the input unless out_dir is given."""
    p = video.path
    stem = p.stem if not video.is_frames else p.name
    name = f"{stem}-{factor}x-frames" if out_mode == "png" else f"{stem}-{factor}x.mp4"
    return (Path(out_dir) if out_dir else p.parent) / name
