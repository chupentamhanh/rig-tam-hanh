"""Nhận khớp người trong video. CHẠY Ở TIẾN TRÌNH RIÊNG, không import bpy.

    python -I videoworker.py <cấu hình.json>

Tiến trình riêng để thư viện suy luận có hỏng cũng không kéo Blender sập theo, và
gỡ / cài lại được khi Blender đang mở. Vào: mảng frame uint8 (n, cao, rộng, 3).
Ra: .npz gồm `image` (n,33,4: x, y pixel, độ nhìn thấy, độ có mặt), `world`
(n,33,3: mét, gốc ở giữa hai háng, x sang phải ảnh, y xuống, z ra xa máy quay),
`conf` (n). Tiến độ in ra stdout: "P <xong> <tổng>".

Hai mô hình: RTMPose-l Halpe26 (Apache 2.0) cho vị trí khớp TRÊN ẢNH, MediaPipe
BlazePose (OpenCV Zoo, Apache 2.0) cho chiều sâu và để dò người. BlazePose một mình
nhầm hai chân ở góc nghiêng (video đi bộ thật), mà sai ở đây thì sửa tay từng frame
cũng không xuể. Video ghép hai góc: người thứ hai ra `image2`.
"""

import json
import math
import sys

import numpy as np

DET = 224
POSE = 256
MIN_SCORE = 0.4
MIN_CONF = 0.5
ENLARGE = 1.25


def anchors():
    """Lưới neo SSD của BlazePose: 28x28 và 14x14 mỗi ô 2 neo, 7x7 mỗi ô 6 neo."""
    out = []
    for n, k in ((28, 2), (14, 2), (7, 6)):
        for y in range(n):
            for x in range(n):
                out += [((x + 0.5) / n, (y + 0.5) / n)] * k
    return np.array(out, np.float32)


def sample(img, px, py):
    """Nội suy song tuyến; ngoài ảnh là đen."""
    h, w = img.shape[:2]
    x0, y0 = np.floor(px).astype(int), np.floor(py).astype(int)
    fx, fy = (px - x0)[..., None], (py - y0)[..., None]
    out = np.zeros(px.shape + (3,), np.float32)
    for dx, dy, f in ((0, 0, (1 - fx) * (1 - fy)), (1, 0, fx * (1 - fy)),
                      (0, 1, (1 - fx) * fy), (1, 1, fx * fy)):
        x, y = x0 + dx, y0 + dy
        ok = (x >= 0) & (x < w) & (y >= 0) & (y < h)
        out[ok] += img[y[ok], x[ok]] * f[ok]
    return out / 255.0


def grid(n, step):
    """Toạ độ giữa ô trong [-0.5, 0.5], chia nhỏ `step` lần để thu ảnh không răng cưa."""
    t = (np.arange(n * step) + 0.5) / (n * step) - 0.5
    return np.meshgrid(t, t)


def pool(a, step):
    n = a.shape[0] // step
    return a.reshape(n, step, n, step, 3).mean((1, 3)) if step > 1 else a


def crop(img, cx, cy, size, angle):
    step = max(1, min(4, int(round(size / POSE))))
    u, v = grid(POSE, step)
    c, s = math.cos(angle), math.sin(angle)
    return pool(sample(img, cx + (u * c - v * s) * size - 0.5,
                       cy + (u * s + v * c) * size - 0.5), step)


def roi(center, top):
    d = np.asarray(top, float) - np.asarray(center, float)
    angle = math.pi / 2 - math.atan2(-d[1], d[0])
    angle -= 2 * math.pi * math.floor((angle + math.pi) / (2 * math.pi))
    return float(center[0]), float(center[1]), 2 * float(np.hypot(*d)) * ENLARGE, angle


def sigmoid(x):
    return 1 / (1 + np.exp(-np.clip(x, -60, 60)))


class Detector:
    def __init__(self, session):
        self.s, self.a = session, anchors()
        self.name = session.get_inputs()[0].name

    def people(self, img):
        """[(điểm, ROI)] mọi người thấy được, điểm cao trước."""
        h, w = img.shape[:2]
        big = max(h, w)
        step = max(1, min(4, int(round(big / DET))))
        u, v = grid(DET, step)
        a = pool(sample(img, w / 2 + u * big - 0.5, h / 2 + v * big - 0.5), step)
        out = self.s.run(None, {self.name: ((a - 0.5) * 2).transpose(2, 0, 1)[None].astype(np.float32)})
        box = next(o for o in out if o.shape[-1] == 12)[0]
        score = sigmoid(next(o for o in out if o.shape[-1] == 1)[0, :, 0])
        found = []
        for i in np.argsort(-score):
            if score[i] < MIN_SCORE:
                break
            pts = (box[i, 4:].reshape(4, 2) / DET + self.a[i] - 0.5) * big + (w / 2, h / 2)
            r = roi(pts[0], pts[1])
            if all(np.hypot(r[0] - q[0], r[1] - q[1]) > 0.25 * q[2] for _s, q in found):
                found.append((float(score[i]), r))
        return found


class Pose:
    def __init__(self, session):
        self.s, self.name = session, session.get_inputs()[0].name

    def run(self, img, r):
        cx, cy, size, angle = r
        blob = crop(img, *r)[None].astype(np.float32)
        out = {o.shape[-1] if o.ndim == 2 else -o.ndim - i: o
               for i, o in enumerate(self.s.run(None, {self.name: blob}))}
        lm, world, conf = out[195][0].reshape(39, 5), out[117][0].reshape(39, 3), float(out[1][0, 0])
        c, s = math.cos(angle), math.sin(angle)
        u, v = (lm[:, 0] / POSE - 0.5) * size, (lm[:, 1] / POSE - 0.5) * size
        xy = np.stack([cx + u * c - v * s, cy + u * s + v * c], 1)
        wx = np.stack([world[:, 0] * c - world[:, 1] * s, world[:, 0] * s + world[:, 1] * c,
                       world[:, 2]], 1)
        seen = sigmoid(lm[:, 3:5])
        return conf, np.c_[xy, seen][:33], wx[:33], roi(xy[33], xy[34])


def pick(found, seed):
    """Người cần bám: gần điểm chỉ định nhất, không thì người to nhất."""
    if not found:
        return None
    if seed is not None:
        return min((r for _s, r in found), key=lambda r: math.hypot(r[0] - seed[0], r[1] - seed[1]))
    return max((r for _s, r in found), key=lambda r: r[2])


def plausible(im, r):
    """Người nhận được có chiếm phần lớn vùng máy dò không."""
    span = np.ptp(im[[0, 11, 12, 23, 24, 25, 26, 27, 28], :2], axis=0).max()
    return span > 0.4 * r[2] / ENLARGE


KEY = [11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28]


def trust(image, conf):
    """Độ đáng tin mỗi frame: khớp chính có nhìn thấy / có mặt trong ảnh không."""
    return conf * (image[:, KEY, 2] * image[:, KEY, 3]).mean(1)


def both_ways(frames, det, pose, seed=None, progress=None):
    """Bám xuôi rồi bám ngược, mỗi frame lấy lượt đáng tin hơn.

    Bám theo vùng của frame trước nên frame ĐẦU sai là sai cả đoạn: nhân vật quay
    nghiêng, tay ép sát người từng bị bám vào nửa trên suốt mười mấy frame. Lượt ngược
    tới đoạn đó với vùng đúng sẵn trong tay.
    """
    n = len(frames)
    a = track(frames, det, pose, seed, progress and (lambda i, _n: progress(i, 2 * n)))
    good = np.nonzero(a[2] > 0)[0]
    if len(good) < 2:
        return a
    last = a[0][good[-1], [23, 24], :2].mean(0)
    b = track(frames[::-1], det, pose, (float(last[0]), float(last[1])),
              progress and (lambda i, _n: progress(n + i, 2 * n)))
    b = [x[::-1] for x in b]
    w = np.ones(5) / 5                  # lam muot: khong nhay qua lai giua hai luot
    ta, tb = (np.convolve(np.pad(trust(x[0], x[2]), 2, 'edge'), w, 'valid') for x in (a, b))
    use = tb > ta + 0.02
    for x, y in zip(a, b):
        x[use] = y[use]
    return a


def track(frames, det, pose, seed=None, progress=None):
    n = len(frames)
    image = np.zeros((n, 33, 4), np.float32)
    world = np.zeros((n, 33, 3), np.float32)
    conf = np.zeros(n, np.float32)
    region = None
    for i in range(n):
        img = np.asarray(frames[i])
        for _attempt in range(2):
            fresh = region is None
            if fresh:
                region = pick(det.people(img), seed)
                if region is None:
                    break
                seed = region[:2]
                # vùng từ máy dò còn thô: chạy vài lượt cho khít người rồi mới lấy số.
                # Vùng co lại quá nhiều là đã bám nhầm vào nửa người: giữ vùng của máy dò.
                base = region
                for _k in range(3):
                    c, im, _w, better = pose.run(img, region)
                    if c < MIN_CONF or not plausible(im, base):
                        region = base
                        break
                    region = better
            c, im, wd, nxt = pose.run(img, region)
            if c >= MIN_CONF and (not fresh or plausible(im, base)):
                image[i], world[i], conf[i] = im, wd, c
                region, seed = nxt, nxt[:2]
                break
            region = None
            if fresh:
                break
        if progress:
            progress(i + 1, n)
    return image, world, conf


# khớp Halpe26 -> chỉ số MediaPipe
HALPE = {0: 0, 1: 2, 2: 5, 3: 7, 4: 8, 5: 11, 6: 12, 7: 13, 8: 14, 9: 15, 10: 16, 11: 23, 12: 24, 13: 25,
         14: 26, 15: 27, 16: 28, 20: 31, 21: 32, 24: 29, 25: 30}
MEAN = np.array([123.675, 116.28, 103.53], np.float32)
STD = np.array([58.395, 57.12, 57.375], np.float32)
BW, BH = 288, 384
LOST = 0.3


class Body:
    def __init__(self, session):
        self.s, self.name = session, session.get_inputs()[0].name

    def run(self, img, r):
        """(n khớp, x y tin cậy) trong vùng r = (tâm x, tâm y, cao)."""
        cx, cy, h = r
        w = h * BW / BH
        step = max(1, min(3, int(round(h / BH))))
        u, v = np.meshgrid((np.arange(BW * step) + 0.5) / (BW * step) - 0.5,
                           (np.arange(BH * step) + 0.5) / (BH * step) - 0.5)
        a = sample(img, cx + u * w - 0.5, cy + v * h - 0.5)
        a = a.reshape(BH, step, BW, step, 3).mean((1, 3)) * 255
        blob = ((a - MEAN) / STD).transpose(2, 0, 1)[None].astype(np.float32)
        x, y = self.s.run(None, {self.name: blob})
        score = np.minimum(x.max(2), y.max(2))[0]
        return np.c_[cx + (x.argmax(2)[0] / 2 / BW - 0.5) * w,
                     cy + (y.argmax(2)[0] / 2 / BH - 0.5) * h, score]


def box(k):
    q = k[k[:, 2] > LOST, :2] if (k[:, 2] > LOST).sum() >= 6 else k[:, :2]
    a, b = q.min(0), q.max(0)
    c = (a + b) / 2
    return float(c[0]), float(c[1]), max(float(b[1] - a[1]), float(b[0] - a[0]) * BH / BW, 8.0) * 1.25


def follow(frames, det, body, seed, progress=None):
    """Bám một người: vùng của frame sau lấy từ khớp frame trước."""
    n = len(frames)
    out = np.zeros((n, 26, 3), np.float32)
    region = None
    for i in range(n):
        img = np.asarray(frames[i])
        for _attempt in range(2):
            fresh = region is None
            if fresh:
                r = pick(det.people(img), seed)
                if r is None:
                    break
                region = r[0], r[1], 0.85 * r[2]
                for _k in range(2):
                    region = box(body.run(img, region))
            k = body.run(img, region)
            if k[:, 2].mean() >= LOST:
                out[i], region = k, box(k)
                seed = region[:2]
                break
            region = None
            if fresh:
                break
        if progress:
            progress(i + 1, n)
    # bám nhầm nửa người ở đoạn đầu: đi ngược từ frame chắc nhất, tới khi hai lượt trùng nhau
    score = out[:, :, 2].mean(1)
    top, same = int(score.argmax()), 0
    if score[top] <= 0:
        return out
    region = box(out[top])
    for i in range(top - 1, -1, -1):
        k = body.run(np.asarray(frames[i]), region)
        if k[:, 2].mean() < LOST:
            break
        same = same + 1 if np.abs(k[:, :2] - out[i, :, :2]).max() < 0.03 * region[2] else 0
        region = box(k)
        if k[:, 2].mean() > score[i]:
            out[i] = k
        if same > 10 and i > 20 and score[:i].min() > 0.8 * np.median(score):
            break
    return out


LEGS = [13, 15, 20, 22, 24], [14, 16, 21, 23, 25]
ARMS = [7, 9], [8, 10]


def unswap(k):
    """Gỡ chỗ nhầm trái / phải: chọn cách gán để quỹ đạo từng chi mượt nhất.

    Hai chân bắt chéo thì chỉ vị trí không phân biệt được, phải xét cả vận tốc. Không
    có lý do gì về chuyển động thì giữ kết quả của mô hình (`stay`).
    """
    k, n = k.copy(), len(k)
    if n < 3:
        return k
    ok = k[:, :, 2].max(1) > 0
    unit = max(float(np.median(np.ptp(k[ok][:, :, 1], axis=1))), 1.0) / 250 if ok.any() else 1.0
    for L, R in (LEGS, ARMS):
        X = np.stack([k[:, L + R, :2], k[:, R + L, :2]]) / unit
        stay = 0.75 * len(L)
        cost = np.full((2, 2), 0.0)
        for b in (0, 1):
            for c in (0, 1):
                cost[b, c] = 0.3 * np.abs(X[c, 1] - X[b, 0]).sum() + stay * (b + c)
        back = np.zeros((n, 2, 2), int)
        for i in range(2, n):
            new = np.zeros((2, 2))
            for b in (0, 1):
                for c in (0, 1):
                    step = [cost[a, b] + np.minimum(np.abs(X[c, i] - 2 * X[b, i - 1] + X[a, i - 2]), 60).sum()
                            for a in (0, 1)]
                    back[i, b, c] = int(np.argmin(step))
                    new[b, c] = min(step) + 0.3 * np.minimum(np.abs(X[c, i] - X[b, i - 1]), 60).sum() + stay * c
            cost = new
        b, c = np.unravel_index(int(cost.argmin()), (2, 2))
        s = [c, b]
        for i in range(n - 1, 1, -1):
            b, c = back[i, b, c], b
            s.append(b)
        s = np.array(s[::-1]).astype(bool)
        old = k[s][:, R + L]
        tmp = k[s]
        tmp[:, L + R] = old
        k[s] = tmp
    return k


def to33(k, hands=None):
    """Khớp Halpe26 -> bố cục 33 khớp. `hands`: kết quả BlazePose cho ngón tay."""
    out = np.zeros((len(k), 33, 4), np.float32)
    for a, b in HALPE.items():
        out[:, b, :2] = k[:, a, :2]
        out[:, b, 2:] = k[:, a, 2:3]
    for s in (0, 1):
        e, w = out[:, 13 + s, :2], out[:, 15 + s, :2]
        tip = w + 0.35 * (w - e)
        if hands is not None:
            m = hands[:, [17 + s, 19 + s], :2].mean(1) - hands[:, 15 + s, :2]
            near = np.linalg.norm(hands[:, 15 + s, :2] - w, axis=1) < 0.6 * np.linalg.norm(w - e, axis=1) + 2
            tip = np.where(near[:, None], w + m, tip)
        for j in (17 + s, 19 + s):
            out[:, j, :2], out[:, j, 2:] = tip, out[:, 15 + s, 2:]
    return out


def search(det, img):
    """[ROI] mọi người thấy được. Hai người cùng khung, dò cả ảnh có khi chỉ ra một: dò thêm từng nửa."""
    w = img.shape[1]
    found = [r for _s, r in det.people(img)]
    for x0, x1 in ((0, w // 2), (w - w // 2, w)):
        for _s, r in det.people(img[:, x0:x1]):
            r = (r[0] + x0,) + tuple(r[1:])
            if all(abs(r[0] - q[0]) > 0.3 * max(r[2], q[2]) for q in found):
                found.append(r)
    return found


class Wide:
    """Máy dò cho video nhiều người: bám lại đúng người, không nhảy sang người dễ thấy hơn."""

    def __init__(self, det):
        self.det = det

    def people(self, img):
        return [(1.0, r) for r in search(self.det, img)]


def two(det, frames):
    """Vị trí (người chính, người thứ hai hoặc None)."""
    seen = []
    for i in range(0, len(frames), max(1, len(frames) // 12)):
        found = sorted(search(det, np.asarray(frames[i])), key=lambda r: -r[2])
        if found:
            a = found[0]
            seen.append((a, next((b for b in found[1:] if b[2] > 0.5 * a[2] and abs(b[0] - a[0]) > 0.25 * a[2]), None)))
    if not seen:
        return None, None
    # thoáng thấy một lần là bóng hoặc đồ vật, không phải góc quay thứ hai
    both = [x for x in seen if x[1] is not None]
    return both[0] if len(both) > 0.4 * len(seen) else (seen[0][0], None)


def thumbs(frames, gy=18, gx=32):
    """Ảnh xám thu nhỏ của mọi frame, 0..1."""
    h, w = frames[0].shape[:2]
    sy, sx = max(1, h // gy), max(1, w // gx)
    gy, gx = h // sy, w // sx
    return np.stack([np.asarray(f)[:gy * sy, :gx * sx].astype(np.float32).mean(2)
                     .reshape(gy, sy, gx, sx).mean((1, 3)) / 255 for f in frames])


def shots(T, k=None):
    """Số thứ tự cảnh của mỗi frame, -1 là đang chuyển cảnh (mờ dần). `T`: thumbs, `k`: khớp Halpe.

    Nhìn trên HÌNH: góc người đo từ 3D đổi đột ngột có khi chỉ là bộ nhận khớp nhầm.
    """
    n = len(T)
    out = np.zeros(n, int)
    if n < 3:
        return out
    mean = np.median(T, axis=(1, 2))
    usual = float(np.median(mean))
    fade = np.abs(mean - usual) > 0.06
    i = 0
    while i < n:                                    # sáng tối lệch ít là đèn / nền đổi, không phải mờ dần
        j = i
        while j < n and fade[j] == fade[i]:
            j += 1
        if fade[i] and (np.abs(mean[i:j] - usual).max() < 0.15 or j - i > 60):
            fade[i:j] = False
        i = j
    d = np.abs(np.diff(T, axis=0)).mean((1, 2))
    jump = np.zeros(n - 1)
    if k is not None:
        ok = (k[:, :, 2].mean(1) > LOST)
        tall = max(float(np.median(np.ptp(k[ok][:, :, 1], axis=1))), 1.0) if ok.any() else 1.0
        q = k[:, :, :2] - k[:, 11:13, :2].mean(1, keepdims=True)
        jump = np.abs(np.diff(q, axis=0)).mean((1, 2)) / tall * (ok[1:] & ok[:-1])
    near = lambda a, i: float(np.median(np.delete(a[max(0, i - 8):i + 9], min(i, 8))))
    now = 0
    for i in range(1, n):
        a, b = d[i - 1], near(d, i - 1)
        hard = a > max(0.1, 4 * b) or (a > max(0.02, 5 * b) and jump[i - 1] > max(0.05, 4 * near(jump, i - 1)))
        if not fade[i] and (hard or fade[i - 1]):
            now += 1
        out[i] = now
    out[fade] = -1
    return out


def recognize(frames, det, pose, body, seed=None, progress=None):
    n = len(frames)
    a, b = two(det, frames)
    if a is None:
        return dict(image=np.zeros((n, 33, 4), np.float32), world=np.zeros((n, 33, 3), np.float32),
                    conf=np.zeros(n, np.float32), shot=np.zeros(n, int))
    T = thumbs(frames)
    many = b is not None
    say = lambda k: (lambda i, m: progress(int((k + i / m) * n), (4 if many else 2) * n)) if progress else None
    if many:
        det = Wide(det)

    def one(seed, k):
        raw = follow(frames, det, body, seed, say(k))
        image, world, conf = both_ways(frames, det, pose, seed, say(k + 1))
        seen = raw[:, :, 2].mean(1)
        none = conf <= 0
        out = to33(unswap(raw), None if none.all() else image)
        if none.any() and not none.all():          # chiều sâu: nội suy chỗ BlazePose mất dấu
            t, g = np.arange(n), np.nonzero(~none)[0]
            world = np.stack([np.interp(t, g, c[g]) for c in world.reshape(n, -1).T], 1).reshape(n, 33, 3)
        return raw, out, world.astype(np.float32), seen

    raw, image, world, seen = one(seed or a[:2], 0)
    shot = shots(T, raw)
    conf = np.where((seen > 0) & (shot >= 0), np.minimum(seen + 0.2, 1), 0)
    res = dict(image=image, world=world, conf=conf, shot=shot)
    if many:
        _raw, image2, world2, seen2 = one(b[:2], 2)
        if (seen2 > 0).mean() > 0.8:
            res.update(image2=image2, world2=world2)
    return res


def main(path):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    sys.path.insert(0, cfg["lib"])
    import onnxruntime as ort
    opt = ort.SessionOptions()
    opt.log_severity_level = 3
    make = lambda p: ort.InferenceSession(p, opt, providers=["CPUExecutionProvider"])
    frames = np.load(cfg["frames"], mmap_mode="r")
    res = recognize(frames, Detector(make(cfg["detector"])), Pose(make(cfg["pose"])),
                    Body(make(cfg["body"])), cfg.get("seed"), lambda a, b: print("P", a, b, flush=True))
    np.savez(cfg["out"], **res)
    print("DONE", int((res["conf"] > 0).sum()), len(frames), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
