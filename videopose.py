"""Lấy khớp người từ video: cài bộ nhận khớp, đọc frame, chạy tiến trình nhận.

Bộ nhận khớp KHÔNG kèm addon. Người dùng bấm "Cài bộ nhận khớp" một lần, tải về
thư mục riêng `<datafiles>/rig_tam_hanh_video` (không đụng Python của Blender, xoá
thư mục là sạch), từ đó chạy trên máy: video không gửi đi đâu. Phiên bản ghim cứng,
mô hình kiểm SHA-256.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
import zipfile

import bpy
import numpy as np

PACKAGES = ("onnxruntime==1.32.0", "protobuf==7.36.2", "flatbuffers==25.12.19", "packaging==26.4")
_HF = "https://huggingface.co/opencv/%s/resolve/%s/%s"
MODELS = {
    "detector": ("person_detection_mediapipe_2023mar.onnx",
                 _HF % ("person_detection_mediapipe", "531b6da87204aa40aa5cc680b4d032dd09b5055e",
                        "person_detection_mediapipe_2023mar.onnx"),
                 11990159, "47fd5599d6fa17608f03e0eb0ae230baa6e597d7e8a2c8199fe00abea55a701f"),
    "pose": ("pose_estimation_mediapipe_2023mar.onnx",
             _HF % ("pose_estimation_mediapipe", "8cd55743af63a8578effaf144a68cb58f6450fe9",
                    "pose_estimation_mediapipe_2023mar.onnx"),
             5557238, "9d89c599319a18fb7d2e28451a883476164543182bafca5f09eb2cf767ed2f3f"),
}
# nằm trong file zip của nhóm làm RTMPose: (tên lưu, địa chỉ, cỡ zip, mã zip, cỡ onnx, mã onnx)
BODY = ("rtmpose-l_halpe26_384x288.onnx",
        "https://download.openmmlab.com/mmpose/v1/projects/rtmposev1/onnx_sdk/"
        "rtmpose-l_simcc-body7_pt-body7-halpe26_700e-384x288-734182ce_20230605.zip",
        105440684, "03a66ae0aba2130723f96ab30542226e2a48782bd121ff1d8948bd50252e14c2",
        112923563, "8c55b463b44072d68c890e495f670163ced979c4049ed2c599a7f0077670879c")
MAX_SIDE = 960          # thu nhỏ frame: mô hình chỉ nhìn vùng 256x256 quanh người
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def home(create=False):
    base = bpy.utils.user_resource('DATAFILES', path="rig_tam_hanh_video", create=create)
    return base


def lib_dir():
    return os.path.join(home(), "lib")


def model_path(key):
    return os.path.join(home(), BODY[0] if key == "body" else MODELS[key][0])


def installed():
    body = model_path("body")
    return (os.path.isdir(os.path.join(lib_dir(), "onnxruntime"))
            and os.path.isfile(body) and os.path.getsize(body) == BODY[4]
            and all(os.path.isfile(model_path(k)) and os.path.getsize(model_path(k)) == MODELS[k][2]
                    for k in MODELS))


def python_exe():
    """Python đi kèm Blender (sys.executable có thể là blender.exe)."""
    names = ("python.exe",) if os.name == "nt" else (
        "python%d.%d" % sys.version_info[:2], "python3", "python")
    for n in names:
        p = os.path.join(sys.prefix, "bin", n)
        if os.path.isfile(p):
            return p
    return sys.executable


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class Job(threading.Thread):
    """Việc chạy nền. `text` và `done` cho giao diện, `error` là lời báo lỗi."""

    def __init__(self):
        super().__init__(daemon=True)
        self.text, self.fraction, self.error, self.finished, self.stop = "", 0.0, "", False, False
        self.proc = None

    def run(self):
        try:
            self.work()
        except Exception as error:
            self.error = str(error) or type(error).__name__
        self.finished = True

    def cancel(self):
        self.stop = True
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()


class Install(Job):
    def __init__(self):
        super().__init__()
        self.root = home(create=True)           # bpy chỉ gọi ở luồng chính
        self.exe = python_exe()

    def work(self):
        lib, fresh = os.path.join(self.root, "lib"), os.path.join(self.root, "lib_moi")
        shutil.rmtree(fresh, ignore_errors=True)
        self.text = "Đang tải thư viện nhận khớp…"
        self.proc = subprocess.Popen(
            [self.exe, "-I", "-m", "pip", "install", "--no-deps", "--only-binary=:all:",
             "--disable-pip-version-check", "--no-input", "--target", fresh] + list(PACKAGES),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            errors="replace", creationflags=NO_WINDOW)
        log = self.proc.communicate()[0]
        if self.proc.returncode:
            raise RuntimeError("Không tải được thư viện: " + (log.strip().splitlines() or ["?"])[-1])
        total = sum(m[2] for m in MODELS.values()) + BODY[2]
        got = 0

        def fetch(url, part, digest, name):
            nonlocal got
            with urllib.request.urlopen(url, timeout=60) as r, open(part, "wb") as f:
                while True:
                    if self.stop:
                        raise RuntimeError("Đã huỷ")
                    block = r.read(1 << 18)
                    if not block:
                        break
                    f.write(block)
                    got += len(block)
                    self.fraction = got / total
                    self.text = "Đang tải mô hình… %d%%" % (100 * self.fraction)
            if sha256(part) != digest:
                os.remove(part)
                raise RuntimeError("File %s tải về không đúng mã kiểm" % name)

        for key, (name, url, size, digest) in MODELS.items():
            path = os.path.join(self.root, name)
            if os.path.isfile(path) and sha256(path) == digest:
                got += size
                continue
            part = path + ".part"
            fetch(url, part, digest, name)
            os.replace(part, path)
        path = os.path.join(self.root, BODY[0])
        if not os.path.isfile(path) or sha256(path) != BODY[5]:
            pack, part = path + ".zip", path + ".part"
            fetch(BODY[1], pack, BODY[3], BODY[0])
            self.text = "Đang giải nén…"
            with zipfile.ZipFile(pack) as z:
                name = next(x for x in z.namelist() if x.endswith("/end2end.onnx"))
                with z.open(name) as a, open(part, "wb") as f:
                    shutil.copyfileobj(a, f, 1 << 20)
            os.remove(pack)
            if sha256(part) != BODY[5]:
                os.remove(part)
                raise RuntimeError("File %s giải nén ra không đúng mã kiểm" % BODY[0])
            os.replace(part, path)
        shutil.rmtree(lib, ignore_errors=True)
        os.replace(fresh, lib)
        self.text = "Đã cài xong"


def uninstall():
    shutil.rmtree(home(), ignore_errors=True)


# ------------------------------------------------------------ đọc video

def video_info(path):
    """(rộng, cao, số frame, fps). ValueError nếu Blender không đọc được."""
    try:
        clip = bpy.data.movieclips.load(path)
    except RuntimeError as error:
        raise ValueError("Không mở được video: %s" % error) from None
    try:
        out = int(clip.size[0]), int(clip.size[1]), int(clip.frame_duration), float(clip.fps)
    finally:
        bpy.data.movieclips.remove(clip)
    if out[0] < 8 or out[1] < 8 or out[2] < 1:
        raise ValueError("Blender không đọc được video này (thử mp4 H.264)")
    return out[:3] + (out[3] if out[3] > 0 else 24.0,)


class Reader:
    """Đọc từng frame qua một scene tạm: không đụng scene, màu hay khung hình của người dùng.

    Đi qua Sequencer vì đó là đường DUY NHẤT của Blender giải mã video ra pixel mà
    không cần vẽ lên màn hình (chạy nền cũng được).
    """

    def __init__(self, path, first, count):
        w, h, total, fps = video_info(path)
        k = min(1.0, MAX_SIDE / max(w, h))
        self.size = max(8, int(w * k)), max(8, int(h * k))
        self.scale = w / self.size[0]
        self.fps = fps
        self.first = max(1, first)
        self.count = max(0, min(count, total - self.first + 1))
        self.dir = tempfile.mkdtemp(prefix="rth_video_")
        self.scene = sc = bpy.data.scenes.new("RTH_Video_tam")
        strip = sc.sequence_editor_create().strips.new_movie("v", path, 1, 1)
        self.strip_fps = getattr(strip, "fps", fps) or fps
        r = sc.render
        r.resolution_x, r.resolution_y = self.size
        r.resolution_percentage = 100
        r.use_sequencer, r.use_compositing = True, False
        r.use_file_extension = True
        sc.view_settings.view_transform = 'Standard'
        im = r.image_settings
        if hasattr(im, "media_type"):
            im.media_type = 'IMAGE'
        im.file_format = 'PNG'
        im.color_mode = 'RGB'
        im.compression = 0
        strip.transform.scale_x = strip.transform.scale_y = k
        sc.frame_start, sc.frame_end = 1, total
        self.frames = None
        self.still = False

    def read(self, i):
        sc = self.scene
        path = os.path.join(self.dir, "f.png")
        sc.render.filepath = path
        # Render mot scene KHONG dang mo thi Blender lay so frame cua scene dang mo:
        # moi lan doc deu ra cung mot frame, ket qua trong van hop le.
        with bpy.context.temp_override(scene=sc):
            sc.frame_set(self.first + i)
            bpy.ops.render.render(write_still=True, scene=sc.name)
        img = bpy.data.images.load(path, check_existing=False)
        try:
            w, h = img.size
            a = np.empty(w * h * img.channels, np.float32)
            img.pixels.foreach_get(a)
            a = a.reshape(h, w, img.channels)[::-1, :, :3]
        finally:
            bpy.data.images.remove(img)
        if self.frames is None:
            self.frames = np.lib.format.open_memmap(
                os.path.join(self.dir, "frames.npy"), mode="w+", dtype=np.uint8,
                shape=(self.count, h, w, 3))
        self.frames[i] = (a * 255 + 0.5).clip(0, 255)

    def finish(self):
        """Đóng scene tạm, trả về đường dẫn mảng frame."""
        path = None
        if self.frames is not None:
            self.frames.flush()
            f = self.frames
            self.still = len(f) > 4 and all((f[i] == f[0]).all() for i in range(1, len(f)))
            del f
            path = os.path.join(self.dir, "frames.npy")
            self.frames = None
        if self.scene is not None:
            bpy.data.scenes.remove(self.scene)
            self.scene = None
        return path

    def clean(self):
        self.finish()
        shutil.rmtree(self.dir, ignore_errors=True)


class Detect(Job):
    """Chạy `videoworker.py` trên mảng frame."""

    def __init__(self, frames, folder, seed=None):
        super().__init__()
        self.out = os.path.join(folder, "pose.npz")
        self.cfg = os.path.join(folder, "cfg.json")
        self.exe = python_exe()
        self.script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "videoworker.py")
        with open(self.cfg, "w", encoding="utf-8") as f:
            json.dump(dict(lib=lib_dir(), frames=frames, out=self.out, seed=seed,
                           detector=model_path("detector"), pose=model_path("pose"), body=model_path("body")), f)
        self.result = None

    def work(self):
        self.proc = subprocess.Popen([self.exe, "-I", "-X", "utf8", self.script, self.cfg],
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        tail = []
        for line in self.proc.stdout:
            p = line.split()
            if len(p) == 3 and p[0] == "P":
                self.fraction = int(p[1]) / max(1, int(p[2]))
                self.text = "Đang nhận khớp… %s/%s frame" % (p[1], p[2])
            elif line.strip():
                tail.append(line.strip())
        self.proc.wait()
        if self.stop:
            raise RuntimeError("Đã huỷ")
        if self.proc.returncode or not os.path.isfile(self.out):
            raise RuntimeError("Bộ nhận khớp lỗi: " + (tail or ["?"])[-1])
        with np.load(self.out) as z:
            self.result = {k: z[k] for k in ("image", "world", "conf", "image2", "world2", "shot") if k in z}


def detect_now(path, first, count, seed=None):
    """Chạy trọn (không giao diện): dùng cho test và chế độ nền."""
    r = Reader(path, first, count)
    try:
        for i in range(r.count):
            r.read(i)
        frames = r.finish()
        if frames is None:
            raise ValueError("Đoạn video rỗng")
        job = Detect(frames, r.dir, seed)
        job.run()
        if job.error:
            raise RuntimeError(job.error)
        out = job.result
        for k in ("image", "image2"):
            if k in out:
                out[k][:, :, :2] *= r.scale
        out["fps"] = r.fps
        return out
    finally:
        r.clean()
