"""Khu Video. Không cần bộ nhận khớp: dựng khớp giả từ chính tư thế của rig rồi bắt
bộ giải dựng lại; bộ nhận khớp thay bằng mô hình giả. Fixture adult_final.blend."""
import math
import os

import addon_utils
import bpy
import numpy as np
from mathutils import Matrix, Vector

addon_utils.enable("rig_tam_hanh", default_set=False)
from rig_tam_hanh import compat, rigdef, videoui as U, videopose as VP, videosolve as VS, videoworker as VW

ctx, sc = bpy.context, bpy.context.scene
results = []


def rep(name, ok, detail=""):
    results.append(bool(ok))
    print("[%s] %s %s" % ("ĐẠT" if ok else "HỎNG", name, detail))


# ------------------------------------------------------------ bộ nhận khớp
a = VW.anchors()
rep("lưới neo 2254 điểm", a.shape == (2254, 2) and abs(a[0, 0] - 1 / 56) < 1e-6 and a.max() < 1)
img = np.zeros((40, 60, 3), np.uint8)
img[:, 30:] = 255
g = VW.crop(img, 30, 20, 40, 0.0)
rep("cắt vùng đúng chỗ, ngoài ảnh là đen", g.shape == (256, 256, 3) and g[128, 60].max() < 0.05
    and g[128, 200].min() > 0.95 and VW.crop(img, -200, 20, 40, 0.0).max() == 0)
r = VW.crop(img, 30, 20, 40, math.pi / 2)
rep("cắt vùng có xoay", r[40, 128].max() < 0.05 and r[200, 128].min() > 0.95
    or r[40, 128].min() > 0.95 and r[200, 128].max() < 0.05)
cx, cy, size, ang = VW.roi((10, 20), (10, 5))
rep("vùng người: đứng thẳng thì góc 0", (cx, cy) == (10, 20) and abs(size - 37.5) < 1e-6 and abs(ang) < 1e-6)


class FakePose:
    """Người cao 100 px đứng ở x = 50 + 2i; vùng lạ (xa người) thì báo không thấy."""
    def run(self, img, r):
        i = int(img[0, 0, 0])
        x = 50 + 2 * i
        if abs(r[0] - x) > 30:
            return 0.1, np.zeros((33, 4), np.float32), np.zeros((33, 3), np.float32), r
        im = np.ones((33, 4), np.float32)
        im[:, 0] = x
        im[:, 1] = np.linspace(0, 100, 33)
        return 0.9, im, np.full((33, 3), i, np.float32), (x, 50, 120, 0.0)


class FakeDet:
    calls = 0

    def people(self, img):
        FakeDet.calls += 1
        i = int(img[0, 0, 0])
        return [] if i in (3, 4) and FakeDet.calls < 3 else [(0.9, (50 + 2 * i, 50, 120, 0.0)),
                                                             (0.8, (400, 50, 300, 0.0))]


frames = np.zeros((12, 8, 8, 3), np.uint8)
for i in range(12):
    frames[i] = i
im, wd, cf = VW.track(frames, FakeDet(), FakePose(), seed=(50, 50))
rep("bám người qua các frame, đúng người gần điểm chỉ định", (cf > 0).all() and FakeDet.calls == 1
    and np.allclose(im[:, 0, 0], 50 + 2 * np.arange(12)), "%s" % cf.tolist())
im, wd, cf = VW.both_ways(frames, FakeDet(), FakePose(), seed=(50, 50))
rep("chạy xuôi + ngược giữ đúng thứ tự frame", np.allclose(wd[:, 0, 0], np.arange(12)))

# ------------------------------------------------------------ khớp giả từ rig
rig = bpy.data.objects["Adult_Rig"]
P, B = rig.pose.bones, rig.data.bones
for o in bpy.data.objects:
    if o.animation_data and o.type == 'ARMATURE':
        o.animation_data.action = None
for p in P:
    p.matrix_basis = Matrix()
for l in rigdef.limbs_for(rig):
    l.set_switch(rig, rigdef.IK_VALUE if l.kind == 'LEG' else rigdef.FK_VALUE)
compat.refresh(ctx, rig)
N = 31


def world_turn(n, axis, deg):
    M = B[n].matrix_local.to_3x3()
    P[n].rotation_mode = 'QUATERNION'
    P[n].rotation_quaternion = (M.inverted() @ Matrix.Rotation(math.radians(deg), 3, axis) @ M).to_quaternion()


def shift(n, v):
    P[n].location = B[n].matrix_local.to_3x3().inverted() @ Vector(v)


leg = sum((B[n].length for n in ("Thigh.L", "Shin.L")))


def pose(f):
    t = 0.5 - 0.5 * math.cos(2 * math.pi * f / (N - 1))         # 0 -> 1 -> 0
    for n, ax, d in (("BicepFK.L", 'Y', 60), ("BicepFK.R", 'Y', -50 + 70 * t), ("ForearmFK.L", 'Z', -70 * t),
                     ("ForearmFK.R", 'Z', 60 * t), ("Spine", 'X', 15 * t)):
        world_turn(n, ax, d)
    shift("Hip_Master", (0, 0, -0.25 * leg * t))
    ctx.view_layer.update()


MP = {11: "Bicep.L", 12: "Bicep.R", 13: "Forearm.L", 14: "Forearm.R", 15: "Hand_Master.L", 16: "Hand_Master.R",
      23: "Thigh.L", 24: "Thigh.R", 25: "Shin.L", 26: "Shin.R", 27: "Foot.L", 28: "Foot.R"}


def read():
    e = rig.evaluated_get(ctx.evaluated_depsgraph_get())
    return {i: np.array(e.pose.bones[n].head) for i, n in MP.items()}


truth = []
for f in range(N):
    pose(f)
    truth.append(read())


def fake(heading=0.0, lean=0.0, drop=()):
    """Khớp như bộ nhận khớp trả về: ảnh (pixel, y xuống) + 3D, máy quay lệch `heading`."""
    R = VS.rotz(-heading)
    im, wd = np.zeros((N, 33, 4)), np.zeros((N, 33, 3))
    for f, J in enumerate(truth):
        V = np.zeros((33, 3))
        for i, p in J.items():
            V[i] = p
        sh, hip = 0.5 * (V[11] + V[12]), 0.5 * (V[23] + V[24])
        up = (sh - hip) / np.linalg.norm(sh - hip)
        head = sh + up * 0.3 * leg
        for i, d in ((VS.NOSE, (0, -0.1, 0)), (VS.EAR_L, (0.07, 0, 0)), (VS.EAR_R, (-0.07, 0, 0))):
            V[i] = head + np.array(d) * leg
        for s in 'LR':
            d = V[VS.WR[s]] - V[VS.EL[s]]
            V[VS.INDEX[s]] = V[VS.PINKY[s]] = V[VS.WR[s]] + d * 0.4
            V[VS.HEEL[s]] = V[VS.ANK[s]] + (0, 0.03 * leg, -0.1 * leg)
            V[VS.TOE[s]] = V[VS.ANK[s]] + (0, -0.2 * leg, -0.1 * leg)
        if lean:                                        # sai số cố định của bộ nhận khớp
            T = np.array(Matrix.Rotation(lean, 3, 'X'))
            c = V.copy()
            for i in list(range(23)):
                c[i, 1] = (hip + T @ (V[i] - hip))[1]
            V = c
        V = (V - hip) @ R.T
        w = np.stack([V[:, 0], -V[:, 2], V[:, 1]], 1)
        wd[f] = w
        pix = ((hip @ R.T)[0], -(hip @ R.T)[2])
        im[f, :, :2] = w[:, :2] * 300 + np.array(pix) * 300 + 400
        im[f, :, 2:] = 1
    conf = np.ones(N)
    for f in drop:
        conf[f] = 0
        im[f] = wd[f] = 0
    return dict(image=im, world=wd, conf=conf, fps=24.0, first=1)


def angles(track, **st):
    sol = VS.solve(track, rig, dict(dict(smooth=0.0, hands=False, head=False), **st))
    VS.write(ctx, rig, sol, list(range(N)), "T_video", 1, 'LINEAR')
    out = {}
    for f in range(N):
        sc.frame_set(f + 1)
        J = read()
        for s in 'LR':
            for a, b in ((VS.SH, VS.EL), (VS.EL, VS.WR), (VS.HIP, VS.KNEE), (VS.KNEE, VS.ANK)):
                u, v = J[b[s]] - J[a[s]], truth[f][b[s]] - truth[f][a[s]]
                out.setdefault((a['L'], s), []).append(math.degrees(math.acos(np.clip(
                    u @ v / np.linalg.norm(u) / np.linalg.norm(v), -1, 1))))
    return sol, {k: max(v) for k, v in out.items()}


sc.render.fps, sc.render.fps_base = 24, 1.0
for name, h in (("trước mặt", 0.0), ("chéo 45°", math.radians(45)), ("bên trái", math.radians(90)),
                ("bên phải", math.radians(-90)), ("sau lưng", math.pi)):
    sol, e = angles(fake(h), heading=h, neutral='OFF')
    rep("dựng lại tư thế, máy quay %s (< 9°)" % name, max(e.values()) < 9,
        "lệch nhất %.1f°" % max(e.values()))
sol, e0 = angles(fake(0.0, lean=math.radians(20)), neutral='OFF')
sol, e1 = angles(fake(0.0, lean=math.radians(20)), neutral='AUTO')
up = lambda s: math.degrees(math.acos(np.clip(s['rot']["Spine"][0][:, 2] @ (0, 0, 1), -1, 1)))
rep("tự tìm lúc đứng thẳng và bù thân ngả 20°", sol['neutral'] in (0, 1, 2, N - 3, N - 2, N - 1)
    and up(sol) < 4, "frame %s, thân ngả %.1f°" % (sol['neutral'], up(sol)))
sol, e = angles(fake(), neutral='OFF')
z = np.array([s[23][2] + s[24][2] for s in truth]) / 2
rep("ngồi xuống: hông hạ đúng (< 4% chân)", np.abs(sol['hips'][:, 2] - (z - z[0])).max() < 0.04 * leg,
    "%.1f mm" % (1000 * np.abs(sol['hips'][:, 2] - (z - z[0])).max()))
rep("chân trụ đứng yên", sol['contact']['L'].all() and np.ptp(sol['foot']['L'], axis=0).max() < 1e-6)
_s, e = angles(fake(drop=(7, 8, 20)), neutral='OFF')
rep("mất dấu vài frame thì nội suy (< 12°)", max(e.values()) < 12, "%.1f°" % max(e.values()))
try:
    VS.solve(dict(fake(drop=range(N))), rig, {})
    rep("không thấy người thì báo lỗi", False)
except ValueError as error:
    rep("không thấy người thì báo lỗi", "Không nhận được" in str(error))

# ------------------------------------------------------------ pose chính
ks = VS.key_frames(sol)
rep("pose chính: có đầu, cuối và điểm cực", ks[0] == 0 and ks[-1] == N - 1 and any(abs(k - 15) <= 2 for k in ks)
    and len(ks) <= 9, str(ks))
rep("đúng số pose yêu cầu", len(VS.key_frames(sol, 5)) == 5)
rep("độ thưa lớn thì ít pose hơn", len(VS.key_frames(sol, 0, 0.5)) < len(VS.key_frames(sol, 0, 0.03)))
run = np.array([0, 1, 1, 0, 1, 1, 1, 1, 0], bool)
rep("bỏ đoạn chạm sàn quá ngắn", VS._runs(run, 3).tolist() == [False] * 4 + [True] * 4 + [False])

# ------------------------------------------------------------ giao diện
st = sc.srp_video
ctx.view_layer.objects.active = rig
t = fake()
U.save_track(t, 11, "gia.mp4")
back = U.load_track()
rep("khớp lưu trong file .blend đọc lại đúng", back is not None and np.allclose(back['image'], t['image'], atol=0.01)
    and back['first'] == 11 and back['fps'] == 24.0)
st.neutral, st.name, st.start, st.smooth = 'OFF', "T_block", 5, 0.0
rep("nút tìm pose chính", bpy.ops.srp.video_keys() == {'FINISHED'} and U.keys()[0] == 0)
n = len(U.keys())
sc.frame_set(5 + 4)
bpy.ops.srp.video_key_edit()
m = len(U.keys())
bpy.ops.srp.video_key_edit()
rep("thêm / bỏ pose ở frame đang đứng", abs(m - n) == 1 and len(U.keys()) == n, "%d %d %d" % (n, m, len(U.keys())))
bpy.ops.srp.video_build()
act = rig.animation_data.action
fc = list(compat.action_fcurves(act))
want = {5 + k for k in U.keys()}
rep("block out: đúng frame, giữ pose, có Fake User", act.name == "T_block" and act.use_fake_user
    and {int(k.co[0]) for f in fc if "location" in f.data_path for k in f.keyframe_points} == want
    and {k.interpolation for f in fc for k in f.keyframe_points} == {'CONSTANT'})
rep("tay FK, chân IK", all((l.switch(rig) > 0.5) == (l.kind == 'LEG') for l in rigdef.limbs_for(rig)))
rep("không key xương support / deform chi", not any(
    ('"%s"' % b) in f.data_path for f in fc for b in ("Bicep.L", "Thigh.L", "Sup_Elbow.L")))
bpy.ops.srp.video_interp(mode='BEZIER')
rep("đổi Spline, công tắc FK/IK vẫn giữ bậc", all(
    k.interpolation == ('CONSTANT' if '"Root"]["' in f.data_path else 'BEZIER')
    for f in compat.action_fcurves(act) for k in f.keyframe_points))
st.loop = True
bpy.ops.srp.video_build()
act = rig.animation_data.action
rep("khép vòng", act.use_cyclic and all(abs(f.keyframe_points[0].co[1] - f.keyframe_points[-1].co[1]) < 1e-6
                                        for f in compat.action_fcurves(act)))
st.loop = False
bpy.data.actions.new("Cua_toi")
st.name = "Cua_toi"
try:
    ok = bpy.ops.srp.video_build() == {'CANCELLED'}
except RuntimeError:
    ok = True
rep("không ghi đè action không do tab tạo", ok and not bpy.data.actions["Cua_toi"].get("rth_video"))
st.name = "T_block"
rep("không còn sửa khớp từng frame", not hasattr(bpy.types, "SRP_OT_video_fix"))

# ------------------------------------------------------------ trái / phải, hai góc, chu kỳ
tt = np.arange(60)
k = np.ones((60, 26, 3), np.float32)
k[:, :, 0], k[:, :, 1] = 100, np.linspace(0, 250, 26)
for a, b, sign in ((13, 14, 1), (15, 16, 1.6), (20, 21, 1.6), (22, 23, 1.6), (24, 25, 1.6), (7, 8, -0.8), (9, 10, -1.2)):
    k[:, a, 0] = 100 + 40 * sign * np.sin(tt / 5)
    k[:, b, 0] = 100 - 40 * sign * np.sin(tt / 5)
bad = k.copy()
for f in (10, 11, 25, 40, 41, 42):
    for a, b in ((13, 14), (15, 16), (20, 21), (22, 23), (24, 25)):
        bad[f, [a, b]] = bad[f, [b, a]]
rep("gỡ nhầm trái phải khi hai chân bắt chéo", np.allclose(VW.unswap(bad), k) and np.allclose(VW.unswap(k), k),
    "%.1f" % np.abs(VW.unswap(bad) - k).max())
m = VW.to33(k)
rep("đổi bố cục khớp", np.allclose(m[:, 27, :2], k[:, 15, :2]) and np.allclose(m[:, 12, :2], k[:, 6, :2]))

W = 25                                                    # frame một vòng
def walk(h):
    """Người đi tại chỗ 4 vòng, có nhiễu; nhìn từ góc `h`."""
    rng = np.random.default_rng(3)
    n = 4 * W + 8
    V = np.zeros((n, 33, 3))
    for f in range(n):
        for s, sd, ph in (('L', 1, 0), ('R', -1, math.pi)):
            a = 2 * math.pi * f / W + ph
            hip = np.array([0.1 * sd, 0, 0.9])
            fo = hip + (0, -0.3 * math.sin(a), -0.85 + 0.08 * max(math.cos(a), 0))
            kn = 0.5 * (hip + fo) + (0, -0.08, 0)
            sh = np.array([0.18 * sd, 0, 1.4])
            el = sh + (0.03 * sd, 0.12 * math.sin(a), -0.27)
            wr = el + (0, 0.14 * math.sin(a) - 0.05, -0.23)
            for i, p in ((VS.HIP, hip), (VS.KNEE, kn), (VS.ANK, fo), (VS.SH, sh), (VS.EL, el), (VS.WR, wr),
                         (VS.HEEL, fo + (0, 0.05, -0.05)), (VS.TOE, fo + (0, -0.15, -0.05)),
                         (VS.PINKY, wr + (0, 0, -0.08)), (VS.INDEX, wr + (0, 0, -0.08))):
                V[f, i[s]] = p
        V[f, 0], V[f, 7], V[f, 8] = (0, -0.12, 1.6), (0.07, 0, 1.6), (-0.07, 0, 1.6)
    V = V + rng.normal(0, 0.012, V.shape)
    q = V @ VS.rotz(-h).T
    im = np.ones((n, 33, 4))
    im[:, :, 0], im[:, :, 1] = 300 + 150 * q[..., 0], 400 - 150 * q[..., 2]
    return im, np.stack([q[..., 0], -q[..., 2], q[..., 1]], -1)


fr, wf = walk(0.0)
sd, ws = walk(math.radians(-90))
both = dict(image=sd, world=ws, conf=np.ones(len(sd)), fps=25.0, first=1, image2=fr)
rep("ghép được góc trước + góc nghiêng, một góc thì không", VS.pair(both) is not None
    and VS.pair(dict(image=fr, conf=both['conf'])) is None and VS.views_text(both) == "hai góc: trước + bên phải")
got, ok = [], True
for deg in (0, 30, -45, 90, -90, 135, 180):
    im, wd = walk(math.radians(deg))
    h = math.degrees(VS.heading_of(dict(image=im, world=wd, conf=np.ones(len(im)), fps=25.0)))
    got.append(round(h))
    ok = ok and abs((h - deg + 180) % 360 - 180) < 4
rep("tự đo góc quay 7 hướng (< 4°)", ok, str(got))
no_h = VS.solve(dict(image=sd, world=ws, conf=np.ones(len(sd)), fps=25.0), rig, dict(neutral='OFF'))
fwd = -no_h['rot']["Hip_Master"][:, :, 1].mean(0)
rep("không khai góc gì, nhân vật vẫn nhìn thẳng", abs(math.degrees(math.atan2(fwd[0], -fwd[1]))) < 4)
bad3 = ws.copy()
bad3[..., 2] *= -1                                         # chiều sâu nhận ngược: 3D bảo quay bên kia
rep("3D nhận ngược bên thì tin mũi và mũi chân trên hình", abs(math.degrees(VS.heading_of(
    dict(image=sd, world=bad3, conf=np.ones(len(sd)), fps=25.0))) + 90) < 6)

cross = sd.copy()
cross[..., 0] += np.linspace(0, 900, len(sd))[:, None]
c_, s_ = math.cos(0.3), math.sin(0.3)
weak = ws @ np.array([[c_, 0, s_], [0, 1, 0], [-s_, 0, c_]])
h_ = math.degrees(VS.heading_of(dict(image=cross, world=weak, conf=np.ones(len(sd)), fps=25.0)))
rep("chạy ngang khung: 3D đo hụt vẫn ra đúng 90°", abs(abs(h_) - 90) < 1e-6, "%.1f" % h_)

# cắt cảnh
rng = np.random.default_rng(1)
room, room2 = rng.random((18, 32)), rng.random((18, 32))
TH = np.stack([room] * 30 + [room2] * 30) + rng.normal(0, 0.01, (60, 18, 32))
rep("cắt cảnh nhìn trên hình", VW.shots(TH).tolist() == [0] * 30 + [1] * 30)
TH = np.stack([room] * 60) + rng.normal(0, 0.01, (60, 18, 32))
TH[25:35] *= np.abs(np.linspace(-1, 1, 10))[:, None, None]
q = VW.shots(TH)
rep("chuyển cảnh mờ dần: bỏ đoạn mờ, tách hai cảnh", q[0] == 0 and q[-1] == 1 and (q[28:32] == -1).all(), str(q.tolist()))
TH = np.stack([np.roll(room, i // 3, 1) * 0.15 + 0.7 for i in range(60)])
rep("người chạy ngang khung không bị coi là cắt cảnh", (VW.shots(TH) == 0).all())


class Half:
    """Dò cả ảnh chỉ ra một người, dò nửa trái mới ra người kia."""
    def people(self, img):
        return [(0.9, (70, 50, 100, 0.0))] if img.shape[1] == 100 else [(0.9, (150, 50, 100, 0.0))]


a_, b_ = VW.two(Half(), np.zeros((12, 100, 200, 3), np.uint8))
rep("hai người cùng khung: dò thêm từng nửa ảnh", b_ is not None and {a_[0], b_[0]} == {150, 70}, "%s %s" % (a_, b_))

# hai cảnh hai góc nối nhau, giữa là đoạn chuyển
join = lambda x, y: np.concatenate([x, np.zeros((6,) + x.shape[1:]), y])
n1 = len(sd)
two_shots = dict(image=join(sd, fr), world=join(ws, wf), conf=join(np.ones(n1), np.ones(n1)), fps=25.0, first=1,
                 shot=np.r_[np.zeros(n1), -np.ones(6), np.ones(n1)].astype(int))
sc_ = VS.scenes(two_shots)
rep("hai cảnh, mỗi cảnh một góc", sc_ == [(0, n1), (n1 + 6, 2 * n1 + 6)] and
    [round(p['heading'] * 2 / math.pi) for p in VS.prepare(two_shots, {})] == [-1, 0], str(sc_))
so = VS.solve(two_shots, rig, dict(neutral='OFF'))
y = np.degrees(np.arctan2(-so['rot']["Hip_Master"][:, 0, 1], so['rot']["Hip_Master"][:, 1, 1]))
rep("nhân vật không quay người khi máy đổi góc", np.abs(np.median(y[:n1])) < 4 and np.abs(np.median(y[n1:])) < 4
    and len(y) == 2 * n1 and so['frames'][n1] == n1 + 6, "%.1f %.1f" % (np.median(y[:n1]), np.median(y[n1:])))
so = VS.solve(two_shots, rig, dict(neutral='OFF', cycle=True, cycle_len=24))
rep("gộp vòng của hai cảnh", so['loop']['scenes'] == 2 and so['loop']['gait'] and np.ptp(so['foot']['L'][:, 1]) > 0.4 * leg,
    "%s" % so['loop'])
rep("bỏ một cảnh", len(VS.solve(two_shots, rig, dict(neutral='OFF', off=(0,)))['hips']) == n1)
U.save_track(two_shots, 1, "gia.mp4")
rep("giao diện: danh sách cảnh, tích bỏ", len(U.scene_list(U.load_track())) == 2
    and bpy.ops.srp.video_scene(index=0) == {'FINISHED'} and U.off() == [0]
    and bpy.ops.srp.video_scene(index=1) == {'CANCELLED'}
    and U.scene_frame(ctx, U.load_track(), 3) is None and U.scene_frame(ctx, U.load_track(), n1 + 6) is not None
    and "bên phải" in U.scene_list(U.load_track())[0][2] and "trước mặt" in U.scene_list(U.load_track())[1][2],
    str(U.scene_list(U.load_track())))
gone = dict(both, image2=None, conf=np.r_[np.ones(40), np.zeros(20), np.ones(n1 - 60)])
rep("người ra khỏi khung rồi vào lại là hai cảnh", len(VS.scenes(gone)) == 2)
rep("không còn ô chọn góc quay", not hasattr(st, "view") and not hasattr(st, "angle"))
D, _m = VS.joints_dual(both, dict(VS.DEFAULTS, smooth=0.0), VS.pair(both))
g = D[:, 27, 1] - D[:, 28, 1]
w = -0.6 * np.sin(2 * np.pi * np.arange(len(g)) / W)
rep("ghép hai góc: đúng chiều và độ sâu bước chân", np.abs(g * 0.6 / np.ptp(g) * 2 - w).max() < 0.12,
    "%.3f" % np.abs(g * 0.6 / np.ptp(g) * 2 - w).max())
for name, tr, h in (("hai góc", both, 0.0), ("một góc nghiêng", dict(both, image2=None), math.radians(-90))):
    so = VS.solve(tr, rig, dict(cycle=True, cycle_len=24, heading=h, neutral='OFF'))
    fy = np.array([so['foot'][s][:, 1] for s in 'LR'])
    L2 = VS.LOOP // 2
    rep("gộp chu kỳ, %s: đúng vòng, khép kín, hai bên cân" % name, so['loop']['gait'] and abs(so['loop']['period'] - W) < 1
        and len(so['hips']) == VS.LOOP + 1 and np.abs(so['joint'][0] - so['joint'][-1]).max() < 1e-6
        and np.abs(fy[0][:L2] - fy[1][L2:2 * L2]).max() < 0.03 * leg, "%s" % so['loop'])
    rep("  chân trụ trượt về sau, không bị khoá chết", np.ptp(fy[0]) > 0.4 * leg and len(VS.key_frames(so)) == 9)
try:
    VS.solve(dict(fake(), image=fake()['image'][:8], world=fake()['world'][:8], conf=np.ones(8)), rig, dict(cycle=True))
    rep("không có chu kỳ thì báo lỗi", False)
except ValueError as error:
    rep("không có chu kỳ thì báo lỗi", "lặp lại" in str(error) or "chu kỳ" in str(error), str(error)[:40])
# ------------------------------------------------------------ đầu
from rig_tam_hanh import videohead as VH


def faces(tr, H, views):
    """Vẽ khớp mặt của đầu mẫu xoay H vào các góc quay; tai bị che thì cho sai hẳn."""
    out = {k: (v.copy() if hasattr(v, "copy") else v) for k, v in tr.items()}
    for key, h in views:
        m = VS.rotz(-h)
        q = np.einsum('ij,njk,mk->nmi', m, H, VH.MODEL)
        o = np.einsum('ij,njk,mk->nmi', m, H, VH.OUT)[..., 1]
        n = len(q)
        out[key][:n, VH.PTS, 0] = 300 + 150 * q[..., 0] + np.where(o > 0.5, 25, 0)
        out[key][:n, VH.PTS, 1] = 160 - 150 * q[..., 2]
        out[key][:n, VH.PTS, 2] = np.where(o > 0.5, 0.45, 0.9)
        if key == 'image':
            out['world'][:n, VH.PTS] = np.stack([q[..., 0], -q[..., 2], q[..., 1]], -1) * 0.8
    return out


def off(A, B):
    return np.degrees(np.arccos(np.clip((np.einsum('nij,nij->n', A, B) - 1) / 2, -1, 1)))


g = np.arange(len(fr)) / len(fr) * 2 * math.pi
turn = np.stack([0.7 * np.sin(g), 0.35 * np.sin(2 * g), 0.25 * np.cos(g)], 1)
H = VH.euler(turn)
rep("đầu mẫu: quay trái +X, ngửa +Z", np.allclose(-VH.euler(np.array([[math.pi / 2, 0, 0]]))[0][:, 1], (1, 0, 0))
    and -VH.euler(np.array([[0, 0.5, 0]]))[0][2, 1] > 0.4)
for name, key, h, limit in (("trước mặt", fr, 0.0, 6), ("bên trái", walk(math.radians(90))[0], math.radians(90), 9)):
    tr = faces(dict(image=key, world=np.zeros((len(fr), 33, 3)), conf=np.ones(len(fr)), fps=25.0), H, (('image', h),))
    got = VH.frames(tr, dict(VS.DEFAULTS, heading=h, smooth=0.0), None, VS.gauss, VS.fill)
    e = off(H, got)
    rep("hướng đầu, máy quay %s, tai bị che sai hẳn (< %d°)" % (name, limit), e.mean() < limit, "%.1f° / %.1f°" % (e.mean(), e.max()))
tr = faces(both, H, (('image', math.radians(-90)), ('image2', 0.0)))
got = VH.frames(tr, dict(VS.DEFAULTS, smooth=0.0), VS.pair(tr), VS.gauss, VS.fill)
rep("hướng đầu từ hai góc (< 4°)", off(H, got).mean() < 4, "%.1f°" % off(H, got).mean())
up20 = VH.euler(np.tile([0, math.radians(20), 0], (len(fr), 1)))
so = VS.solve(faces(both, up20, (('image', math.radians(-90)), ('image2', 0.0))), rig, dict(cycle=True, neutral='OFF'))
fw = -so['rot']["Head"][:, :, 1]
rep("ngửa mặt suốt đoạn thì rig cũng ngửa, không bị trừ mất", abs(math.degrees(math.asin(fw[:, 2].mean())) - 20) < 4,
    "%.1f°" % math.degrees(math.asin(fw[:, 2].mean())))
look = np.zeros((len(fr), 3))
look[45:60, 0] = math.radians(50)                          # ngoái đúng một lần
look = VS.gauss(look, 2.0)
tr = faces(both, VH.euler(look), (('image', math.radians(-90)), ('image2', 0.0)))
yaw = lambda so: np.degrees(np.arctan2(-so['rot']["Head"][:, 0, 1], so['rot']["Head"][:, 1, 1]))
a, b = (VS.solve(tr, rig, dict(cycle=True, cycle_len=24, neutral='OFF', head_full=f)) for f in (False, True))
m = b['loop'].get('turns', 0)
rep("gộp chu kỳ + đầu diễn: cú ngoái một lần còn nguyên, khép vòng", yaw(a).max() < 12 and 38 < yaw(b).max() < 62 and m >= 2
    and len(b['hips']) == m * VS.LOOP + 1 and abs(yaw(b)[0] - yaw(b)[-1]) < 1 and len(VS.key_frames(b)) == 8 * m + 1,
    "%.0f° -> %.0f°, %d vòng" % (yaw(a).max(), yaw(b).max(), m))
d = dict(VS.DEFAULTS)
D2, _m = VS.joints_dual(tr, d, VS.pair(tr))
much = VS.cycle_of(tr, d)[1]
quiet = faces(both, up20, (('image', math.radians(-90)), ('image2', 0.0)))
little = VS.cycle_of(quiet, d)[1]
rep("tự nhận ra đầu có diễn", much > 25 and little < 10, "%.1f° / %.1f°" % (much, little))
rep("đổi bố cục khớp giữ mắt", np.allclose(VW.to33(k)[:, [2, 5], :2], k[:, [1, 2], :2]))
no = {q: (v.copy() if hasattr(v, "copy") else v) for q, v in both.items()}
for q in ('image', 'image2'):
    no[q][:, VH.PTS, 2] = 0
rep("không có khớp mặt thì đầu theo thân, không lỗi", "Head" not in VS.solve(no, rig, dict(neutral='OFF'))['rot'])
U.save_track(both, 1, "gia.mp4")
rep("lưu cả góc thứ hai", U.load_track()['image2'].shape == fr.shape)
st.cycle, st.cycle_len, st.name, st.neutral = True, 24, "T_vong", 'OFF'
bpy.ops.srp.video_build()
act = rig.animation_data.action
rep("dựng một vòng: 9 key, 24 frame, lặp", act.use_cyclic and tuple(act.frame_range) == (5, 29)
    and len(next(f for f in compat.action_fcurves(act) if "location" in f.data_path).keyframe_points) == 9, str(act.frame_range[:]))
bpy.ops.srp.video_build(every=True)
act = rig.animation_data.action
rep("dựng mọi frame của vòng", tuple(act.frame_range) == (5, 29)
    and len(next(f for f in compat.action_fcurves(act) if "location" in f.data_path).keyframe_points) == 25)
st.cycle = False

# ------------------------------------------------------------ đọc video (Blender tự render)
OUT = bpy.app.tempdir
s2 = bpy.data.scenes.new("Quay")
cam = bpy.data.objects.new("CamT", bpy.data.cameras.new("CamT"))
s2.collection.objects.link(cam)
s2.camera = cam
cam.location = (0, -6, 0)
cam.rotation_euler = (math.pi / 2, 0, 0)
me = bpy.data.meshes.new("M")
me.from_pydata([(-1, 0, -1), (1, 0, -1), (1, 0, 1), (-1, 0, 1)], [], [(0, 1, 2, 3)])
box = bpy.data.objects.new("Vuong", me)
s2.collection.objects.link(box)
for f, x in ((1, -1.5), (8, 1.5)):
    box.location.x = x
    box.keyframe_insert("location", frame=f)
s2.frame_start, s2.frame_end = 1, 8
s2.render.engine = 'BLENDER_WORKBENCH'
s2.render.resolution_x, s2.render.resolution_y, s2.render.fps = 128, 96, 24
s2.render.image_settings.media_type = 'VIDEO'
s2.render.image_settings.file_format = 'FFMPEG'
s2.render.ffmpeg.format = 'MPEG4'
s2.render.ffmpeg.codec = 'H264'
path = s2.render.filepath = os.path.join(OUT, "thu.mp4")
with ctx.temp_override(scene=s2):
    bpy.ops.render.render(animation=True)
w, h, n, fps = VP.video_info(path)
rep("đọc thông số video", (w, h, n) == (128, 96, 8) and abs(fps - 24) < 0.1)
now, scenes = sc.frame_current, len(bpy.data.scenes)
rd = VP.Reader(path, 3, 4)
for i in range(rd.count):
    rd.read(i)
F = np.load(rd.finish())
bright = [float((f[..., 0].astype(float) * np.arange(128)).sum() / max(f[..., 0].sum(), 1)) for f in F]
rep("mỗi frame đọc ra một ảnh khác nhau, đúng thứ tự", F.shape == (4, 96, 128, 3) and not rd.still
    and bright == sorted(bright) and bright[-1] - bright[0] > 3, str([round(x, 1) for x in bright]))
d = rd.dir
rd.clean()
rep("đọc video không đụng scene của người dùng, không để lại file",
    sc.frame_current == now and len(bpy.data.scenes) == scenes and not os.path.exists(d))
from rig_tam_hanh import uikit
bpy.ops.srp.zone(zone='VIDEO')
on = U.SRP_PT_video.poll(ctx)
ctx.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode='POSE')
stay = uikit.zone(ctx) == 'VIDEO'
bpy.ops.object.mode_set(mode='OBJECT')
bpy.ops.srp.zone(zone='ANIM')
rep("khu Video trong panel Rig Tẩm Hành, vào Pose Mode không bị đẩy sang khu khác",
    on and stay and not U.SRP_PT_video.poll(ctx) and U.SRP_PT_video.bl_category == "Rig Tẩm Hành")
print("TỔNG %d/%d" % (sum(results), len(results)))
