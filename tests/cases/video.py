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
st.view, st.neutral, st.name, st.start, st.smooth = '0', 'OFF', "T_block", 5, 0.0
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
rep("tự nhận góc trước / góc nghiêng", VS.guess_heading(both) == -90 and VS.pair(both) is not None
    and VS.guess_heading(dict(both, image=fr)) == 0 and VS.pair(dict(image=fr, conf=both['conf'])) is None)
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
