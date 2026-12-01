"""Hướng đầu từ khớp mặt: khớp một cái đầu mẫu (mũi, mắt, tai) vào ảnh.

Dựng trục thẳng từ mũi và hai tai thì hỏng ngay khi một tai bị che: tai đó được đoán
bừa, có lúc rơi lên miệng. Ở đây đầu mẫu là khối cứng, điểm nào bị đầu che thì bỏ, góc
xoay phải giải thích được các điểm còn lại. Chiều sâu của MediaPipe chỉ để gợi ý quay
trái / phải; ngửa / cúi của nó lệch nên không dùng.

Hệ trục như videosolve: nhìn -Y, bên trái nhân vật +X, trên +Z.
"""

import math

import numpy as np

# mũi, mắt trái, mắt phải, tai trái, tai phải (mét), gốc giữa hai lỗ tai
PTS = [0, 2, 5, 7, 8]
MODEL = np.array([[0, -0.112, -0.018], [0.032, -0.088, 0.026], [-0.032, -0.088, 0.026],
                  [0.074, 0, 0], [-0.074, 0, 0]])
# hướng mặt ngoài của mỗi điểm: quay ra sau là bị đầu che
OUT = np.array([[0, -1, 0], [0.35, -0.94, 0], [-0.35, -0.94, 0], [0.94, -0.34, 0], [-0.94, -0.34, 0]])


def euler(p):
    """(n,3) quay, ngửa, nghiêng -> (n,3,3) = Rz Rx Ry. Ngửa mặt lên là dương."""
    (cz, sz), (cx, sx), (cy, sy) = ((np.cos(a), np.sin(a)) for a in (p[:, 0], -p[:, 1], p[:, 2]))
    o, i = np.zeros(len(p)), np.ones(len(p))
    m = lambda *v: np.stack(v, -1).reshape(-1, 3, 3)
    return m(cz, -sz, o, sz, cz, o, o, o, i) @ m(i, o, o, o, cx, -sx, o, sx, cx) @ m(cy, o, sy, o, i, o, -sy, o, cy)


def rotation(M):
    """Ma trận xoay gần nhất."""
    u, _s, vt = np.linalg.svd(M)
    d = np.ones(u.shape[:-1])
    d[..., 2] = np.linalg.det(u @ vt)
    return (u * d[..., None, :]) @ vt


def _rz(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])


def fit(views, yaw):
    """Khớp đầu mẫu. `views`: [(điểm (n,5,2) x phải y lên, tin cậy (n,5), góc quay)].

    `yaw`: gợi ý hướng quay (n,). Trả về (n,3,3).
    """
    n, k = len(yaw), len(views)
    turn = [_rz(-h) for _a, _w, h in views]             # thế giới -> máy quay
    p = np.zeros((n, 3 + k))
    p[:, 0] = yaw
    weight = [np.clip((w - 0.3) / 0.5, 0, 1) for _a, w, _h in views]
    size = []
    for (a, _w, _h), w in zip(views, weight):
        w = w[..., None] + 1e-6                         # khớp lưu từ bản cũ không có mắt
        c = (w * a).sum(1, keepdims=True) / w.sum(1, keepdims=True)
        span = (np.linalg.norm(a - c, axis=2) * w[..., 0]).sum(1) / w[..., 0].sum(1)
        size.append(max(float(np.median(span)) / 0.07, 1e-6))
    centre = np.zeros(k)

    def visible(p):
        R = euler(p)
        out = []
        for j in range(k):
            near = -np.einsum('ij,njk,mk->nmi', turn[j], R, OUT)[..., 1]
            out.append(weight[j] * np.clip(0.95 + 2.0 * near, 0.03, 1))
        return out

    def residual(p, see, soft):
        R = euler(p)
        out = []
        for j, (a, _w, _h) in enumerate(views):
            q = np.einsum('ij,njk,mk->nmi', turn[j], R, MODEL)[..., [0, 2]]
            q = q * np.exp(p[:, 3 + j])[:, None, None]
            b = a / size[j]
            w = see[j][..., None]
            s = np.maximum(w.sum(1, keepdims=True), 1e-9)
            d = (q - (w * q).sum(1, keepdims=True) / s) - (b - (w * b).sum(1, keepdims=True) / s)
            g = np.sqrt(w) * d / 0.012
            if soft:
                e = np.linalg.norm(g, axis=2, keepdims=True)
                g = g / np.sqrt(np.maximum(1, e / 1.5))
            out.append(g.reshape(n, -1))
        out.append(np.stack([((p[:, 0] - yaw + math.pi) % (2 * math.pi) - math.pi) / math.radians(18),
                             p[:, 1] / math.radians(40), p[:, 2] / math.radians(30)], 1))
        out.append((p[:, 3:] - centre) / 0.12)
        return np.concatenate(out, 1)

    for stage in range(3):
        see = visible(p)
        lam = np.full(n, 1e-2)
        r = residual(p, see, stage)
        for _i in range(15):
            J = np.stack([(residual(p + 1e-4 * e, see, stage) - r) / 1e-4 for e in np.eye(3 + k)], 2)
            A = np.einsum('nij,nik->njk', J, J)
            A = A + (lam * np.einsum('njj->n', A))[:, None, None] * np.eye(3 + k) + 1e-9 * np.eye(3 + k)
            step = np.linalg.solve(A, np.einsum('nij,ni->nj', J, r)[..., None])[..., 0]
            q = p - np.clip(step, -0.5, 0.5)
            s = residual(q, see, stage)
            good = (s * s).sum(1) < (r * r).sum(1)
            p[good], r[good] = q[good], s[good]
            lam = np.where(good, np.maximum(lam * 0.3, 1e-6), np.minimum(lam * 5, 1e3))
        centre = np.median(p[:, 3:], 0)                 # cỡ đầu là chung cho cả đoạn
    return euler(p)


def hint(world):
    """Hướng quay của đầu theo khớp 3D MediaPipe (hệ máy quay)."""
    W = np.stack([world[..., 0], world[..., 2], -world[..., 1]], -1)
    face = W[:, 0] - W[:, [7, 8]].mean(1)
    return np.arctan2(face[:, 0], -face[:, 1])


def frames(track, st, views, gauss, fill):
    """Hướng đầu mọi frame (n,3,3) hệ rig, None nếu không có khớp mặt."""
    ok = track['conf'] > 0
    world = fill(track['world'].astype(float), ok)
    if views:
        use = [(views[0], 0.0), (views[1], -math.pi / 2 * views[2])]
        main = next((h for im, h in use if im is track['image']), 0.0)
    else:
        main = st['heading']
        use = [(track['image'], main)]
    got = []
    for im, h in use:
        seen = im[:, :, 2].max(1) > 0
        if seen.sum() < 2:
            return None
        a = fill(im[:, PTS, :2].astype(float), seen) * (1, -1)
        got.append((a, im[:, PTS, 2] * seen[:, None], h))
    if max(float(np.median(w.max(1))) for _a, w, _h in got) < 0.3:
        return None
    yaw = gauss(np.unwrap(hint(world)), 0.7) + main
    R = fit(got, yaw)
    # frame lệch hẳn hàng xóm là khớp hỏng: lấy giữa các frame quanh nó
    pad = np.concatenate([R[:1], R[:1], R, R[-1:], R[-1:]])
    near = rotation(np.median(np.stack([pad[i:i + len(R)] for i in range(5)]), axis=0))
    cos = (np.einsum('nij,nij->n', near, R) - 1) / 2
    bad = cos < math.cos(math.radians(14))
    R[bad] = near[bad]
    return rotation(gauss(R, 0.6 + 0.6 * st['smooth']))


def put(P, H):
    """Ghi hướng đầu vào khớp tai, mũi, để gộp chu kỳ / soi gương đi theo."""
    P = P.copy()
    c = P[:, [7, 8]].mean(1)
    P[:, 7], P[:, 8], P[:, 0] = c + 0.1 * H[:, :, 0], c - 0.1 * H[:, :, 0], c - 0.1 * H[:, :, 1]
    return P


def take(P):
    x, y = P[:, 7] - P[:, 8], 0.5 * (P[:, 7] + P[:, 8]) - P[:, 0]
    x = x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-9)
    z = np.cross(x, y)
    z = z / np.maximum(np.linalg.norm(z, axis=1, keepdims=True), 1e-9)
    return np.stack([x, np.cross(z, x), z], -1)


def acting(chest, H, T, gauss):
    """Đầu so với thân, đã bỏ phần thân lắc theo bước (T: chu kỳ)."""
    slow = rotation(gauss(chest, T / 2))
    return np.einsum('nji,njk->nik', slow, H)


def busy(rel, T, gauss):
    """Góc lớn nhất (độ) đầu rời hướng thường ngày, không tính nhịp theo bước."""
    base = rotation(np.median(rel, 0))
    slow = rotation(gauss(rel, T / 4))
    cos = (np.einsum('ij,nij->n', base, slow) - 1) / 2
    return float(np.degrees(np.arccos(np.clip(cos, -1, 1))).max())
