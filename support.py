"""Support bone: xương phụ chống thắt khi xoắn và giữ thể tích khi gập khớp.

Hai loại, đều là con của xương chi, ẩn trong collection "Support", không widget:

- XOẮN (`Sup_ForearmTwist1`...): driver đọc góc xoắn (swing-twist quanh trục dọc)
  của xương chi. Cẳng tay / cẳng chân chia bớt xoắn của bàn tay / bàn chân; bắp
  tay / đùi xoắn NGƯỢC để đầu trên đứng yên.
- NỬA KHỚP (`Sup_Elbow`...): Copy Rotation một nửa góc của xương dưới.

Weight lấy từ chính weight đang có, không bind lại: xoắn chia lại phần của xương
chi theo chiều dọc, nửa khớp lấy phần hai xương cùng kéo (2 * min) -- và CHỈ trong
vùng sát khớp. Để nó lan theo cả vùng chuyển tiếp thì chi bị cong theo khớp: đã
mắc đúng lỗi đó, cẳng tay cong 31 mm khi gập cổ tay 85 độ.

Unity: driver và constraint không đi theo FBX, support bone chỉ chạy theo animation
bake từ Blender; bật "Chỉ xương Humanoid" thì chúng được dồn về xương cha.
"""

import math

import bpy
import numpy as np
from bpy.props import BoolProperty
from mathutils import Matrix

from . import cloth, compat, rigdef

COLLECTION = "Support"
GROUPS_KEY = "srp_support"          # tren armature: cac nhom da tao
MAX_INF = 4
MIN_W = 0.004

# Nhom nua khop: (ten, loai chi, xuong cha, xuong duoi, (r0, r1) theo ban kinh chi,
# tran (r0, r1) theo do dai xuong ngan hon)
HALF = {
    'shoulder': ("Sup_Shoulder", 'ARM', None, 0, (1.2, 2.6), (0.25, 0.50)),
    'elbow': ("Sup_Elbow", 'ARM', 0, 1, (1.2, 2.6), (0.25, 0.50)),
    'wrist': ("Sup_Wrist", 'ARM', 1, 2, (0.8, 1.8), (0.15, 0.35)),
    'hip': ("Sup_Hip", 'LEG', None, 0, (1.2, 2.2), (0.30, 0.55)),
    'knee': ("Sup_Knee", 'LEG', 0, 1, (1.0, 2.2), (0.20, 0.40)),
    'ankle': ("Sup_Ankle", 'LEG', 1, 2, (0.7, 1.8), (0.12, 0.35)),
}
# Nhom xoan: [(ten, xuong chi, dau, duoi (phan chieu dai), xuong nguon, he so)]
TWIST = {
    'bicep': ('ARM', (("Sup_BicepTwist1", 0, 0.0, 0.25, 0, -0.75),
                      ("Sup_BicepTwist2", 0, 0.40, 0.65, 0, -0.40))),
    'forearm': ('ARM', (("Sup_ForearmTwist1", 1, 0.45, 0.70, 2, 0.45),
                        ("Sup_ForearmTwist2", 1, 0.80, 1.0, 2, 0.88))),
    'thigh': ('LEG', (("Sup_ThighTwist", 0, 0.10, 0.40, 0, -0.60),)),
    'shin': ('LEG', (("Sup_ShinTwist", 1, 0.65, 1.0, 2, 0.60),)),
}
MCH_FOOT = "SupMch_Foot"            # ban chan lech truc cang chan: do xoan qua xuong nay
ORDER = ('bicep', 'forearm', 'elbow', 'wrist', 'shoulder', 'shin', 'knee', 'ankle',
         'thigh', 'hip')


def support_bones(rig):
    return [b.name for b in rig.data.bones if rigdef.is_support(b.name)]


def groups_of(rig):
    """Nhom support dang co tren rig."""
    raw = rig.data.get(GROUPS_KEY)
    if raw:
        return tuple(g for g in ORDER if g in str(raw).split(","))
    have = {n.split(".")[0] for n in support_bones(rig)}
    out = [g for g, row in HALF.items() if row[0] in have]
    out += [g for g, (_k, rows) in TWIST.items() if rows[0][0] in have]
    return tuple(g for g in ORDER if g in out)


def _name(base, limb):
    return rigdef.bone_name(base, limb.inst, limb.side)


def _limbs(rig):
    return [l for l in rigdef.limbs_for(rig) if not l.is_digitigrade(rig)]


# ------------------------------------------------------------------ xương

def _rows(rig, groups):
    """[(tên, cha, xương lấy hướng, limb, u0, u1, deform)] theo thứ tự cha trước con."""
    out = []
    B = rig.data.bones
    for limb in _limbs(rig):
        for g in ORDER:
            if g not in groups:
                continue
            if g in TWIST:
                kind, rows = TWIST[g]
                if kind != limb.kind:
                    continue
                if g == 'shin':
                    out.append((_name(MCH_FOOT, limb), limb.deform[1], limb.deform[1],
                                1.0, 1.1, False))
                for base, at, u0, u1, _src, _f in rows:
                    out.append((_name(base, limb), limb.deform[at], limb.deform[at], u0, u1, True))
            else:
                base, kind, up, dn, _r, _cap = HALF[g]
                if kind != limb.kind:
                    continue
                if up is None:
                    parent = B[limb.deform[0]].parent
                    if parent is None:
                        continue
                    parent = parent.name
                elif g == 'wrist' and 'forearm' in groups:
                    parent = _name("Sup_ForearmTwist2", limb)   # co tay da mang san do xoan
                else:
                    parent = limb.deform[up]
                out.append((_name(base, limb), parent, limb.deform[dn], 0.0, 0.22, True))
    return out


def place(rig, groups):
    """Đặt xương support theo xương chi hiện tại (tạo nếu thiếu). Gọi trong Edit Mode."""
    edit = rig.data.edit_bones
    made = []
    for name, parent, like, u0, u1, deform in _rows(rig, groups):
        src = edit.get(like)
        if src is None or parent not in edit:
            continue
        eb = edit.get(name)
        if eb is None:
            eb = edit.new(name)
            made.append(name)
        eb.use_connect = False
        eb.parent = edit[parent]
        axis = src.tail - src.head
        eb.head, eb.tail = src.head + axis * u0, src.head + axis * u1
        eb.align_roll(src.z_axis)
        eb.use_deform = deform
    return made


def _driver(rig, name, source, factor):
    pb = rig.pose.bones[name]
    pb.rotation_mode = 'XYZ'
    pb.driver_remove("rotation_euler", 1)
    d = pb.driver_add("rotation_euler", 1).driver
    d.type = 'SCRIPTED'
    var = d.variables.new()
    var.name = "t"
    var.type = 'TRANSFORMS'
    t = var.targets[0]
    t.id = rig
    t.bone_target = source
    t.transform_type = 'ROT_Y'
    t.rotation_mode = 'SWING_TWIST_Y'
    t.transform_space = 'LOCAL_SPACE'
    d.expression = "t*%g" % factor


def _copy_rotation(rig, name, target, label, influence, space='LOCAL'):
    pb = rig.pose.bones[name]
    for con in list(pb.constraints):
        pb.constraints.remove(con)
    con = pb.constraints.new('COPY_ROTATION')
    con.name = label
    con.target, con.subtarget = rig, target
    con.owner_space, con.target_space = 'LOCAL', space
    con.mix_mode = 'REPLACE'
    con.influence = influence
    return con


def wire(rig, groups):
    B = rig.data.bones
    for limb in _limbs(rig):
        for g in groups:
            if g in TWIST and TWIST[g][0] == limb.kind:
                for base, _at, _u0, _u1, src, f in TWIST[g][1]:
                    name, source = _name(base, limb), limb.deform[src]
                    if name not in B:
                        continue
                    if g == 'shin':
                        source = _name(MCH_FOOT, limb)
                        _copy_rotation(rig, source, limb.deform[2], "SUP_Foot", 1.0,
                                       'LOCAL_OWNER_ORIENT')
                    _driver(rig, name, source, f)
            elif g in HALF and HALF[g][1] == limb.kind:
                name = _name(HALF[g][0], limb)
                if name not in B:
                    continue
                con = _copy_rotation(rig, name, limb.deform[HALF[g][3]], "SUP_Half", 0.5)
                if g == 'wrist' and 'forearm' in groups:
                    con.use_y, con.euler_order = False, 'XZY'


def _collect(rig):
    col = rig.data.collections_all.get(COLLECTION) or rig.data.collections.new(COLLECTION)
    for name in support_bones(rig):
        bone = rig.data.bones[name]
        for c in list(bone.collections):
            c.unassign(bone)
        col.assign(bone)
        if rigdef.TAG_CHAIN in bone:
            del bone[rigdef.TAG_CHAIN]
    col.is_visible = False


class _EditMode:
    """Vào Edit Mode của rig rồi trả lại selection / active / mode / collection đang tắt."""

    def __init__(self, context, rig):
        self.context, self.rig = context, rig

    def __enter__(self):
        ctx = self.context
        vl = ctx.view_layer
        self.mode = ctx.mode
        self.active = vl.objects.active
        self.selected = [o.name for o in ctx.selected_objects]
        if ctx.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        self.hidden = self.rig.hide_get()
        self.rig.hide_set(False)
        vl.objects.active = self.rig
        bpy.ops.object.mode_set(mode='EDIT')
        return self.rig

    def __exit__(self, *_exc):
        vl = self.context.view_layer
        bpy.ops.object.mode_set(mode='OBJECT')
        self.rig.hide_set(self.hidden)
        for o in list(self.context.selected_objects):
            o.select_set(False)
        for name in self.selected:
            if name in vl.objects:
                vl.objects[name].select_set(True)
        vl.objects.active = self.active
        if self.mode == 'POSE' and self.active is not None and self.active.type == 'ARMATURE':
            bpy.ops.object.mode_set(mode='POSE')


def refit(context, rig):
    """Xương chi vừa dời: support bone đi theo. Không đụng weight."""
    if not support_bones(rig):
        return
    groups = groups_of(rig)
    with _EditMode(context, rig):
        place(rig, groups)
    _collect(rig)


# ------------------------------------------------------------------ weight

def rest_positions(ob, rig):
    """Vị trí nghỉ trong hệ rig, kể cả shape key đang bật (dáng béo là một shape key)."""
    M = rig.matrix_world.inverted() @ _world(ob)
    me = ob.data
    n = len(me.vertices)
    keys = me.shape_keys
    co = np.empty(n * 3)
    if keys is None or not keys.use_relative:
        me.vertices.foreach_get("co", co)
    else:
        blocks = keys.key_blocks
        blocks[0].data.foreach_get("co", co)
        for kb in blocks[1:]:
            if kb.mute or abs(kb.value) < 1e-6:
                continue
            a, b = np.empty(n * 3), np.empty(n * 3)
            kb.data.foreach_get("co", a)
            kb.relative_key.data.foreach_get("co", b)
            co += (a - b) * kb.value
    R = np.array(M)
    return co.reshape(n, 3) @ R[:3, :3].T + R[:3, 3]


def _world(ob):
    """matrix_world tính tay: object trong collection bị tắt thì matrix_world là số cũ."""
    if ob.parent is None:
        return ob.matrix_basis.copy()
    if ob.parent_type == 'OBJECT':
        return _world(ob.parent) @ ob.matrix_parent_inverse @ ob.matrix_basis
    return ob.matrix_world.copy()


def _read(ob, rig):
    names = [b.name for b in rig.data.bones if b.use_deform]
    col = {n: i for i, n in enumerate(names)}
    gi = {g.index: col[g.name] for g in ob.vertex_groups if g.name in col}
    W = np.zeros((len(ob.data.vertices), len(names)))
    for v in ob.data.vertices:
        for g in v.groups:
            j = gi.get(g.group)
            if j is not None:
                W[v.index, j] = g.weight
    return col, names, W


def _write(ob, names, old, new):
    """Ghi những vertex đã đổi; tối đa 4 xương. Giữ nguyên TỔNG weight của vertex."""
    rows = np.nonzero(np.abs(new - old).sum(1) > 1e-6)[0]
    for i in rows:
        total = old[i].sum()
        w = np.where(new[i] < MIN_W, 0.0, new[i])
        if (w > 0).sum() > MAX_INF:
            w[np.argsort(w, kind='stable')[:-MAX_INF]] = 0.0
        s = w.sum()
        if s <= 0:
            continue
        w *= total / s
        for j in np.nonzero((w > 0) | (old[i] > 0))[0]:
            vg = ob.vertex_groups.get(names[j])
            if w[j] > 0:
                (vg or ob.vertex_groups.new(name=names[j])).add([int(i)], float(w[j]), 'REPLACE')
            elif vg is not None:
                vg.remove([int(i)])
    ob.data.update()
    return len(rows)


def _spread(u, rows):
    """Chia phần của một xương cho các xương xoắn theo vị trí dọc u (0..1)."""
    if len(rows) == 2 and rows[0][5] < 0:               # bap tay: dung yen o dau tren
        t1 = np.clip(1 - u / 0.5, 0, 1)
        t2 = np.where(u < 0.5, u / 0.5, np.clip(1 - (u - 0.5) / 0.4, 0, 1))
        return [t1, t2]
    if len(rows) == 2:                                  # cang tay: xoan dan ve co tay
        t2 = np.clip((u - 0.5) / 0.45, 0, 1)
        return [np.where(u < 0.5, u / 0.5, 1 - t2), t2]
    if rows[0][5] < 0:
        return [np.clip(1 - u / 0.9, 0, 1)]
    return [np.clip((u - 0.3) / 0.6, 0, 1)]


def _side_of(rig, limb, X):
    """Vertex cùng phía với chi (xương đùi bên này không chia weight bên kia)."""
    x = rig.data.bones[limb.deform[0]].tail_local.x
    return X[:, 0] * x > 0 if abs(x) > 1e-4 else np.ones(len(X), bool)


def _tube_radius(P, axis, at, mask):
    """Bán kính chi quanh một điểm: trung vị khoảng cách tới trục của vertex gần đó."""
    d = P - at
    along = d @ axis
    r = np.linalg.norm(d - along[:, None] * axis, axis=1)
    near = mask & (np.abs(along) < np.maximum(r, 1e-6))
    return float(np.median(r[near])) if near.sum() >= 4 else None


def _fade(d, r0, r1):
    q = np.clip((d - r0) / max(r1 - r0, 1e-6), 0, 1)
    return 1 - q * q * (3 - 2 * q)


def _line(rig, name):
    b = rig.data.bones[name]
    h, t = np.array(b.head_local), np.array(b.tail_local)
    length = float(np.linalg.norm(t - h)) or 1e-6
    return h, (t - h) / length, length


def fold(ob, rig):
    """Trả weight của support bone về xương chi. Trả về số vertex đổi."""
    col, names, W = _read(ob, rig)
    new = W.copy()
    for limb in _limbs(rig):
        for g, (kind, rows) in TWIST.items():
            if kind == limb.kind:
                for base, at, *_r in rows:
                    j = col.get(_name(base, limb))
                    if j is not None:
                        new[:, col[limb.deform[at]]] += new[:, j]
                        new[:, j] = 0
        for g, (base, kind, up, dn, _r, _c) in HALF.items():
            j = col.get(_name(base, limb))
            if kind != limb.kind or j is None:
                continue
            parent = (limb.deform[up] if up is not None
                      else getattr(rig.data.bones[limb.deform[0]].parent, "name", None))
            ups, downs = _ends(rig, limb, g, col)
            half = new[:, j].copy()
            new[:, j] = 0
            # Nua ve tren, nua ve duoi, moi ben theo ti le dang co (long ban tay con
            # nhieu xuong Palm: don het ve Hand_Master la mat ti le cua chung).
            for part, end in ((ups, parent), (downs, limb.deform[dn])):
                total = new[:, part].sum(1)
                share = new[:, part] / np.maximum(total, 1e-9)[:, None]
                lone = total < 1e-6
                new[:, part] += share * (half / 2)[:, None]
                if end not in col:
                    end = names[part[0]] if part else limb.deform[dn]
                new[lone, col[end]] += half[lone] / 2
    return _write(ob, names, W, new)


def paint(ob, rig, groups):
    """Chia weight sang support bone từ weight đang có. Trả về số vertex đổi."""
    fold(ob, rig)
    col, names, W = _read(ob, rig)
    X = rest_positions(ob, rig)
    new = W.copy()
    for limb in _limbs(rig):
        side = _side_of(rig, limb, X)
        kids = {}                                       # xuong chi -> [no + xuong xoan cua no]
        for at, name in enumerate(limb.deform):
            kids[at] = [col[name]] if name in col else []
        for g in ORDER:
            if g not in groups or g not in TWIST or TWIST[g][0] != limb.kind:
                continue
            rows = TWIST[g][1]
            at = rows[0][1]
            cols = [col.get(_name(r[0], limb)) for r in rows]
            if not kids[at] or any(c is None for c in cols):
                continue
            h, axis, length = _line(rig, limb.deform[at])
            u = np.clip(((X - h) @ axis) / length, 0, 1)
            src = kids[at][0]
            w = new[:, src] * side
            for c, share in zip(cols, _spread(u, rows)):
                new[:, c] += w * share
                new[:, src] -= w * share
            kids[at] += cols
        for g in ORDER:
            if g not in groups or g not in HALF or HALF[g][1] != limb.kind:
                continue
            base, _k, up, dn, reach, cap = HALF[g]
            j = col.get(_name(base, limb))
            if j is None:
                continue
            h, axis, length = _line(rig, limb.deform[dn])
            ups, downs = _ends(rig, limb, g, col)
            ups += kids[up][1:] if up is not None else []
            downs += kids[dn][1:]
            if up is None:
                span, back = length, None
            else:
                _ph, back, plen = _line(rig, limb.deform[up])
                span = min(length, plen)
            U, D = new[:, ups].sum(1), new[:, downs].sum(1)
            own = side & (U + D > 0.5)
            r = _tube_radius(X, axis, h, own) or span * 0.2
            r0, r1 = (min(k * r, c * span) for k, c in zip(reach, cap))
            f = _fade((X - h) @ axis, r0, r1)
            if back is not None:
                f = f * _fade((h - X) @ back, r0, r1)
            m = np.minimum(U, D) * f * side
            for part, total in ((ups, U), (downs, D)):
                new[:, part] -= new[:, part] / np.maximum(total, 1e-9)[:, None] * m[:, None]
            new[:, j] += 2 * m
    return _write(ob, names, W, new)


def _trunk(rig, limb):
    """Xương deform phía trên khớp gốc chi: cả chuỗi cha và anh em thân (không tính chi kia)."""
    out = set()
    b = rig.data.bones[limb.deform[0]].parent
    while b is not None:
        if b.use_deform:
            out.add(b.name)
        b = b.parent
    limbs = {n for l in rigdef.limbs_for(rig) for n in l.deform}
    for n in list(out):
        for c in rig.data.bones[n].children:
            if c.use_deform and c.name not in limbs and not rigdef.is_support(c.name):
                out.add(c.name)
    return out


def _ends(rig, limb, g, col):
    """(cột phía trên khớp, cột phía dưới khớp) của một nhóm nửa khớp, không tính support."""
    _b, _k, up, dn, _r, _c = HALF[g]
    B = rig.data.bones
    ups = [limb.deform[up]] if up is not None else sorted(_trunk(rig, limb))
    downs = [limb.deform[dn]]
    if dn == 2:
        downs += [c.name for c in B[limb.deform[dn]].children_recursive
                  if not rigdef.is_support(c.name)]
    return [col[n] for n in ups if n in col], [col[n] for n in downs if n in col]


def meshes_of(rig):
    """Mesh skin vào rig có weight của ít nhất một xương chi."""
    names = {n for l in rigdef.limbs_for(rig) for n in l.deform}
    out = []
    for o in bpy.data.objects:
        if o.type != 'MESH' or not any(m.type == 'ARMATURE' and m.object is rig for m in o.modifiers):
            continue
        if any(g.name in names or rigdef.is_support(g.name) for g in o.vertex_groups):
            out.append(o)
    return out


def add(context, rig, groups):
    """Tạo (hoặc tạo lại) support bone + weight. Trả về (số xương mới, {mesh: số vertex})."""
    groups = tuple(g for g in ORDER if g in groups)
    meshes = meshes_of(rig)
    for o in meshes:
        fold(o, rig)
    stale = set(support_bones(rig)) - {row[0] for row in _rows(rig, groups)}
    _drop(context, rig, stale, meshes)
    with _EditMode(context, rig):
        made = place(rig, groups)
    rig.data[GROUPS_KEY] = ",".join(groups)
    _collect(rig)
    wire(rig, groups)
    compat.refresh(context, rig)
    return len(made), {o.name: paint(o, rig, groups) for o in meshes}


def repaint(rig):
    """Bind lại xong thì chia weight lại cho support bone đang có."""
    if not support_bones(rig):
        return 0
    groups = groups_of(rig)
    return sum(paint(o, rig, groups) for o in meshes_of(rig))


def _drop(context, rig, names, meshes):
    if not names:
        return
    for n in names:
        pb = rig.pose.bones.get(n)
        if pb is not None:
            pb.driver_remove("rotation_euler", 1)
    for o in meshes:
        for n in names:
            vg = o.vertex_groups.get(n)
            if vg is not None:
                o.vertex_groups.remove(vg)
    with _EditMode(context, rig):
        for n in names:
            eb = rig.data.edit_bones.get(n)
            if eb is not None:
                rig.data.edit_bones.remove(eb)


def remove(context, rig):
    meshes = meshes_of(rig)
    for o in meshes:
        fold(o, rig)
    names = set(support_bones(rig))
    _drop(context, rig, names, meshes)
    col = rig.data.collections_all.get(COLLECTION)
    if col is not None and not col.bones:
        rig.data.collections.remove(col)
    if GROUPS_KEY in rig.data:
        del rig.data[GROUPS_KEY]
    compat.refresh(context, rig)
    return len(names)


# ------------------------------------------------- khám: chi cong ngoài khớp

# (nhãn, loại chi, xương dưới khớp, vùng khớp phía dưới, vùng khớp phía trên)
# theo phần chiều dài của chính xương đó; None = không xét phía ấy.
JOINTS = (
    ("vai", 'ARM', 0, 0.55, None),
    ("khuỷu", 'ARM', 1, 0.55, 0.45),
    ("cổ tay", 'ARM', 2, None, 0.30),
    ("hông", 'LEG', 0, 0.60, None),
    ("gối", 'LEG', 1, 0.45, 0.45),
    ("cổ chân", 'LEG', 2, None, 0.30),
)
BEND = math.radians(80)
LEAK = 0.05             # cong qua 5% chieu dai xuong thi bao


def leaks(rig, ob, limit=LEAK):
    """[(limb, khớp, xương bị cong, mét, phần chiều dài)] khi gập mỗi khớp 80 độ.

    Tính thẳng từ weight, không đụng pose: xương dưới khớp (cùng con cháu) xoay
    cứng 80 độ, support nửa khớp xoay một nửa, còn lại đứng yên. Vertex ở THÂN
    xương, ngoài vùng khớp, phải đi cứng theo xương đó.
    """
    col, names, W = _read(ob, rig)
    total = W.sum(1)
    X = rest_positions(ob, rig)
    W = W / np.maximum(total, 1e-9)[:, None]
    B = rig.data.bones
    out = []
    for limb in _limbs(rig):
        side = _side_of(rig, limb, X)
        member = [col[n] for n in names
                  if n in limb.deform or any(p.name in limb.deform for p in B[n].parent_recursive)]
        on = side & (W[:, member].sum(1) > 0.7) & (total > 0.5)
        for label, kind, at, below, above in JOINTS:
            if kind != limb.kind:
                continue
            h, axis, length = _line(rig, limb.deform[at])
            down = {limb.deform[at]} | {c.name for c in B[limb.deform[at]].children_recursive}
            angle = np.zeros(len(names))
            for n in names:
                if n.startswith(tuple(row[0] for row in HALF.values())) and \
                        n == _name(next((r[0] for r in HALF.values()
                                         if r[1] == kind and r[3] == at), ""), limb):
                    angle[col[n]] = 0.5
                elif n in down:
                    angle[col[n]] = 1.0
            worst = {}
            ref = np.array((0.0, 0.0, 1.0)) if abs(axis[2]) < 0.8 else np.array((0.0, 1.0, 0.0))
            p = np.cross(axis, ref)
            p /= np.linalg.norm(p)
            for hinge in (p, np.cross(axis, p)):
                R1 = np.array(Matrix.Rotation(BEND, 3, hinge.tolist()))
                R2 = np.array(Matrix.Rotation(BEND / 2, 3, hinge.tolist()))
                D = X - h
                full, half = D @ R1.T, D @ R2.T
                wf, wh = W[:, angle == 1.0].sum(1)[:, None], W[:, angle == 0.5].sum(1)[:, None]
                Y = full * wf + half * wh + D * (1 - wf - wh)
                if below is not None:
                    d = D @ axis
                    m = on & (d > below * length) & (d < 0.95 * length)
                    if m.any():
                        e = float(np.linalg.norm(Y - full, axis=1)[m].max())
                        worst[limb.deform[at]] = max(worst.get(limb.deform[at], (0,))[0], e), length
                if above is not None and at > 0:
                    ph, paxis, plen = _line(rig, limb.deform[at - 1])
                    d = (X - ph) @ paxis
                    m = on & (d > 0.05 * plen) & (d < (1 - above) * plen)
                    if m.any():
                        e = float(np.linalg.norm(Y - D, axis=1)[m].max())
                        worst[limb.deform[at - 1]] = max(worst.get(limb.deform[at - 1], (0,))[0], e), plen
            for bone, (e, L) in worst.items():
                if e > limit * L:
                    out.append((limb, label, bone, e, e / L))
    return out


# --------------------------------------------------------------- operators

class SRP_OT_support_add(bpy.types.Operator):
    """Tạo support bone (chống thắt khi xoắn, giữ thể tích khi gập) và chia weight
    cho chúng từ weight đang có. Bấm lại để tạo lại theo lựa chọn mới"""
    bl_idname = "srp.support_add"
    bl_label = "Tạo support bone"
    bl_options = {'REGISTER', 'UNDO'}

    bicep: BoolProperty(name="Xoắn bắp tay", default=True)
    forearm: BoolProperty(name="Xoắn cẳng tay", default=True)
    shoulder: BoolProperty(name="Vai", default=False,
                           description="Chỉ hợp khi vùng chuyển tiếp vai đã gọn; rộng thì nách bị treo")
    elbow: BoolProperty(name="Khuỷu", default=True)
    wrist: BoolProperty(name="Cổ tay", default=True)
    thigh: BoolProperty(name="Xoắn đùi", default=False,
                        description="Nhân vật béo thường gãy hơn ở háng khi nhấc đùi")
    shin: BoolProperty(name="Xoắn cẳng chân", default=True)
    hip: BoolProperty(name="Hông", default=False,
                      description="Nhân vật béo thường gãy hơn ở háng khi nhấc đùi")
    knee: BoolProperty(name="Gối", default=True)
    ankle: BoolProperty(name="Cổ chân", default=True)

    @classmethod
    def poll(cls, context):
        rig = rigdef.active_rig(context)
        return rig is not None and rig.name in context.view_layer.objects

    def invoke(self, context, _event):
        have = groups_of(rigdef.active_rig(context))
        if have:
            for g in ORDER:
                setattr(self, g, g in have)
        return context.window_manager.invoke_props_dialog(self, width=320)

    def draw(self, _context):
        layout = self.layout
        for title, names in (("Tay", ('bicep', 'forearm', 'shoulder', 'elbow', 'wrist')),
                             ("Chân", ('thigh', 'shin', 'hip', 'knee', 'ankle'))):
            col = layout.column(heading=title, align=True)
            for n in names:
                col.prop(self, n)
        layout.label(text="Weight tay chân sẽ được chia lại", icon='INFO')

    def execute(self, context):
        rig = rigdef.active_rig(context)
        groups = [g for g in ORDER if getattr(self, g)]
        if not groups:
            self.report({'ERROR'}, "Chưa chọn nhóm nào")
            return {'CANCELLED'}
        made, done = add(context, rig, groups)
        painted = sum(len(cloth.hand_painted(bpy.data.objects[n])) for n in done)
        message = "%s: %d support bone (%d mới), chia weight %d mesh" % (
            rig.name, len(support_bones(rig)), made, len(done))
        if painted:
            message += " | có %d vertex vẽ tay, cũng được chia" % painted
        self.report({'INFO'}, message)
        return {'FINISHED'}


class SRP_OT_support_remove(bpy.types.Operator):
    """Gỡ support bone, trả weight của chúng về xương chi"""
    bl_idname = "srp.support_remove"
    bl_label = "Gỡ support bone"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        rig = rigdef.active_rig(context)
        return (rig is not None and rig.name in context.view_layer.objects
                and bool(support_bones(rig)))

    def execute(self, context):
        rig = rigdef.active_rig(context)
        self.report({'INFO'}, "Đã gỡ %d support bone khỏi %s" % (remove(context, rig), rig.name))
        return {'FINISHED'}


CLASSES = (SRP_OT_support_add, SRP_OT_support_remove)
