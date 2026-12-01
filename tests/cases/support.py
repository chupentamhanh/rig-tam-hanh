"""Support bone, pole tay theo Root, khám khớp lệch và chi cong. Dựng rig trên mesh tạm."""
import math

import addon_utils
import bpy
import numpy as np
from mathutils import Matrix, Vector

addon_utils.enable("rig_tam_hanh", default_set=False)
from rig_tam_hanh import (build, generate, health, refrig, refsync, rigdef, snap, support,
                          topoweights, unityexport as UE)

ctx = bpy.context
results = []


def rep(name, ok, detail=""):
    results.append(bool(ok))
    print("[%s] %s %s" % ("ĐẠT" if ok else "HỎNG", name, detail))


bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, 0.9))
box = ctx.object
box.scale = (0.5, 0.3, 1.8)
bpy.ops.object.transform_apply(scale=True)
ref = refrig.ensure_ref(ctx, "T_Ref", box)
refrig.add_part(ctx, ref, 'HIPS', mesh_object=box)
refrig.add_part(ctx, ref, 'SPINE', socket="Hips", mesh_object=box)
for side in 'LR':
    refrig.add_part(ctx, ref, 'ARM', side=side, inst=1, socket="Spine.003", mesh_object=box)
    refrig.add_part(ctx, ref, 'HAND', side=side, socket=refrig.bone_name("Hand_Master", 1, side),
                    mesh_object=box, fingers=2, thumb=True)
    refrig.add_part(ctx, ref, 'LEG', side=side, inst=1, socket="Hips", mesh_object=box)
plan, err = generate.build_plan(generate.snapshot(ref), {
    k: {b: g.name for b, g in v.items()} for k, v in refrig.parts_in(ref).items()})
rig = generate.build_skeleton(ctx, plan, "T_Rig")
build.apply_logic(ctx, rig)
for l in rigdef.limbs_for(rig):
    snap.calibrate_pole(ctx, rig, l)
B, P = rig.data.bones, rig.pose.bones
limbs = {l.name: l for l in rigdef.limbs_for(rig)}

# ---------------------------------------------------------------- pole
rep("pole tay theo Root, pole chân theo control",
    all(B["ElbowPole." + s].parent.name == "Root" and B["Pole." + s].parent.name == "LegIK." + s
        for s in "LR"))
rep("FK / IK vẫn khớp", not build.verify_switching(ctx, rig), str(build.verify_switching(ctx, rig)))


def set_ik(value):
    for l in limbs.values():
        P[rigdef.PROP_BONE][l.prop] = value
    rig.update_tag()
    ctx.scene.frame_set(ctx.scene.frame_current)
    ctx.view_layer.update()


def zero():
    for pb in P:
        pb.matrix_basis = Matrix()
    ctx.view_layer.update()


set_ik(1.0)
before = P["Forearm.L"].matrix.to_quaternion()
c = P["ArmIK.L"]
h = c.matrix.translation.copy()
c.matrix = Matrix.Translation(h) @ Matrix.Rotation(math.radians(90), 4, 'X') @ Matrix.Translation(-h) @ c.matrix
ctx.view_layer.update()
turn = math.degrees(before.rotation_difference(P["Forearm.L"].matrix.to_quaternion()).angle)
rep("xoay ArmIK 90° không lật cẳng tay", min(turn, 360 - turn) < 1.0, "%.2f°" % turn)
zero()
set_ik(0.0)

# ------------------------------------------------- mesh ống theo tay chân


def tube(limb, rings=41, seg=12, radius=0.035):
    pts = [B[limb.deform[0]].head_local, B[limb.deform[0]].tail_local, B[limb.deform[1]].tail_local,
           B[limb.deform[2]].tail_local]
    verts, owner = [], []
    for k in range(3):
        a, b = pts[k], pts[k + 1]
        z = (b - a).normalized()
        x = z.orthogonal().normalized()
        y = z.cross(x)
        for i in range(rings):
            c = a.lerp(b, i / (rings - 1))
            for j in range(seg):
                t = 2 * math.pi * j / seg
                verts.append(c + (x * math.cos(t) + y * math.sin(t)) * radius)
                owner.append((k, i / (rings - 1)))
    faces = [(r * seg + j, r * seg + (j + 1) % seg, (r + 1) * seg + (j + 1) % seg, (r + 1) * seg + j)
             for r in range(3 * rings - 1) for j in range(seg)]
    return verts, owner, faces


def body(width):
    """Ống tay chân; mỗi khớp chuyển tuyến tính trong ±width chiều dài xương."""
    V, F, rows = [], [], []
    for l in limbs.values():
        v, o, f = tube(l)
        n = len(V)
        V += v
        F += [tuple(i + n for i in q) for q in f]
        root = B[l.deform[0]].parent.name
        for k, u in o:
            w = {}
            if u < width:
                w[l.deform[k - 1] if k else root] = 0.5 * (1 - u / width)
            if u > 1 - width and k < 2:
                w[l.deform[k + 1]] = 0.5 * (1 - (1 - u) / width)
            w[l.deform[k]] = 1 - sum(w.values())
            rows.append(w)
    me = bpy.data.meshes.new("Body")
    me.from_pydata([tuple(p) for p in V], [], F)
    ob = bpy.data.objects.new("Body", me)
    ctx.scene.collection.objects.link(ob)
    for i, w in enumerate(rows):
        for n, x in w.items():
            (ob.vertex_groups.get(n) or ob.vertex_groups.new(name=n)).add([i], x, 'REPLACE')
    ob.modifiers.new("Armature", 'ARMATURE').object = rig
    ob.parent = rig
    return ob


def rows(ob):
    vg = ob.vertex_groups
    return [{vg[g.group].name: g.weight for g in v.groups if g.weight > 0} for v in ob.data.vertices]


def far(a, b):
    return max(max([abs(x.get(k, 0) - y.get(k, 0)) for k in set(x) | set(y)] or [0]) for x, y in zip(a, b))


def shape(ob):
    ctx.view_layer.update()
    e = ob.evaluated_get(ctx.evaluated_depsgraph_get())
    m = e.to_mesh()
    out = np.array([tuple(e.matrix_world @ v.co) for v in m.vertices])
    e.to_mesh_clear()
    return out


ob = body(0.2)
W0, rest0 = rows(ob), shape(ob)
bones0 = {b.name: (b.matrix_local.copy(), b.parent and b.parent.name, b.use_connect) for b in B}

# ------------------------------------------------------------- tạo support
made, done = support.add(ctx, rig, support.ORDER)
B, P = rig.data.bones, rig.pose.bones
names = support.support_bones(rig)
rep("đủ 24 support bone + 2 xương đo bàn chân", made == 26
    and sum(n.startswith("Sup_") for n in names) == 24, "%d" % made)
rep("xương cũ không đổi", all(n in B and (B[n].matrix_local.translation - m.translation).length < 1e-6
    and (B[n].parent and B[n].parent.name) == p and B[n].use_connect == c
    for n, (m, p, c) in bones0.items()))
rep("nằm trong collection Support đang ẩn, không widget",
    all([c.name for c in B[n].collections] == ["Support"] and P[n].custom_shape is None for n in names)
    and not rig.data.collections_all["Support"].is_visible)
rep("driver hợp lệ", all(f.driver.is_valid for f in rig.animation_data.drivers))
R = rows(ob)
rep("tối đa 4 xương, tổng weight giữ nguyên",
    max(len(r) for r in R) <= 4 and max(abs(sum(a.values()) - sum(b.values())) for a, b in zip(R, W0)) < 1e-3)
rep("tư thế nghỉ không xê dịch", np.abs(shape(ob) - rest0).max() < 1e-5)
rep("mọi support bone deform đều có weight",
    all(any(r.get(n, 0) > 0.1 for r in R) for n in names if B[n].use_deform),
    str([n for n in names if B[n].use_deform and not any(r.get(n, 0) > 0.1 for r in R)]))


def local_angle(n):
    p = P[n]
    q = ((p.parent.bone.matrix_local.inverted() @ p.bone.matrix_local).inverted()
         @ (p.parent.matrix.inverted() @ p.matrix)).to_quaternion()
    a = math.degrees(q.angle)
    return min(a, 360 - a)


P["Hand_Master_FK.L"].matrix_basis = Matrix.Rotation(math.radians(60), 4, 'Y')
P["ForearmFK.L"].matrix_basis = Matrix.Rotation(math.radians(60), 4, 'X')
P["BicepFK.L"].matrix_basis = Matrix.Rotation(math.radians(40), 4, 'Y')
rig.update_tag()
ctx.view_layer.update()
got = [local_angle(n + ".L") for n in ("Sup_ForearmTwist1", "Sup_ForearmTwist2", "Sup_Elbow",
                                       "Sup_BicepTwist1", "Sup_BicepTwist2")]
rep("xoắn và nửa khớp đúng góc", np.allclose(got, (27, 52.8, 30, 30, 16), atol=0.3),
    str([round(x, 1) for x in got]))
zero()

# bàn chân cụp sâu: xương xoắn cẳng chân không được lật
worst, last = 0.0, None
for deg in range(-60, 61, 5):
    P["FootFK.L"].matrix_basis = (Matrix.Rotation(math.radians(-50), 4, 'X')
                                  @ Matrix.Rotation(math.radians(deg), 4, 'X')
                                  @ Matrix.Rotation(math.radians(20), 4, 'Z'))
    ctx.view_layer.update()
    q = (P["Sup_ShinTwist.L"].parent.matrix.inverted() @ P["Sup_ShinTwist.L"].matrix).to_quaternion()
    if last is not None:
        a = math.degrees(last.rotation_difference(q).angle)
        worst = max(worst, min(a, 360 - a))
    last = q
rep("xoắn cẳng chân không lật khi cụp sâu bàn chân", worst < 10, "bước 5° nhảy tối đa %.1f°" % worst)
zero()

# xoay cả người: support bone đứng yên so với cha
P["Root"].matrix_basis = Matrix.Rotation(1.2, 4, 'Y')
ctx.view_layer.update()
rep("xoay Root không làm support bone chạy", max(local_angle(n) for n in names) < 0.05)
zero()

# ------------------------------------------------- tạo lại / gỡ
R1 = rows(ob)
made, _d = support.add(ctx, rig, support.ORDER)
rep("tạo lại không thêm xương, weight không trôi", made == 0 and far(R1, rows(ob)) < 0.01,
    "%.4f" % far(R1, rows(ob)))
support.add(ctx, rig, ('elbow', 'forearm'))
rep("bỏ bớt nhóm thì xương và nhóm vertex thừa bị gỡ",
    {n.split(".")[0] for n in support.support_bones(rig)}
    == {"Sup_Elbow", "Sup_ForearmTwist1", "Sup_ForearmTwist2"}
    and support.groups_of(rig) == ('forearm', 'elbow')
    and not any(g.name.startswith("Sup_Knee") for g in ob.vertex_groups))
support.add(ctx, rig, support.ORDER)
support.remove(ctx, rig)
rep("gỡ: trả weight về như trước", far(W0, rows(ob)) < 0.03 and not support.support_bones(rig)
    and not any(rigdef.is_support(g.name) for g in ob.vertex_groups), "%.4f" % far(W0, rows(ob)))
rep("gỡ: hết driver và collection Support",
    not any("Sup" in f.data_path for f in rig.animation_data.drivers)
    and "Support" not in rig.data.collections_all)

# ------------------------------------------------- khám chi cong ngoài khớp
rep("chuyển tiếp gọn: khám không báo chi cong", not support.leaks(rig, ob),
    str([(l.name, j, b, round(p, 3)) for l, j, b, _e, p in support.leaks(rig, ob)]))
bad = body(0.9)
hits = {(j, b) for _l, j, b, _e, _p in support.leaks(rig, bad)}
rep("chuyển tiếp lan rộng: khám báo cổ tay, khuỷu, gối",
    ("cổ tay", "Forearm.L") in hits and ("khuỷu", "Forearm.L") in hits and ("gối", "Shin.L") in hits, str(sorted(hits)))
before = {(l.name, j, b): e for l, j, b, e, _p in support.leaks(rig, bad)}
support.add(ctx, rig, ('wrist', 'elbow', 'knee', 'ankle'))
after = {(l.name, j, b): e for l, j, b, e, _p in support.leaks(rig, bad)}
rep("tạo support bone không làm chi cong hơn",
    all(e <= before.get(k, 0) * 1.05 + 1e-4 for k, e in after.items()))
bpy.data.objects.remove(bad)

# ------------------------------------------------- không bị coi là chuỗi phụ
B["Sup_Elbow.L"][rigdef.TAG_CHAIN] = True
codes = [f.code for f in health.run(ctx, rig)]
rep("khám báo nhãn chuỗi phụ gắn nhầm", "SUP_CHUOI" in codes, str(codes))
rep("xuất Unity không giữ support bone dù mang nhãn nhầm", "Sup_Elbow.L" not in UE.chain_bones(rig))
for o in list(bpy.data.objects):
    if o.type == 'ARMATURE' and o is not rig:
        bpy.data.objects.remove(o)
ref, _n = refsync.ref_from_rig(ctx, rig)
rep("dựng ref từ rig bỏ qua support bone", not any(rigdef.is_support(b.name) for b in ref.data.bones))

# dời khớp gối ra ngoài 2 cm (lỗi đã gặp): support bone đi theo, khám báo gập lệch
rep("khớp thẳng hàng: khám không báo gập lệch", "GAP_LECH" not in codes)
ctx.view_layer.objects.active = ref
bpy.ops.object.mode_set(mode='EDIT')
for s, f in (("L", 1), ("R", -1)):
    e = ref.data.edit_bones
    p = e["Shin." + s].head + Vector((0.03 * f, 0, 0))
    e["Shin." + s].head = p
    e["Thigh." + s].tail = p
bpy.ops.object.mode_set(mode='OBJECT')
result, error = refsync.apply_ref(ctx, ref, rig)
B = rig.data.bones
rep("áp ref: support bone đi theo khớp mới",
    error is None and (B["Sup_Knee.L"].head_local - B["Shin.L"].head_local).length < 1e-5)
rep("áp ref: không gắn nhãn chuỗi phụ cho support bone",
    not any(B[n].get(rigdef.TAG_CHAIN) for n in support.support_bones(rig)))
hit = [f.message for f in health.run(ctx, rig) if f.code == "GAP_LECH"]
rep("khám báo gối gập lệch pole", len(hit) == 2 and all("gối" in m for m in hit), str(hit))
limb = {l.name: l for l in rigdef.limbs_for(rig)}["LEG.L"]
rep("lỗi này pole_angle không bắt được", (snap.rest_ik_gap(ctx, rig, limb) or 0) < 0.002)

# ------------------------------------------------- tính lại weight theo lưới
names, _W, _info = topoweights.compute(ob, rig)
rep("weight theo lưới không tính support bone", not any(rigdef.is_support(n) for n in names))
ob.vertex_groups.clear()                # bind ghi weight mới, không có support bone
for i, w in enumerate(W0):
    for n, x in w.items():
        (ob.vertex_groups.get(n) or ob.vertex_groups.new(name=n)).add([i], x, 'REPLACE')
support.repaint(rig)
rep("chia lại sau khi bind", all(any(r.get(n, 0) > 0.1 for r in rows(ob)) for n in ("Sup_Elbow.L", "Sup_Knee.R")))
rep("operator tạo / gỡ", bpy.ops.srp.support_add() == {'FINISHED'}
    and bpy.ops.srp.support_remove() == {'FINISHED'})
print("TỔNG %d/%d" % (sum(results), len(results)))
