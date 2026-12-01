"""Khớp người lấy từ video -> tư thế rig -> block out.

Hệ trục: khớp đổi về hệ Blender, nhân vật nhìn -Y, bên TRÁI nhân vật là +X. Người
trong video quay mặt về máy thì ra đúng hướng đó. Góc máy của từng cảnh đo từ chính
khớp (`heading_of`), nhân vật luôn nhìn -Y; `heading` chỉ để ép góc khi test.

Chỉ lấy HƯỚNG của từng đoạn chi, độ dài lấy của rig: tỉ lệ nhân vật khác người mẫu
thế nào cũng không co giãn. Chân ra IK (bàn chân + pole), tay ra FK.

Đo trên video có đáp án (nhân vật hoạt hình, ba góc quay): khớp 2D lệch 1-3% khung
hình, nhưng hướng 3D thô lệch trung bình 21 độ, trong đó thân ngả trước ~20 độ và
cẳng chân ~22 độ là sai số CỐ ĐỊNH kể cả khi đứng thẳng -- nên mới có bước chuẩn
theo một frame đứng thẳng (`neutral`).
"""

import math

import numpy as np
from mathutils import Matrix, Quaternion, Vector

from . import compat, rigdef, videohead as VH

# chỉ số khớp MediaPipe
NOSE, EAR_L, EAR_R = 0, 7, 8
SH, EL, WR = {'L': 11, 'R': 12}, {'L': 13, 'R': 14}, {'L': 15, 'R': 16}
PINKY, INDEX = {'L': 17, 'R': 18}, {'L': 19, 'R': 20}
HIP, KNEE, ANK = {'L': 23, 'R': 24}, {'L': 25, 'R': 26}, {'L': 27, 'R': 28}
HEEL, TOE = {'L': 29, 'R': 30}, {'L': 31, 'R': 32}
BODY = [11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28]

DEFAULTS = dict(heading=None, off=(), smooth=1.0, neutral='AUTO', neutral_frame=0, depth=1.0,
                cycle=False, cycle_len=24, mirror=True, dual=True, scene_fps=24.0, move=True, jump=False, lock=True, hands=True, head=True, head_full=False, arms=True, legs=True)


# ------------------------------------------------------------ dọn dữ liệu

def fill(a, ok):
    """Nội suy qua những frame mất dấu."""
    if ok.all() or not ok.any():
        return a.copy()
    t = np.arange(len(a))
    flat = a.reshape(len(a), -1)
    out = np.stack([np.interp(t, t[ok], flat[ok, j]) for j in range(flat.shape[1])], 1)
    return out.reshape(a.shape)


def median3(a):
    p = np.concatenate([a[:1], a, a[-1:]])
    return np.median(np.stack([p[:-2], p[1:-1], p[2:]]), axis=0)


def gauss(a, sigma):
    if sigma <= 0 or len(a) < 2:
        return a
    r = int(3 * sigma + 1)
    t = np.arange(-r, r + 1)
    w = np.exp(-t * t / (2 * sigma * sigma))
    w /= w.sum()
    p = np.pad(a, [(r, r)] + [(0, 0)] * (a.ndim - 1), 'edge')
    return np.stack([np.tensordot(w, p[i:i + 2 * r + 1], 1) for i in range(len(a))])


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def pixel_scale(image, world):
    """Pixel trên mét: khớp hình 2D với khớp 3D."""
    a = image[:, BODY, :2] - image[:, BODY, :2].mean(1, keepdims=True)
    b = world[:, BODY, :2] - world[:, BODY, :2].mean(1, keepdims=True)
    k = (a * b).sum((1, 2)) / np.maximum((b * b).sum((1, 2)), 1e-9)
    return float(np.median(k[k > 0])) if (k > 0).any() else 1.0


def rotz(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])


def arc(a, b):
    """Ma trận xoay ngắn nhất từ vector a sang b."""
    return np.array(Vector(a).rotation_difference(Vector(b)).to_matrix())


def joints(track, st):
    """(khớp 3D hệ Blender (n,33,3), điểm giữa háng trên ảnh tính bằng mét (n,2))."""
    ok = track['conf'] > 0
    if ok.sum() < 2:
        raise ValueError("Không nhận được người trong đoạn video này")
    image = gauss(median3(fill(track['image'][:, :, :2].astype(float), ok)), st['smooth'])
    world = gauss(median3(fill(track['world'].astype(float), ok)), st['smooth'])
    k = pixel_scale(image, world)
    # x, y lấy từ ẢNH (đo được, lệch 1-3% khung hình); chỉ chiều sâu là đoán
    c = 0.5 * (image[:, 23] + image[:, 24])
    P = np.concatenate([(image - c[:, None]) / k, world[:, :, 2:] * st['depth']], 2)
    P = np.stack([P[..., 0], P[..., 2], -P[..., 1]], -1)
    R = rotz(st['heading'])
    return P @ R.T, np.stack([c[:, 0], -c[:, 1]], 1) / k


# ------------------------------------------------------------ hai góc quay

def view_of(image, ok):
    """('FRONT' / 'BACK' / 'SIDE' / None, hướng nhìn trên ảnh +1 phải -1 trái)."""
    a = image[ok][:, :, :2].astype(float)
    trunk = np.median(np.linalg.norm(a[:, [11, 12]].mean(1) - a[:, [23, 24]].mean(1), axis=1))
    wide = np.median(a[:, 11, 0] - a[:, 12, 0]) / max(trunk, 1e-6)
    toe = np.median((a[:, [31, 32], 0] - a[:, [29, 30], 0]).mean(1))
    nose = np.median(a[:, NOSE, 0] - a[:, [EAR_L, EAR_R], 0].mean(1))
    look = 1 if toe + nose > 0 else -1
    if abs(wide) > 0.6:
        return ('FRONT' if wide > 0 else 'BACK'), look
    return ('SIDE', look) if abs(wide) < 0.42 else (None, look)


def yaw_of(world):
    """Hướng người quay trước máy (radian mỗi frame), từ đường vai + đường hông 3D."""
    W = np.stack([world[..., 0], world[..., 2], -world[..., 1]], -1).astype(float)
    x = unit(W[:, 11] - W[:, 12]) + unit(W[:, 23] - W[:, 24])
    return np.arctan2(x[:, 1], x[:, 0])


def heading_of(track):
    """Góc máy (radian) của một cảnh: xoay người đi chừng ấy thì nhân vật nhìn -Y."""
    ok = track['conf'] > 0
    y = yaw_of(track['world'])[ok]
    mean = math.atan2(np.sin(y).mean(), np.cos(y).mean())
    h = -(mean + float(np.median((y - mean + math.pi) % (2 * math.pi) - math.pi)))
    # nhìn nghiêng thì mũi và mũi chân trên ảnh nói chắc hơn 3D người quay về bên nào
    kind, look = view_of(track['image'], ok)
    if kind == 'SIDE' and math.sin(h) * look > 0.5:
        h = -h
    h = (h + math.pi) % (2 * math.pi) - math.pi
    # 3D đo góc nghiêng hụt (90 ra 73-81): chạy ngang khung mà cỡ không đổi thì chắc là 90,
    # vai trên ảnh hẹp và đã gần 90 thì cũng vậy
    a = track['image'][ok][:, :, :2].astype(float)
    tall = np.linalg.norm(a[:, [11, 12]].mean(1) - a[:, [23, 24]].mean(1), axis=1)
    k = max(3, len(a) // 5)
    size = np.median(tall[-k:]) / max(np.median(tall[:k]), 1e-6)
    hip = a[:, [23, 24], 0].mean(1)
    run = abs(np.median(hip[-k:]) - np.median(hip[:k])) / max(float(np.median(tall)), 1e-6)
    if (run > 4 and 0.85 < size < 1.18 and 45 < abs(math.degrees(h)) < 135) or \
            (kind == 'SIDE' and 75 < abs(math.degrees(h)) < 105):
        h = math.copysign(math.pi / 2, h)
    return h


def part_of(track, a, b):
    n = len(track['conf'])
    return {k: v[a:b] if isinstance(v, np.ndarray) and v.ndim and len(v) == n else v for k, v in track.items()}


def scenes(track):
    """[(đầu, cuối)] các cảnh: chỗ cắt, chỗ chuyển mờ và chỗ người ra khỏi khung đều là ranh giới."""
    ok = track['conf'] > 0
    n = len(ok)
    shot = np.asarray(track.get('shot', np.zeros(n, int)))
    gap = max(8, int(0.4 * float(track.get('fps', 24.0))))
    out, i = [], 0
    while i < n:
        j = i
        while j < n and shot[j] == shot[i]:
            j += 1
        if shot[i] >= 0:
            see = np.nonzero(ok[i:j])[0] + i
            for s in np.split(see, np.nonzero(np.diff(see) > gap)[0] + 1):
                if len(s) >= 8:
                    out.append((int(s[0]), int(s[-1]) + 1))
        i = j
    return out


def views_text(track):
    """Tên góc quay của một cảnh, cho giao diện."""
    two = pair(track)
    if two:
        return "hai góc: trước + bên %s" % ("phải" if two[2] > 0 else "trái")
    d = int(round(math.degrees(heading_of(track))))
    a, side = abs(d), "trái" if d > 0 else "phải"
    name = ("trước mặt" if a < 20 else "chéo trước, bên " + side if a < 65 else "bên " + side if a < 115
            else "chéo sau, bên " + side if a < 160 else "sau lưng")
    return "%s (%d°)" % (name, a)


def pair(track):
    """(ảnh nhìn trước, ảnh nhìn nghiêng, hướng nghiêng), None nếu không đủ hai góc."""
    b = track.get('image2')
    if b is None:
        return None
    ok = (track['conf'] > 0) & (b[:, :, 2].max(1) > 0)
    if ok.sum() < 2:
        return None
    va, la = view_of(track['image'], ok)
    vb, lb = view_of(b, ok)
    if va == 'FRONT' and vb == 'SIDE':
        return track['image'], b, lb
    if va == 'SIDE' and vb == 'FRONT':
        return b, track['image'], la
    return None


SIDES = [(13, 14), (15, 16), (17, 18), (19, 20)], [(25, 26), (27, 28), (29, 30), (31, 32)]


def joints_dual(track, st, views):
    """Khớp 3D đo từ hai góc vuông nhau: ngang lấy ở góc trước, sâu lấy ở góc nghiêng."""
    front, side, look = views
    got = []
    for im in (front, side):
        ok = (im[:, :, 2].max(1) > 0)
        a = gauss(median3(fill(im[:, :, :2].astype(float), ok)), st['smooth'])
        tall = np.median(a[:, [27, 28], 1].mean(1) - a[:, [11, 12], 1].mean(1))
        got.append(a * (1.2 / max(tall, 1e-6)))
    f, s = got
    for group, (l, r) in zip(SIDES, ((15, 16), (27, 28))):
        # góc nghiêng có thể nhầm trái phải cả đoạn, góc trước thì không
        u, v = f[:, l, 1] - f[:, r, 1], s[:, l, 1] - s[:, r, 1]
        u, v = u - u.mean(), v - v.mean()
        if u @ v < -0.3 * math.sqrt((u @ u) * (v @ v) + 1e-12):
            for a, b in group:
                s[:, [a, b]] = s[:, [b, a]]
    cf, cs = f[:, [23, 24]].mean(1), s[:, [23, 24]].mean(1)
    f, s = f - cf[:, None], s - cs[:, None]
    z = -(0.35 * f[..., 1] + 0.65 * s[..., 1])
    z[:, 25:] = -s[:, 25:, 1]          # chân bước ra trước trông thấp đi ở góc trước
    P = np.stack([f[..., 0], -look * s[..., 0], z], -1)
    # hai háng sát nhau ở góc nghiêng, khớp bị kéo theo đùi: hông xoay gấp mấy lần thật
    P[:, [23, 24], 1] *= 0.4
    ear = P[:, [EAR_L, EAR_R], 1].mean(1, keepdims=True)          # tai bên kia bị đầu che
    P[:, [EAR_L, EAR_R], 1] = ear + 0.3 * (P[:, [EAR_L, EAR_R], 1] - ear)
    return P, np.stack([cf[:, 0], -cs[:, 1], -look * cs[:, 0]], 1)


# ------------------------------------------------------------ chu kỳ

def period(P):
    """(chu kỳ tính bằng frame, tín hiệu chính) hoặc None nếu không lặp lại."""
    n = len(P)
    X = P[:, BODY].reshape(n, -1)
    X = X - gauss(X, n / 6)[...]
    u, w, _v = np.linalg.svd(X, full_matrices=False)
    sig = gauss(u[:, 0] * w[0], 1.5)
    best = None
    power = (X * X).sum(1)
    # tương quan trên cả tư thế: nửa chu kỳ bước (trái / phải đổi vai) không bị nhận nhầm
    ac = np.zeros(n)
    for l in range(6, int(n * 0.6)):
        ac[l] = 2 * (X[:-l] * X[l:]).sum() / max(power[:-l].sum() + power[l:].sum(), 1e-12)
    top = [l for l in range(7, int(n * 0.6) - 1) if ac[l] >= ac[l - 1] and ac[l] > ac[l + 1] and ac[l] > 0.5]
    for l in top:
        if ac[l] > 0.85 * max(ac[t] for t in top):
            best = l
            break
    return None if best is None else (best, sig)


MIRROR = list(range(33))
for _a, _b in [(1, 4), (2, 5), (3, 6), (7, 8), (9, 10)] + [(_k, _k + 1) for _k in range(11, 32, 2)]:
    MIRROR[_a], MIRROR[_b] = _b, _a


def mirrored(P, mid):
    return P[:, MIRROR] * (-1, 1, 1), mid * ((-1, 1, 1) if mid.shape[1] == 3 else (-1, 1))


def turn(P, mid, N=48):
    """Gộp mọi chu kỳ của một cảnh thành một vòng N bước. Trả về (P, mid, thông tin).

    Sai số của bộ nhận khớp mỗi chu kỳ mỗi khác, lấy trung vị là triệt đi: đây là thứ
    thay cho việc sửa khớp từng frame.
    """
    got = period(P)
    if got is None:
        raise ValueError("Không thấy chuyển động lặp lại trong đoạn này: tắt Gộp chu kỳ, "
                         "hoặc chọn đoạn dài ít nhất hai vòng")
    T, sig = got
    s = sig - np.median(sig)
    up = [i for i in range(1, len(s)) if s[i - 1] < 0 <= s[i]]
    marks = [i - 1 + s[i - 1] / (s[i - 1] - s[i]) for i in up]
    spans = [(a, b) for a in marks for b in marks if 0.78 * T < b - a < 1.22 * T]
    if not spans:
        k = int((len(s) - 1) // T)
        spans = [(j * T, (j + 1) * T) for j in range(k)]
    if not spans:
        raise ValueError("Đoạn này chưa đủ một chu kỳ trọn vẹn")
    first = spans[0][0]
    amp = np.array([np.ptp(s[int(a):int(b) + 1]) for a, b in spans])
    spans = [x for x, a in zip(spans, amp) if a > 0.75 * np.median(amp)]
    A = np.concatenate([P.reshape(len(P), -1), mid], 1)
    t = np.arange(len(A))
    loops, ramp = [], (np.arange(N) / N)[:, None]
    for a, b in spans:
        at = a + (b - a) * np.arange(N + 1) / N
        c = np.stack([np.interp(at, t, q) for q in A.T], 1)
        loops.append(c[:N] - (c[N] - c[0]) * ramp)
    L = np.stack(loops)
    L[:, :, 99:] -= L[:, :, 99:].mean(1, keepdims=True)
    base = np.median(L, 0)
    err = np.sqrt(((L - base) ** 2).mean((1, 2)))
    keep = err <= 1.8 * np.median(err) + 1e-9
    base = np.median(L[keep], 0)
    T = float(np.median([b - a for a, b in spans]))
    return base[:, :99].reshape(N, 33, 3), base[:, 99:], dict(count=int(keep.sum()), period=T, start=first)


def spread_of(Q):
    X = Q - 0.5 * (Q[:, 23:24] + Q[:, 24:25])
    return (X - X.mean(0))[:, BODY]


def merge(parts, N, fps=24.0):
    """Gộp vòng của các cảnh quay cùng một động tác. Trả về (P, mid, thông tin, [(cảnh, vòng)]).

    Mỗi góc máy chỉ đo chắc hai chiều nằm trên ảnh: cảnh nghiêng góp chiều trước sau,
    cảnh chính diện góp chiều ngang. Cảnh không giống (động tác khác) thì không gộp.
    """
    got, error = [], None
    for p in parts:
        try:
            got.append((p,) + turn(p['P'], p['mid'], N))
        except ValueError as e:
            error = e
    if not got:
        raise error
    got.sort(key=lambda g: -g[3]['count'] * g[3]['period'])
    base = got[0]
    X = spread_of(base[1])
    use = [(base[0], base[1], base[3], 0)]
    for g in got[1:]:
        Y = spread_of(g[1])
        r = [float((X * np.roll(Y, -s, 0)).sum()) for s in range(N)]
        s = int(np.argmax(r))
        if r[s] > 0.8 * math.sqrt(float((X * X).sum() * (Y * Y).sum())) and \
                abs(g[3]['period'] / base[3]['period'] - 1) < 0.25:
            use.append((g[0], g[1], g[3], s))
    Q, total = np.zeros_like(base[1]), np.zeros(3)
    for p, q, info, s in use:
        c, d = math.cos(p['heading']) ** 2, math.sin(p['heading']) ** 2
        w = (np.ones(3) if p['dual'] else np.array([c + 0.1, d + 0.1, 1.0])) * info['count']
        hip = 0.5 * (q[:, 23:24] + q[:, 24:25])
        Q += np.roll(q - hip, -s, 0) * w
        total += w
    info = dict(base[3], count=sum(u[2]['count'] for u in use))
    return Q / total, base[2], info, [(u[0], dict(u[2], start=u[2]['start'] + u[3] * u[2]['period'] / N)) for u in use]


def finish(Q, m, info, N=48, mirror=True):
    """Cân hai bên, làm mượt theo vòng, đặt frame đầu. Trả về (P, mid, thông tin, số bước đã dời)."""
    # đi / chạy: nửa vòng sau là ảnh gương của nửa vòng đầu
    same, m2 = mirrored(Q, m)
    same, m2 = np.roll(same, -N // 2, 0), np.roll(m2, -N // 2, 0)
    d = lambda X: (X - X.mean(0))[:, BODY]
    u, v = d(Q), d(same)
    r = float((u * v).sum() / max(math.sqrt((u * u).sum() * (v * v).sum()), 1e-12))
    gait = r > 0.8
    if gait and mirror:
        Q, m = 0.5 * (Q + same), 0.5 * (m + m2)
    # mượt theo vòng (bỏ các hoạ âm cao) rồi đặt frame đầu vào lúc chân trái bước dài nhất
    F = np.fft.rfft(np.concatenate([Q.reshape(N, -1), m], 1), axis=0)
    F[9:] = 0
    A = np.fft.irfft(F, N, axis=0)
    shift = 0
    if gait:
        w = A[:, :99].reshape(N, 33, 3)
        shift = int(np.argmin(w[:, 27, 1] - w[:, 28, 1]))
        A = np.roll(A, -shift, 0)
    return A[:, :99].reshape(N, 33, 3), A[:, 99:], dict(info, gait=gait, same=r), shift


def frame_of(x, up):
    """Khung xoay (n,3,3), cột = trục: x theo `x`, z gần `up` nhất. Đứng yên = đơn vị."""
    x = unit(x)
    z = unit(up - (up * x).sum(-1, keepdims=True) * x)
    return np.stack([x, np.cross(z, x), z], -1)


def yaw_frame(P):
    """Hướng người quay (chỉ quanh trục đứng), từ đường hông + đường vai."""
    x = unit(P[:, 23] - P[:, 24]) + unit(P[:, 11] - P[:, 12])
    x[:, 2] = 0
    up = np.zeros_like(x)
    up[:, 2] = 1
    return frame_of(x, up)


def find_neutral(P):
    """Frame đứng thẳng nhất, None nếu cả đoạn không có lúc nào đứng thẳng."""
    down = np.array([0, 0, -1.0])
    score = np.zeros(len(P))
    for s in 'LR':
        for a, b in ((HIP, KNEE), (KNEE, ANK)):
            d = P[:, b[s]] - P[:, a[s]]
            d = d.copy()
            d[:, 1] = 0                       # chỉ tin mặt phẳng ảnh
            score = np.maximum(score, np.degrees(np.arccos(np.clip(unit(d) @ down, -1, 1))))
    tall = P[:, [11, 12], 2].mean(1) - P[:, [27, 28], 2].min(1)
    side = np.abs(P[:, 27, :] - P[:, 28, :])[:, 2]
    ok = (score < 14) & (tall > 0.93 * np.percentile(tall, 95)) & (side < 0.06)
    if not ok.any():
        return None
    cost = score - 60 * (tall / tall.max())
    cost[~ok] = 1e9
    return int(np.argmin(cost))


def calibrate(P, ref, heading=0.0):
    """Bù sai số cố định: ở frame `ref` thân và hai chân coi như thẳng đứng.

    Bù trong hệ quay theo người, nên người xoay hướng nào vẫn đúng. Chỉ đổi CHIỀU
    SÂU: hai chiều nằm trên ảnh là đo được, xoay chúng theo là ngồi xuống mà hông
    vẫn ở trên cao.
    """
    seen = P
    P = P.copy()
    Y = yaw_frame(P)
    span = slice(max(0, ref - 1), ref + 2)
    local = lambda v: np.einsum('nji,nj->ni', Y, v)
    back = lambda v: np.einsum('nij,nj->ni', Y, v)
    hip = 0.5 * (P[:, 23] + P[:, 24])
    body = local(0.5 * (P[:, 11] + P[:, 12]) - hip)
    C = arc(body[span].mean(0), (0, 0, 1))
    upper = [i for i in range(23)]
    for i in upper:
        P[:, i] = hip + back(local(P[:, i] - hip) @ C.T)
    for s in 'LR':
        a, b, c = HIP[s], KNEE[s], ANK[s]
        thigh, shin = local(P[:, b] - P[:, a]), local(P[:, c] - P[:, b])
        feet = {i: P[:, i] - P[:, c] for i in (HEEL[s], TOE[s])}
        Ct, Cs = arc(thigh[span].mean(0), (0, 0, -1)), arc(shin[span].mean(0), (0, 0, -1))
        P[:, b] = P[:, a] + back(thigh @ Ct.T)
        P[:, c] = P[:, b] + back(shin @ Cs.T)
        for i, d in feet.items():
            P[:, i] = P[:, c] + d
    side = np.array([math.cos(heading), math.sin(heading), 0.0])
    away = np.array([-side[1], side[0], 0.0])
    return seen + ((P - seen) @ away)[..., None] * away


# ------------------------------------------------------------ tư thế rig

def spine_chain(rig):
    """[xương thân] từ dưới lên, xương cổ, xương đầu."""
    B = rig.data.bones
    head = "Head" if "Head" in B else None
    up = []
    b = B.get(head) if head else None
    while b is not None:
        up.append(b.name)
        b = b.parent
    up.reverse()
    neck = [n for n in up if n.startswith("Neck")]
    trunk = [n for n in up if n.startswith("Spine")]
    return trunk, neck, head


def slerp(A, B, t):
    """Nội suy hai khung xoay (3,3)."""
    q = Matrix(A.tolist()).to_quaternion().slerp(Matrix(B.tolist()).to_quaternion(), t)
    return np.array(q.to_matrix())


class Rest:
    """Số đo tư thế nghỉ của rig (hệ armature)."""

    def __init__(self, rig):
        self.rig = rig
        B = rig.data.bones
        self.limbs = {(l.kind, l.side): l for l in rigdef.limbs_for(rig) if l.inst == 1}
        if ('LEG', 'L') not in self.limbs or ('LEG', 'R') not in self.limbs:
            raise ValueError("%s không đủ hai chân theo quy ước Rig Tẩm Hành" % rig.name)
        self.h = {n: np.array(B[n].head_local) for n in (b.name for b in B)}
        self.t = {n: np.array(B[n].tail_local) for n in (b.name for b in B)}
        self.hips = next(n for n in ("Hip_Master", "Hips") if n in B)
        l = self.limbs['LEG', 'L']
        self.thigh = np.linalg.norm(self.h[l.deform[1]] - self.h[l.deform[0]])
        self.shin = np.linalg.norm(self.h[l.deform[2]] - self.h[l.deform[1]])
        self.leg = self.thigh + self.shin

    def seg(self, limb, i):
        a, b = limb.deform[i], limb.deform[i + 1] if i < 2 else None
        v = (self.h[b] if b else self.t[a]) - self.h[a]
        return v, float(np.linalg.norm(v))


LOOP = 48


def solve(track, rig, st=None):
    """Tính tư thế mọi frame. Trả về dict:

    rot {xương: (n,3,3) xoay trong hệ armature so với lúc nghỉ}, hips (n,3) dời hông,
    foot {bên: (n,3)} vị trí cổ chân, pole {bên: (n,3)}, joint (n,k,3) để tìm pose
    chính, contact {bên: (n,) bool}, neutral, P (khớp đã chuẩn).
    """
    st = dict(DEFAULTS, **(st or {}))
    parts = prepare(track, st)
    found = next((p['ref'] for p in parts if p['ref'] is not None), None)
    frames = np.concatenate([np.arange(*p['span']) for p in parts])
    views, loop, acts = all(p['dual'] for p in parts), None, None
    faced = all(p['H'] is not None for p in parts)
    if st['cycle']:
        P, mid, loop, used = merge(parts, LOOP)
        P, mid, loop, shift = finish(P, mid, loop, LOOP, st['mirror'])
        loop['scenes'] = len(used)
        faced = all(p['H'] is not None for p, _i in used)
        if faced and st['head_full']:
            acts = _acting(used, shift)
        # ba vòng liền nhau rồi lấy vòng giữa: chỗ nối không bị lệch vì làm mượt
        P, mid = np.tile(P, (3, 1, 1)), np.tile(mid, (3, 1))
        if st['cycle_len'] > 0:
            length = float(st['cycle_len'])
        else:
            length = loop['period'] / max(float(track.get('fps', 24.0)), 1.0) * st['scene_fps']
        track = dict(track, fps=LOOP / max(length, 1.0) * st['scene_fps'])
        st['smooth'] = 0.0
    else:
        P = np.concatenate([p['P'] for p in parts])
        mid, at = [], np.zeros(3)
        for p in parts:                               # cảnh sau đi tiếp từ chỗ cảnh trước dừng
            mid.append(p['mid'] + (at - p['mid'][0]) * (1, 0, 1))
            at = mid[-1][-1]
        mid = np.concatenate(mid)
    n = len(P)
    R = Rest(rig)
    trunk, neck, head = spine_chain(rig)
    hip_mid = 0.5 * (P[:, 23] + P[:, 24])
    up = 0.5 * (P[:, 11] + P[:, 12]) - hip_mid
    chest = frame_of(P[:, 11] - P[:, 12], up)
    z = np.zeros_like(up)
    z[:, 2] = np.linalg.norm(up, axis=1)
    pelvis = frame_of(P[:, 23] - P[:, 24], 0.65 * z + 0.35 * up)
    rot = {R.hips: pelvis}
    for k, name in enumerate(trunk):
        t = (k + 1) / len(trunk)
        rot[name] = np.stack([slerp(pelvis[f], chest[f], t) for f in range(n)])
    if faced and head:
        _head(rot, chest, VH.take(P), neck, head)
    marks = [unit(up)]
    if faced:
        face = VH.take(P)
        marks += [0.3 * R.leg * face[:, :, 0], 0.3 * R.leg * face[:, :, 1]]
    if st['arms']:
        for s in 'LR':
            limb = R.limbs.get(('ARM', s))
            if limb is not None:
                _arm(R, limb, P, chest, st, rot, marks)
    out = dict(rot=rot, neutral=found, P=P, foot={}, pole={}, contact={}, track=track,
               dual=views, loop=loop, frames=frames, scenes=[p['span'] for p in parts])
    st['feet'] = all(p['dual'] or abs(math.sin(p['heading'])) > 0.8 for p in parts)
    _legs(R, P, mid, pelvis, st, out, marks)
    out['joint'] = np.concatenate(marks, 1)
    if loop:
        cut = slice(LOOP, 2 * LOOP + 1)
        for k in ('rot', 'foot', 'pole', 'contact'):
            out[k] = {a: b[cut] for a, b in out[k].items()}
        for k in ('P', 'hips', 'joint'):
            out[k] = out[k][cut]
        if acts is not None and head:
            _unroll(out, acts, chest[cut], neck, head)
    return out


def prepare(track, st):
    """[cảnh] đã dựng khớp 3D, mỗi cảnh theo góc máy của chính nó.

    Mỗi cảnh: P, mid (n,3: ngang, cao, sâu), H (hướng đầu hoặc None), span, ref, dual, heading.
    """
    st = dict(DEFAULTS, **st)
    spans = scenes(track)
    if not spans:
        raise ValueError("Không nhận được người trong đoạn video này")
    spans = [s for i, s in enumerate(spans) if i not in st['off']] or spans
    out = []
    for a, b in spans:
        t = part_of(track, a, b)
        views = pair(t) if st['dual'] else None
        so = dict(st, heading=0.0 if views else heading_of(t) if st['heading'] is None else st['heading'])
        h = so['heading']
        P, mid = joints_dual(t, so, views) if views else joints(t, so)
        ref = None
        if st['neutral'] == 'AUTO':
            ref = find_neutral(P if views else P @ rotz(-h).T)
        elif st['neutral'] == 'FRAME' and a <= st['neutral_frame'] < b:
            ref = int(st['neutral_frame']) - a
        if ref is not None and not views:
            P = calibrate(P, ref, h)
        if mid.shape[1] == 2:
            mid = np.stack([mid[:, 0] * math.cos(h), mid[:, 1], mid[:, 0] * math.sin(h)], 1)
        H = VH.frames(t, so, views, gauss, fill) if st['head'] else None
        if H is not None:
            P = VH.put(P, H)
        out.append(dict(P=P, mid=mid, H=H, span=(a, b), ref=None if ref is None else ref + a,
                        dual=bool(views), heading=h, ok=t['conf'] > 0, views=views))
    return out


def cycle_of(track, st):
    """(cảnh nên dùng để gộp chu kỳ, đầu có diễn bao nhiêu độ), None nếu không có gì lặp lại."""
    parts = prepare(track, st)
    try:
        _Q, _m, _i, used = merge(parts, LOOP)
    except ValueError:
        return None
    busy = 0.0
    for p, i in used:
        # một hai bước thì không phân biệt được diễn xuất với sai số
        if p['H'] is not None and p['ok'].sum() > 4 * i['period']:
            rel = VH.acting(body_frame(p['P']), p['H'], i['period'], gauss)[p['ok']]
            busy = max(busy, VH.busy(rel, i['period'], gauss))
    return [p['span'] for p, _i in used], busy


def body_frame(P):
    up = 0.5 * (P[:, 11] + P[:, 12]) - 0.5 * (P[:, 23] + P[:, 24])
    return frame_of(P[:, 11] - P[:, 12], up)


def _head(rot, chest, H, neck, head):
    """Cổ chia một phần, đầu tới đúng hướng đo được."""
    for k, name in enumerate(neck):
        rot[name] = np.stack([slerp(c, h, 0.45 * (k + 1) / len(neck)) for c, h in zip(chest, H)])
    rot[head] = H


def _acting(used, shift):
    """Diễn xuất của đầu trải trên các vòng liền nhau, hết cảnh này tới cảnh kia. None nếu chưa đủ hai vòng."""
    out = []
    for p, info in used:
        T, seen = info['period'], np.nonzero(p['ok'])[0]
        rel = VH.acting(body_frame(p['P']), p['H'], T, gauss)
        a = (info['start'] + shift * T / LOOP - seen[0]) % T + seen[0]
        m = int((seen[-1] - a) // T)
        if m < 1:
            continue
        at = a + np.arange(m * LOOP) * T / LOOP
        out.append(np.stack([np.interp(at, np.arange(len(rel)), c) for c in rel.reshape(len(rel), -1).T], 1))
    m = sum(len(q) for q in out) // LOOP
    if m < 2:
        return None
    q = np.concatenate(out + [out[0][:1]])
    # nửa vòng cuối trở về hướng lúc đầu, để cả đoạn lặp được
    w = np.clip((np.arange(len(q)) - (m - 0.5) * LOOP) / (0.5 * LOOP), 0, 1)[:, None]
    w = w * w * (3 - 2 * w)
    q = q * (1 - w) + q[0] * w
    return VH.rotation(q.reshape(-1, 3, 3))


def _unroll(out, rel, chest, neck, head):
    """Thân người lặp một vòng nhiều lần, đầu diễn theo video."""
    m = (len(rel) - 1) // LOOP
    tile = lambda a: np.concatenate([a[:LOOP]] * m + [a[LOOP:LOOP + 1]])
    for k in ('rot', 'foot', 'pole', 'contact'):
        out[k] = {a: tile(b) for a, b in out[k].items()}
    for k in ('P', 'hips', 'joint'):
        out[k] = tile(out[k])
    mean = VH.rotation(chest[:LOOP].mean(0))
    _head(out['rot'], tile(chest), np.einsum('ij,njk->nik', mean, rel), neck, head)
    out['loop'] = dict(out['loop'], turns=m)




def _arm(R, limb, P, chest, st, rot, marks):
    s = limb.side
    up_v, up_l = R.seg(limb, 0)
    fo_v, fo_l = R.seg(limb, 1)
    ha_v, _l = R.seg(limb, 2)
    d1, d2 = unit(P[:, EL[s]] - P[:, SH[s]]), unit(P[:, WR[s]] - P[:, EL[s]])
    hand = unit(0.5 * (P[:, PINKY[s]] + P[:, INDEX[s]]) - P[:, WR[s]])
    hinge0 = np.cross(up_v, fo_v)
    hinge0 = hinge0 / max(np.linalg.norm(hinge0), 1e-9)
    A, B, C = [], [], []
    for f in range(len(P)):
        M = arc(chest[f] @ up_v, d1[f]) @ chest[f]
        # khuỷu gập đủ rõ thì mặt phẳng gập nói được bắp tay đang xoắn bao nhiêu
        bend = math.acos(float(np.clip(d1[f] @ d2[f], -1, 1)))
        w = min(max((bend - 0.26) / 0.5, 0.0), 1.0)
        if w > 0:
            want = np.cross(d1[f], d2[f])
            want /= max(np.linalg.norm(want), 1e-9)
            have = M @ hinge0
            have = have - (have @ d1[f]) * d1[f]
            have /= max(np.linalg.norm(have), 1e-9)
            ang = math.atan2(float(np.cross(have, want) @ d1[f]), float(have @ want))
            M = np.array(Matrix.Rotation(ang * w, 3, d1[f].tolist())) @ M
        N = arc(M @ fo_v, d2[f]) @ M
        K = N
        if st['hands']:
            K = slerp(N, arc(N @ ha_v, hand[f]) @ N, 0.6)
        A.append(M)
        B.append(N)
        C.append(K)
    for name, v in zip(limb.fk, (A, B, C)):
        rot[name] = np.stack(v)
    marks += [d1 * up_l + chest @ (R.h[limb.deform[0]] * (1, 0, 0)), d1 * up_l + d2 * fo_l]


def _legs(R, P, mid, pelvis, st, out, marks):
    n = len(P)
    hip0 = R.h[R.hips]
    rel, dirs = {}, {}
    reach = {s: np.linalg.norm(P[:, ANK[s]] - P[:, HIP[s]], axis=1) for s in 'LR'}
    # nguoi trong video duoi thang chan dai bao nhieu: do tu chinh doan video
    k_leg = R.leg / max(np.percentile(np.concatenate(list(reach.values())), 92), 1e-6)
    for s in 'LR':
        l = R.limbs['LEG', s]
        d1, d2 = unit(P[:, KNEE[s]] - P[:, HIP[s]]), unit(P[:, ANK[s]] - P[:, KNEE[s]])
        root = np.einsum('nij,j->ni', pelvis, R.h[l.deform[0]] - hip0)
        # Vị trí bàn chân so với háng lấy thẳng từ khớp, không cộng hướng x độ dài xương:
        # nhìn từ trước, đùi gập ra trước gần như không thấy được, nhưng hông hạ thấp thì
        # thấy rõ trên ảnh. Duỗi thẳng tuyệt đối thì IK hết đường gập: chừa 1%.
        leg = (P[:, ANK[s]] - P[:, HIP[s]]) * k_leg
        far = np.linalg.norm(leg, axis=1, keepdims=True)
        rel[s] = root + leg * np.minimum(1, 0.99 * R.leg / np.maximum(far, 1e-6))
        dirs[s] = d1, d2, root
    floor = {s: np.full(n, R.h[R.limbs['LEG', s].deform[2]][2]) for s in 'LR'}
    pitch, turn = {}, {}
    for s in 'LR':
        pitch[s], turn[s] = _foot(P, s, pelvis)
        if st['feet']:
            # bàn chân nghiêng (chạm gót, nhón mũi) thì cổ chân cao hơn lúc đặt phẳng
            name = R.limbs['LEG', s].deform[2]
            h, ball = R.h[name][2], abs(R.t[name][1] - R.h[name][1])
            p = pitch[s]
            floor[s] = h * np.cos(p) + np.where(p < 0, ball, 0.3 * ball) * np.abs(np.sin(p))
    # hông cao bao nhiêu để chân thấp nhất chạm sàn
    z = np.max([floor[s] - rel[s][:, 2] for s in 'LR'], axis=0) if st['legs'] else np.full(n, hip0[2])
    if st['jump']:
        # máy quay đứng yên: chỗ hông cao hơn mức chân chạm sàn giải thích được là đang nhảy
        seen = mid[:, 1] * k_leg
        air = seen - z
        air = np.maximum(air - np.percentile(air, 25) - 0.04 * R.leg, 0)
        z = z + gauss(air, 0.7)
    xy = np.zeros((n, 2))
    if st['move']:
        dx = (mid[:, 0] - mid[0, 0]) * k_leg
        xy = np.stack([dx, (mid[:, 2] - mid[0, 2]) * k_leg], 1)
        if out['loop']:
            xy -= xy[:LOOP].mean(0)
    hips = np.c_[xy + hip0[:2], z]
    fps = max(float(out['track'].get('fps', 24.0)), 1.0)
    for s in 'LR':
        l = R.limbs['LEG', s]
        d1, d2, root = dirs[s]
        foot = hips + rel[s]
        speed = np.linalg.norm(np.gradient(foot, axis=0), axis=1) * fps if n > 1 else np.zeros(1)
        low = foot[:, 2] - floor[s] < 0.05 * R.leg
        if not out['loop']:              # đi trên máy chạy bộ thì chân trụ vẫn trôi về sau
            low = low & (speed < 0.9 * R.leg)
        contact = _runs(~_runs(~low, 3), 4)
        if st['lock']:
            foot = _lock(foot, contact, floor[s], 0.2 * R.leg)
        # pole ra trước gối, theo hướng gập; chân gần thẳng thì theo hướng hông
        fwd = -pelvis[:, :, 1]
        b = d1 - d2
        b = b - (b * unit(rel[s] - root)).sum(1, keepdims=True) * unit(rel[s] - root)
        w = np.clip(np.linalg.norm(b, axis=1, keepdims=True) / 0.5 - 0.2, 0, 1)
        w = w * ((b * fwd).sum(1, keepdims=True) > 0)
        aim = unit(unit(b) * w + fwd * (1 - w) + 1e-6)
        reach = np.linalg.norm(R.h[l.pole] - R.h[l.deform[1]])
        out['foot'][s], out['contact'][s] = foot, contact
        out['pole'][s] = hips + root + d1 * R.thigh + gauss(aim, 1.0) * reach
        out['rot'][l.ctrl] = _foot_turn(pitch[s], turn[s], contact, st['feet'])
        marks.append(foot)
    out['hips'] = hips - hip0
    out['leg'] = R.leg
    marks.append(hips)


def _runs(flag, least):
    """Bỏ những đoạn True ngắn hơn `least` frame."""
    f = flag.copy()
    i = 0
    while i < len(f):
        if f[i]:
            j = i
            while j < len(f) and f[j]:
                j += 1
            if j - i < least:
                f[i:j] = False
            i = j
        else:
            i += 1
    return f


def _lock(foot, contact, floor, slide):
    """Chân trụ đứng yên một chỗ, sát sàn; hai đầu đoạn trụ chuyển dần trong 3 frame.

    Trôi quá `slide` là đi trên máy chạy bộ: chỉ giữ sát sàn, khoá lại là chân đứng chết.
    """
    out, n = foot.copy(), len(foot)
    weight = np.zeros(n)
    goal = foot.copy()
    i = 0
    while i < n:
        if contact[i]:
            j = i
            while j < n and contact[j]:
                j += 1
            if np.linalg.norm(np.ptp(foot[i:j, :2], axis=0)) < slide:
                goal[i:j, :2] = np.median(foot[i:j, :2], axis=0)
            goal[i:j, 2] = floor[i:j]
            weight[i:j] = 1
            for k in range(1, 4):
                for m, e in ((i - k, i), (j - 1 + k, j - 1)):
                    if 0 <= m < n and not contact[m]:
                        w = 1 - k / 4
                        if w > weight[m]:
                            weight[m] = w
                            goal[m] = foot[m] + goal[e] - foot[e]
            i = j
        else:
            i += 1
    out += (goal - out) * weight[:, None]
    out[:, 2] = np.maximum(out[:, 2], floor)
    return out


def _foot(P, s, pelvis):
    """(chúc / ngửa, hướng mũi) của bàn chân."""
    d = unit(P[:, TOE[s]] - P[:, HEEL[s]])
    flat = d.copy()
    flat[:, 2] = 0
    fwd = -pelvis[:, :, 1].copy()
    fwd[:, 2] = 0
    sure = np.clip(np.linalg.norm(flat, axis=1, keepdims=True) * 2 - 0.4, 0, 1)
    flat = unit(unit(flat) * sure + unit(fwd) * (1 - sure) + 1e-9)
    # lệch hông quá 60 độ là nhận nhầm mũi chân
    bad = (flat * unit(fwd)).sum(1) < 0.5
    flat[bad] = unit(fwd)[bad]
    flat = unit(gauss(flat, 1.5))
    yaw = np.arctan2(flat[:, 0], -flat[:, 1])
    pitch = np.arcsin(np.clip(d[:, 2], -0.9, 0.9))
    level = P[:, ANK[s], 2] - np.minimum(P[:, ANK['L'], 2], P[:, ANK['R'], 2]) < 0.04
    base = np.median(pitch[level]) if level.any() else np.median(pitch)
    pitch = gauss(np.clip(pitch - base, -1.0, 0.6), 1.0)
    return np.sign(pitch) * np.maximum(np.abs(pitch) - 0.1, 0), yaw


def _foot_turn(pitch, yaw, contact, sure):
    """Xoay bàn chân; không thấy rõ bàn chân từ góc nghiêng thì chạm đất là nằm phẳng."""
    if not sure:
        pitch = gauss(np.where(contact, 0, pitch), 1.0)
    return np.stack([np.array(Matrix.Rotation(y, 3, 'Z') @ Matrix.Rotation(-p, 3, 'X'))
                     for y, p in zip(yaw, pitch)])


# ------------------------------------------------------------ pose chính

def key_frames(sol, count=0, tolerance=0.12, gap=3):
    """Frame pose chính: thêm dần frame mà nội suy giữa các pose đã chọn sai nhiều nhất.

    count > 0: đúng số pose đó. Không thì thêm tới khi sai số còn dưới `tolerance`
    (phần chiều dài chân). Lúc chân chạm / nhấc khỏi sàn luôn là pose chính.
    """
    X = sol['joint']
    n = len(X)
    if sol['loop'] and sol['loop']['gait'] and (count or 8) % 2 == 0:
        # đi / chạy: chạm, trùng, qua, lên -- chia đều vòng bước
        k = (count or 8) * sol['loop'].get('turns', 1)
        return [int(round(i * (n - 1) / k)) for i in range(k + 1)]
    if sol['loop'] and (count or sol['loop'].get('turns')):
        count = (count or 8) * sol['loop'].get('turns', 1) + 1
    if n <= 2:
        return list(range(n))
    X = X.reshape(n, -1, 3)
    scale = sol['leg']
    keys = {0, n - 1}
    if not count:
        for c in sol['contact'].values():
            for i in range(1, n):
                if c[i] != c[i - 1]:
                    keys.add(i if c[i] else i - 1)
        keys = set(_thin(sorted(keys), gap, n))
    while len(keys) < (count or n):
        ks = sorted(keys)
        worst, at = 0.0, None
        for a, b in zip(ks, ks[1:]):
            if b - a < 2 * gap:
                continue
            t = (np.arange(a, b + 1) - a)[:, None, None] / (b - a)
            e = np.linalg.norm(X[a:b + 1] - (X[a] * (1 - t) + X[b] * t), axis=2).max(1)
            e[:gap] = e[len(e) - gap:] = 0
            i = int(e.argmax())
            if e[i] > worst:
                worst, at = float(e[i]), a + i
        if at is None or (not count and worst < tolerance * scale):
            break
        keys.add(at)
    return sorted(keys)


def _thin(keys, gap, n):
    out = []
    for k in keys:
        if out and k - out[-1] < gap:
            if k == n - 1:
                out[-1] = k
            continue
        out.append(k)
    return out


# ------------------------------------------------------------ ghi action

def basis_at(rig, sol, f):
    """{xương: (dời, xoay)} basis cần key ở frame f của lời giải."""
    B = rig.data.bones
    R = Rest(rig)
    place = {R.hips: Vector(R.h[R.hips] + sol['hips'][f])}
    for s in 'LR':
        l = R.limbs['LEG', s]
        place[l.ctrl] = Vector(sol['foot'][s][f] + R.h[l.ctrl] - R.h[l.deform[2]])
        place[l.pole] = Vector(sol['pole'][s][f])
    out, M = {}, {}
    for b in sorted(B, key=lambda b: len(b.parent_recursive)):
        rest = b.matrix_local
        chain = M[b.parent.name] @ b.parent.matrix_local.inverted() @ rest if b.parent else rest.copy()
        name = b.name
        if name in sol['rot']:
            m = (Matrix(sol['rot'][name][f].tolist()) @ rest.to_3x3()).to_4x4()
            m.translation = place.get(name, chain.translation)
        elif name in place:
            m = chain.copy()
            m.translation = place[name]
        else:
            M[name] = chain
            continue
        M[name] = m
        loc, q, _s = (chain.inverted() @ m).decompose()
        out[name] = (loc if name in place else None, q if name in sol['rot'] else None)
    return out


def frame_time(i, fps, scene_fps, start):
    return start + i * scene_fps / max(fps, 1e-6)


def write(context, rig, sol, keys, name, start=1, interpolation='CONSTANT', loop=False):
    """Ghi action block out. Trả về (action, [frame trên timeline])."""
    import bpy
    sc = context.scene
    sfps = sc.render.fps / sc.render.fps_base
    fps = float(sol['track'].get('fps', 24.0))
    times, last = [], None
    for k in keys:
        t = int(round(frame_time(k, fps, sfps, start)))
        if last is not None and t <= last:
            t = last + 1
        times.append(t)
        last = t
    poses = [basis_at(rig, sol, k) for k in keys]
    if loop and len(poses) > 2:
        poses[-1] = poses[0]
    old = bpy.data.actions.get(name)
    if old is not None:
        bpy.data.actions.remove(old)
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    slot = act.slots.new('OBJECT', rig.name)
    bag = compat.action_channelbag(act, slot, create=True)

    def curve(path, index, vals):
        fc = bag.fcurves.new(path, index=index)
        fc.keyframe_points.add(len(times))
        co = [x for t, v in zip(times, vals) for x in (t, v)]
        fc.keyframe_points.foreach_set('co', co)
        for kp in fc.keyframe_points:
            kp.interpolation = interpolation
            kp.handle_left_type = kp.handle_right_type = 'AUTO_CLAMPED'
        fc.update()

    for bone in poses[0]:
        base = 'pose.bones["%s"].' % bone
        pb = rig.pose.bones[bone]
        if poses[0][bone][0] is not None:
            for i in range(3):
                curve(base + "location", i, [p[bone][0][i] for p in poses])
        if poses[0][bone][1] is not None:
            qs, prev = [], None
            for p in poses:
                q = p[bone][1].copy()
                if prev is not None:
                    q.make_compatible(prev)
                qs.append(q)
                prev = q
            if pb.rotation_mode == 'QUATERNION':
                for i in range(4):
                    curve(base + "rotation_quaternion", i, [q[i] for q in qs])
            elif pb.rotation_mode == 'AXIS_ANGLE':
                aa = [q.to_axis_angle() for q in qs]
                for i in range(4):
                    curve(base + "rotation_axis_angle", i,
                          [a[1] if i == 0 else a[0][i - 1] for a in aa])
            else:
                es, prev = [], None
                for q in qs:
                    e = q.to_euler(pb.rotation_mode, prev) if prev else q.to_euler(pb.rotation_mode)
                    es.append(e)
                    prev = e
                for i in range(3):
                    curve(base + "rotation_euler", i, [e[i] for e in es])
    for l in rigdef.limbs_for(rig):
        if l.inst != 1 or l.prop not in rig.pose.bones[rigdef.PROP_BONE]:
            continue
        val = rigdef.IK_VALUE if l.kind == 'LEG' else rigdef.FK_VALUE
        l.set_switch(rig, val)
        fc = bag.fcurves.new(l.prop_path)
        fc.keyframe_points.insert(times[0], val).interpolation = 'CONSTANT'
    act.use_frame_range = True
    act.frame_start, act.frame_end = times[0], times[-1]
    act.use_cyclic = bool(loop)
    for pb in rig.pose.bones:
        if not rigdef.is_support(pb.name):
            pb.matrix_basis = Matrix()
    compat.assign_action(rig, act)
    compat.refresh(context, rig)
    return act, times


def set_interpolation(action, mode):
    n = 0
    for fc in compat.action_fcurves(action):
        if fc.data_path.startswith('pose.bones["%s"]["' % rigdef.PROP_BONE):
            continue
        for kp in fc.keyframe_points:
            kp.interpolation = mode
            n += 1
        fc.update()
    return n
