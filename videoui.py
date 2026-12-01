"""Khu Video: video -> khớp -> pose chính -> block out trên rig đang chọn.

Khớp nhận được lưu trong text block `RTH_Video` của file .blend, nên mở lại file vẫn
dựng lại được với cài đặt khác mà không phải nhận lại.
"""

import base64
import io
import math
import os
import zlib

import bpy
import numpy as np
from bpy.props import (BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty,
                       StringProperty)
from mathutils import Vector

from . import rigdef, ui, videopose as VP, videosolve as VS

TEXT = "RTH_Video"
REF = "Video_Ref"
_run = {'job': None, 'text': "", 'fraction': 0.0}
_cache = {'key': None, 'track': None, 'views': None}


# ------------------------------------------------------------ lưu / đọc

def save_track(track, first, path):
    buf = io.BytesIO()
    more = {k: track[k].astype(np.float32) for k in ('image2', 'world2') if track.get(k) is not None}
    if track.get('shot') is not None:
        more['shot'] = np.asarray(track['shot'], np.int16)
    np.savez(buf, **more, image=track['image'].astype(np.float32), world=track['world'].astype(np.float32),
             conf=track['conf'].astype(np.float32), fps=float(track['fps']), first=int(first))
    raw = base64.b64encode(zlib.compress(buf.getvalue(), 6)).decode("ascii")
    t = bpy.data.texts.get(TEXT) or bpy.data.texts.new(TEXT)
    t.clear()
    t.write("# Khớp người nhận từ video (Rig Tẩm Hành). Không sửa tay.\n# %s\n" % path)
    t.write("\n".join(raw[i:i + 120] for i in range(0, len(raw), 120)))
    t.use_fake_user = True
    for k in ("rth_fix", "rth_keys", "rth_off"):
        if k in t:
            del t[k]
    _cache['key'] = None


def load_track():
    t = bpy.data.texts.get(TEXT)
    if t is None:
        return None
    body = "".join(l.body for l in t.lines if not l.body.startswith("#"))
    key = (t.as_pointer(), len(body), body[-40:])
    if _cache['key'] != key:
        try:
            with np.load(io.BytesIO(zlib.decompress(base64.b64decode(body)))) as z:
                tr = {k: z[k] for k in ('image', 'world', 'conf', 'image2', 'world2', 'shot') if k in z}
                tr['fps'], tr['first'] = float(z['fps']), int(z['first'])
        except Exception:
            tr = None
        _cache.update(key=key, track=tr, views=None)
    return _cache['track']


def keys():
    t = bpy.data.texts.get(TEXT)
    raw = str(t["rth_keys"]) if t is not None and "rth_keys" in t else ""
    return [int(x) for x in raw.split(",") if x]


def set_keys(ks):
    bpy.data.texts[TEXT]["rth_keys"] = ",".join(str(k) for k in sorted(set(ks)))


def scene_list(track):
    """[(đầu, cuối, tên góc quay)]; nhớ lại vì khung vẽ gọi liên tục."""
    if track is not _cache['track'] or _cache['views'] is None:
        out = [(a, b, VS.views_text(VS.part_of(track, a, b))) for a, b in VS.scenes(track)]
        if track is not _cache['track']:
            return out
        _cache['views'] = out
    return _cache['views']


def off():
    """Các cảnh bị bỏ (số thứ tự)."""
    t = bpy.data.texts.get(TEXT)
    raw = str(t["rth_off"]) if t is not None and "rth_off" in t else ""
    return [int(x) for x in raw.split(",") if x]


def set_off(ids):
    bpy.data.texts[TEXT]["rth_off"] = ",".join(str(i) for i in sorted(set(ids)))


def spans(track):
    """[(đầu, cuối)] các cảnh đang dùng."""
    out, bad = [x[:2] for x in scene_list(track)], off()
    return [s for i, s in enumerate(out) if i not in bad] or out


# ------------------------------------------------------------ cài đặt

class SRP_VideoSettings(bpy.types.PropertyGroup):
    def _opened(self, context):
        self.info = ""
        path = bpy.path.abspath(self.path)
        if not os.path.isfile(path):
            return
        try:
            w, h, n, fps = VP.video_info(path)
        except ValueError as error:
            self.info = str(error)
            return
        self.info = "%d×%d, %d frame, %.4g fps" % (w, h, n, fps)
        self.first, self.last = 1, min(n, int(30 * fps))

    path: StringProperty(name="Video", subtype='FILE_PATH', update=_opened,
                         description="File mp4 / mov. Máy quay đứng yên, thấy cả người")
    info: StringProperty()
    first: IntProperty(name="Từ", default=1, min=1, description="Frame đầu của đoạn cần lấy")
    last: IntProperty(name="Đến", default=120, min=1, description="Frame cuối của đoạn cần lấy")
    neutral: EnumProperty(name="Chuẩn", default='AUTO', items=(
        ('AUTO', "Tự tìm lúc đứng thẳng", "Bù sai số ngả người / khuỵu gối của bộ nhận khớp"),
        ('FRAME', "Frame chỉ định", "Frame của video lúc người đứng thẳng"),
        ('OFF', "Không", "Không có lúc nào đứng thẳng trong đoạn")))
    neutral_frame: IntProperty(name="Frame đứng thẳng", default=1, min=1)
    smooth: FloatProperty(name="Làm mượt", default=1.0, min=0.0, max=5.0)
    depth: FloatProperty(name="Chiều sâu", default=1.0, min=0.0, max=2.0,
                         description="Tay chân đưa ra trước / sau nhiều hay ít. Một góc quay thì "
                                     "chiều sâu là phần đoán: thấy quá tay thì giảm")
    dual: BoolProperty(name="Ghép hai góc", default=True,
                       description="Video có cả góc trước và góc nghiêng: đo chiều sâu từ góc kia thay vì đoán")
    cycle: BoolProperty(name="Gộp chu kỳ thành một vòng", default=False,
                        description="Đi, chạy, thở…: lấy trung vị mọi vòng lặp trong video thành một vòng "
                                    "khép kín. Sai số lẻ tẻ của từng frame tự triệt")
    cycle_len: IntProperty(name="Dài (frame)", default=24, min=0, max=1000,
                           description="Một vòng dài bao nhiêu frame. 0: đúng thời gian trong video "
                                       "(video quay chậm thì sẽ chậm)")
    mirror: BoolProperty(name="Cân hai bên", default=True,
                         description="Đi / chạy: nửa vòng sau là ảnh gương của nửa vòng đầu. Tắt để giữ dáng lệch")
    move: BoolProperty(name="Di chuyển", default=True, description="Tắt: diễn tại chỗ")
    jump: BoolProperty(name="Có nhảy", default=False,
                       description="Cho phép cả hai chân rời sàn (máy quay phải đứng yên)")
    lock: BoolProperty(name="Khoá chân trụ", default=True, description="Chân chạm sàn không trượt")
    arms: BoolProperty(name="Tay", default=True)
    hands: BoolProperty(name="Bàn tay", default=True)
    head: BoolProperty(name="Đầu", default=True)
    head_full: BoolProperty(name="Đầu diễn theo video", default=False,
                            description="Gộp chu kỳ chỉ giữ cái gì lặp lại, ngoái nhìn một lần là mất. Bật: thân "
                                        "vẫn là một vòng, lặp đủ số bước của đoạn video, riêng đầu diễn đúng như video")
    auto_count: BoolProperty(name="Tự chọn số pose", default=True)
    count: IntProperty(name="Số pose", default=8, min=2, max=200)
    tolerance: FloatProperty(name="Độ thưa", default=0.12, min=0.02, max=0.6,
                             description="Lớn: ít pose hơn. Tính theo phần chiều dài chân")
    start: IntProperty(name="Bắt đầu ở frame", default=1)
    name: StringProperty(name="Tên action", default="Block")
    stepped: BoolProperty(name="Stepped", default=True, description="Giữ pose, không nội suy")
    loop: BoolProperty(name="Khép vòng", default=False, description="Pose cuối chép pose đầu")


def options(st, track):
    return dict(off=tuple(off()), smooth=st.smooth, neutral=st.neutral,
                neutral_frame=st.neutral_frame - track['first'], depth=st.depth, move=st.move,
                jump=st.jump, lock=st.lock, dual=st.dual, cycle=st.cycle,
                cycle_len=st.cycle_len, mirror=st.mirror,
                scene_fps=bpy.context.scene.render.fps / bpy.context.scene.render.fps_base, arms=st.arms, hands=st.hands,
                head=st.head, head_full=st.head_full)


def solved(context, rig):
    track = load_track()
    if track is None:
        raise ValueError("Chưa nhận khớp")
    return VS.solve(track, rig, options(context.scene.srp_video, track))


def scene_frame(context, track, i):
    """Frame trên timeline của frame video thứ i (chỉ số trong đoạn), None nếu cảnh đó không dùng."""
    st, r, k = context.scene.srp_video, context.scene.render, 0
    for a, b in spans(track):
        if a <= i < b:
            return VS.frame_time(k + i - a, track['fps'], r.fps / r.fps_base, st.start)
        k += b - a
    return None


def track_index(context, track):
    """Frame video đang đứng trên timeline (chỉ số trong đoạn)."""
    st, r = context.scene.srp_video, context.scene.render
    i = int(round((context.scene.frame_current - st.start) * track['fps'] / (r.fps / r.fps_base)))
    used = np.concatenate([np.arange(a, b) for a, b in spans(track)] or [np.arange(len(track['conf']))])
    return int(used[min(max(i, 0), len(used) - 1)])


# ------------------------------------------------------------ toán tử nền

class _Modal:
    """Khung chung cho việc chạy nền: timer, thanh tiến độ, Esc để huỷ."""

    def begin(self, context):
        self.timer = context.window_manager.event_timer_add(0.1, window=context.window)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def end(self, context):
        context.window_manager.event_timer_remove(self.timer)
        _run.update(job=None, text="", fraction=0.0)
        self.redraw(context)

    def redraw(self, context):
        for w in context.window_manager.windows:
            for a in w.screen.areas:
                if a.type == 'VIEW_3D':
                    a.tag_redraw()


class SRP_OT_video_install(_Modal, bpy.types.Operator):
    """Tải bộ nhận khớp về máy (khoảng 140 MB, một lần): onnxruntime từ pypi.org, mô hình
    MediaPipe Pose từ huggingface.co, RTMPose từ download.openmmlab.com. Sau đó chạy trên máy, video không gửi đi đâu"""
    bl_idname = "srp.video_install"
    bl_label = "Cài bộ nhận khớp"

    @classmethod
    def poll(cls, context):
        return _run['job'] is None

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        if not getattr(bpy.app, "online_access", True):
            self.report({'ERROR'}, "Bật Preferences > System > Allow Online Access rồi bấm lại")
            return {'CANCELLED'}
        job = VP.Install()
        _run['job'] = job
        job.start()
        return self.begin(context)

    def modal(self, context, event):
        job = _run['job']
        if job is None:
            return {'CANCELLED'}
        if event.type == 'ESC':
            job.cancel()
        if event.type == 'TIMER':
            _run.update(text=job.text, fraction=job.fraction)
            self.redraw(context)
            if job.finished:
                error = job.error
                self.end(context)
                if error:
                    self.report({'ERROR'}, error)
                    return {'CANCELLED'}
                self.report({'INFO'}, "Đã cài bộ nhận khớp")
                return {'FINISHED'}
        return {'PASS_THROUGH'}


class SRP_OT_video_uninstall(bpy.types.Operator):
    """Xoá bộ nhận khớp đã tải về"""
    bl_idname = "srp.video_uninstall"
    bl_label = "Gỡ bộ nhận khớp"

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        VP.uninstall()
        self.report({'INFO'}, "Đã xoá bộ nhận khớp")
        return {'FINISHED'}


class SRP_OT_video_detect(_Modal, bpy.types.Operator):
    """Nhận khớp người trong đoạn video đã chọn. Esc để huỷ"""
    bl_idname = "srp.video_detect"
    bl_label = "Nhận khớp"

    @classmethod
    def poll(cls, context):
        return _run['job'] is None and VP.installed()

    def _open(self, context):
        st = context.scene.srp_video
        path = bpy.path.abspath(st.path)
        if not os.path.isfile(path):
            raise ValueError("Không thấy file video")
        if st.last < st.first + 1:
            raise ValueError("Đoạn video phải dài ít nhất 2 frame")
        reader = VP.Reader(path, st.first, st.last - st.first + 1)
        if reader.count < 2:
            reader.clean()
            raise ValueError("Video không có đoạn này")
        return path, reader

    def _store(self, context, result, reader, path):
        st = context.scene.srp_video
        for k in ('image', 'image2'):
            if k in result:
                result[k][:, :, :2] *= reader.scale
        result['fps'] = reader.fps
        seen = int((result['conf'] > 0).sum())
        if seen < 2:
            raise ValueError("Không nhận được người trong đoạn này: cần thấy cả người, đủ sáng")
        save_track(result, st.first, path)
        n = len(result['conf'])
        self.report({'WARNING'} if seen < 0.8 * n else {'INFO'}, "Nhận khớp %d/%d frame" % (seen, n))
        st.cycle = st.head_full = False
        every = VS.scenes(result)
        try:
            got = VS.cycle_of(result, dict(smooth=st.smooth, neutral='OFF'))
            if got is not None:
                st.cycle, st.head_full = True, got[1] > 25
                set_off([i for i, s in enumerate(every) if s not in got[0]])
        except ValueError:
            pass
        names = [x[2] for x in scene_list(load_track())]
        if names:
            self.report({'INFO'}, "%d cảnh — %s" % (len(names), "; ".join(names)))
        rig = rigdef.active_rig(context)
        if rig is not None and not st.cycle:
            bpy.ops.srp.video_keys()

    def execute(self, context):
        """Chạy thẳng, không giao diện (script, chế độ nền)."""
        reader = None
        try:
            path, reader = self._open(context)
            for i in range(reader.count):
                reader.read(i)
            frames = reader.finish()
            if reader.still:
                raise ValueError("Mọi frame đọc được đều giống hệt nhau")
            job = VP.Detect(frames, reader.dir)
            job.run()
            if job.error:
                raise ValueError(job.error)
            self._store(context, job.result, reader, path)
        except (ValueError, RuntimeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        finally:
            if reader is not None:
                reader.clean()
        return {'FINISHED'}

    def invoke(self, context, event):
        try:
            self.path, self.reader = self._open(context)
        except (ValueError, RuntimeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.i, self.job = 0, None
        _run['job'] = self
        return self.begin(context)

    def modal(self, context, event):
        if event.type == 'ESC':
            if self.job is not None:
                self.job.cancel()
            return self._quit(context, "Đã huỷ")
        if event.type != 'TIMER':
            return {'PASS_THROUGH'}
        try:
            if self.job is None:
                for _k in range(2):
                    if self.i < self.reader.count:
                        self.reader.read(self.i)
                        self.i += 1
                _run.update(text="Đang đọc video… %d/%d" % (self.i, self.reader.count),
                            fraction=0.5 * self.i / self.reader.count)
                if self.i >= self.reader.count:
                    frames = self.reader.finish()
                    if self.reader.still:
                        return self._quit(context, "Mọi frame đọc được đều giống hệt nhau")
                    self.job = VP.Detect(frames, self.reader.dir)
                    self.job.start()
            else:
                _run.update(text=self.job.text, fraction=0.5 + 0.5 * self.job.fraction)
                if self.job.finished:
                    if self.job.error:
                        return self._quit(context, self.job.error)
                    result, reader, path = self.job.result, self.reader, self.path
                    self.end(context)
                    self._store(context, result, reader, path)
                    reader.clean()
                    return {'FINISHED'}
            self.redraw(context)
        except Exception as error:
            return self._quit(context, str(error))
        return {'PASS_THROUGH'}

    def _quit(self, context, message):
        if self.job is not None and self.job.proc is not None:
            try:
                self.job.proc.wait(5)          # nha file frame truoc khi xoa thu muc
            except Exception:
                pass
        self.reader.clean()
        self.end(context)
        self.report({'ERROR'}, message)
        return {'CANCELLED'}


# ------------------------------------------------------------ pose chính

def _need(context):
    rig = rigdef.active_rig(context)
    return rig is not None and TEXT in bpy.data.texts


class SRP_OT_video_keys(bpy.types.Operator):
    """Tự tìm pose chính trong đoạn video"""
    bl_idname = "srp.video_keys"
    bl_label = "Tìm pose chính"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _need(context)

    def execute(self, context):
        st = context.scene.srp_video
        try:
            sol = solved(context, rigdef.active_rig(context))
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        ks = VS.key_frames(sol, 0 if st.auto_count else st.count, st.tolerance)
        ks = [int(sol['frames'][k]) for k in ks]
        set_keys(ks)
        note = ""
        if st.neutral == 'AUTO':
            note = (" | không thấy lúc đứng thẳng, chưa chuẩn được" if sol['neutral'] is None else
                    " | chuẩn theo frame %d" % (sol['neutral'] + load_track()['first']))
        self.report({'INFO'}, "%d pose chính%s" % (len(ks), note))
        return {'FINISHED'}


class SRP_OT_video_scene(bpy.types.Operator):
    """Dùng / bỏ cảnh này của video"""
    bl_idname = "srp.video_scene"
    bl_label = "Dùng cảnh này"
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty()

    @classmethod
    def poll(cls, context):
        return TEXT in bpy.data.texts

    def execute(self, context):
        track = load_track()
        if track is None:
            return {'CANCELLED'}
        bad = set(off()) ^ {self.index}
        if len(bad) >= len(scene_list(track)):
            self.report({'WARNING'}, "Phải để lại ít nhất một cảnh")
            return {'CANCELLED'}
        set_off(bad)
        set_keys([])
        return {'FINISHED'}


class SRP_OT_video_key_edit(bpy.types.Operator):
    """Thêm / bỏ pose chính ở frame đang đứng"""
    bl_idname = "srp.video_key_edit"
    bl_label = "Thêm / bỏ pose ở đây"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _need(context)

    def execute(self, context):
        track = load_track()
        if track is None:
            return {'CANCELLED'}
        i = track_index(context, track)
        ks = set(keys())
        near = min(ks, key=lambda k: abs(k - i)) if ks else None
        if near is not None and abs(near - i) <= 1:
            ks.discard(near)
            self.report({'INFO'}, "Bỏ pose frame video %d" % (near + track['first']))
        else:
            ks.add(i)
            self.report({'INFO'}, "Thêm pose frame video %d" % (i + track['first']))
        set_keys(ks)
        return {'FINISHED'}


class SRP_OT_video_jump(bpy.types.Operator):
    """Nhảy tới pose chính trước / sau"""
    bl_idname = "srp.video_jump"
    bl_label = "Tới pose chính"

    step: IntProperty(default=1)

    @classmethod
    def poll(cls, context):
        return _need(context)

    def execute(self, context):
        track = load_track()
        ts = [scene_frame(context, track, k) for k in keys()]
        ts = [int(round(t)) for t in ts if t is not None]
        now = context.scene.frame_current
        ts = [t for t in ts if t > now] if self.step > 0 else [t for t in reversed(ts) if t < now]
        if ts:
            context.scene.frame_set(ts[0])
        return {'FINISHED'}


class SRP_OT_video_build(bpy.types.Operator):
    """Dựng action block out trên rig đang chọn từ các pose chính. Bấm lại là dựng lại
    (ghi đè action cùng tên do tab này tạo)"""
    bl_idname = "srp.video_build"
    bl_label = "Dựng block out"
    bl_options = {'REGISTER', 'UNDO'}

    every: BoolProperty(name="Mọi frame", default=False, description="Key mọi frame thay vì chỉ pose chính")

    @classmethod
    def poll(cls, context):
        return _need(context)

    def execute(self, context):
        st = context.scene.srp_video
        rig = rigdef.active_rig(context)
        name = st.name.strip() or "Block"
        old = bpy.data.actions.get(name)
        if old is not None and not old.get("rth_video"):
            self.report({'ERROR'}, "Đã có action %r không do tab này tạo: đổi tên khác" % name)
            return {'CANCELLED'}
        if context.mode not in ('OBJECT', 'POSE'):
            bpy.ops.object.mode_set(mode='OBJECT')
        try:
            sol = solved(context, rig)
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        n = len(sol['hips'])
        if sol['loop']:
            fps = context.scene.render.fps / context.scene.render.fps_base
            size = max(1, int(round(VS.frame_time(n - 1, sol['track']['fps'], fps, 0))))
            count = 8 if st.auto_count else st.count
            one = max(1, size // sol['loop'].get('turns', 1))
            ks = ([int(round(i * (n - 1) / size)) for i in range(size + 1)] if self.every and size < n else
                  list(range(n)) if self.every else VS.key_frames(sol, min(count, one)))
        else:
            at = {int(f): i for i, f in enumerate(sol['frames'])}
            ks = list(range(n)) if self.every else [at[k] for k in keys() if k in at] or VS.key_frames(
                sol, 0 if st.auto_count else st.count, st.tolerance)
        if not self.every and not sol['loop'] and not keys():
            set_keys([int(sol['frames'][k]) for k in ks])
        act, times = VS.write(context, rig, sol, ks, name, st.start,
                              'CONSTANT' if st.stepped else 'BEZIER', st.loop or bool(sol['loop']))
        act["rth_video"] = True
        context.scene.frame_set(times[0])
        self.report({'INFO'}, "%s: %d pose, frame %d–%d trên %s"
                    % (act.name, len(times), times[0], times[-1], rig.name)
                    + (" | gộp %d vòng từ %d cảnh" % (sol['loop']['count'], sol['loop']['scenes']) if sol['loop'] else "")
                    + (" | đầu diễn %d vòng" % sol['loop']['turns'] if sol['loop'] and 'turns' in sol['loop'] else ""))
        return {'FINISHED'}


class SRP_OT_video_interp(bpy.types.Operator):
    """Đổi cả action giữa Stepped (giữ pose) và Spline (mượt)"""
    bl_idname = "srp.video_interp"
    bl_label = "Đổi kiểu nội suy"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(items=(('CONSTANT', "Stepped", ""), ('BEZIER', "Spline", "")))

    @classmethod
    def poll(cls, context):
        rig = rigdef.active_rig(context)
        a = rig.animation_data.action if rig and rig.animation_data else None
        return a is not None and bool(a.get("rth_video"))

    def execute(self, context):
        act = rigdef.active_rig(context).animation_data.action
        VS.set_interpolation(act, self.mode)
        context.scene.srp_video.stepped = self.mode == 'CONSTANT'
        return {'FINISHED'}


# ------------------------------------------------------------ video làm nền

class SRP_OT_video_ref(bpy.types.Operator):
    """Hiện / ẩn video làm ảnh nền đứng cạnh rig, chạy theo timeline"""
    bl_idname = "srp.video_ref"
    bl_label = "Hiện video cạnh rig"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return rigdef.active_rig(context) is not None

    def execute(self, context):
        old = bpy.data.objects.get(REF)
        if old is not None:
            img = old.data
            bpy.data.objects.remove(old)
            if img is not None and img.users == 0:
                bpy.data.images.remove(img)
            return {'FINISHED'}
        st = context.scene.srp_video
        path = bpy.path.abspath(st.path)
        if not os.path.isfile(path):
            self.report({'ERROR'}, "Không thấy file video")
            return {'CANCELLED'}
        rig = rigdef.active_rig(context)
        try:
            img = bpy.data.images.load(path, check_existing=True)
            w, h, n, fps = VP.video_info(path)
        except (RuntimeError, ValueError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        ob = bpy.data.objects.new(REF, None)
        ob.empty_display_type = 'IMAGE'
        ob.data = img
        context.scene.collection.objects.link(ob)
        B = rig.data.bones
        top = max(b.tail_local.z for b in B)
        low = min(b.head_local.z for b in B)
        size, foot = (top - low) * 1.4, 0.06
        track = load_track()
        if track is not None and (track['conf'] > 0).any():
            # phóng video cho người trong đó cao bằng rig, chân ngang sàn
            ok = track['conf'] > 0
            ys = track['image'][ok][:, :, 1]
            tall = np.median(ys[:, 27:33].max(1) - ys[:, 0])
            if tall > 4:
                size = (B["Head"].head_local.z - low if "Head" in B else top - low) / tall * h * 1.08
                foot = 1 - np.median(ys[:, 27:33].max(1)) / h
        ob.empty_display_size = size * max(1.0, w / h)
        ob.empty_image_offset = (-0.5, -0.5)
        ob.rotation_euler = (math.pi / 2, 0, 0)
        side = size * w / h * 0.5 + max(b.tail_local.x for b in B) + 0.1
        ob.matrix_world = rig.matrix_world @ ob.matrix_basis
        ob.location = rig.matrix_world @ Vector((-side, 0, low + size * (0.5 - foot)))
        ob.hide_select = True
        u = ob.image_user
        u.frame_start, u.frame_offset = st.start, st.first - 1
        u.frame_duration = n
        u.use_auto_refresh = True
        r = context.scene.render
        if abs(fps - r.fps / r.fps_base) > 0.5:
            self.report({'WARNING'}, "Video %.4g fps, scene %.4g fps: ảnh nền chạy lệch nhịp. "
                        "Block out vẫn đúng thời gian" % (fps, r.fps / r.fps_base))
        return {'FINISHED'}


# ------------------------------------------------------------ giao diện

class SRP_PT_video(ui._Base, bpy.types.Panel):
    bl_label = "Video → Block out"
    bl_idname = "SRP_PT_video"
    zone = 'VIDEO'
    help = 'video'

    def draw(self, context):
        L = self.layout
        st = context.scene.srp_video
        rig = rigdef.active_rig(context)
        row = L.row()
        row.alert = rig is None
        row.label(text="Rig: %s" % (rig.name if rig else "chưa có"),
                  icon='ARMATURE_DATA' if rig else 'ERROR')
        if _run['job'] is not None:
            L.progress(factor=_run['fraction'], text=_run['text'] or "Đang chạy…")
            L.label(text="Esc để huỷ")
        elif not VP.installed():
            col = L.column(align=True)
            col.label(text="Cần bộ nhận khớp (tải một lần, ~140 MB)", icon='INFO')
            col.scale_y = 1.3
            col.operator("srp.video_install", icon='IMPORT')
        L.prop(st, "path", text="")
        if st.info:
            L.label(text=st.info, icon='FILE_MOVIE')
        row = L.row(align=True)
        row.prop(st, "first")
        row.prop(st, "last")
        row = L.row(align=True)
        row.scale_y = 1.3
        row.operator("srp.video_detect", icon='OUTLINER_OB_ARMATURE')
        L.operator("srp.video_ref", icon='IMAGE_REFERENCE', depress=REF in bpy.data.objects)


class SRP_PT_video_solve(ui._Base, bpy.types.Panel):
    bl_label = "Khớp → tư thế"
    bl_idname = "SRP_PT_video_solve"
    bl_parent_id = "SRP_PT_video"

    @classmethod
    def poll(cls, context):
        return super().poll(context) and TEXT in bpy.data.texts

    def draw(self, context):
        L = self.layout
        st = context.scene.srp_video
        track = load_track()
        if track is None:
            L.label(text="Dữ liệu khớp hỏng, nhận lại", icon='ERROR')
            return
        seen = int((track['conf'] > 0).sum())
        row = L.row()
        row.alert = seen < 0.8 * len(track['conf'])
        row.label(text="Thấy người ở %d/%d frame" % (seen, len(track['conf'])), icon='INFO')
        listed, bad = scene_list(track), off()
        box = L.box().column(align=True)
        box.label(text="Góc quay tự nhận được:", icon='VIEW_CAMERA')
        for i, (a, b, name) in enumerate(listed):
            on = i not in bad
            row = box.row()
            if len(listed) > 1:
                row.operator("srp.video_scene", text="", emboss=False,
                             icon='CHECKBOX_HLT' if on else 'CHECKBOX_DEHLT').index = i
            row.label(text="Frame %d–%d: %s" % (a + track['first'], b - 1 + track['first'], name))
        two = any("hai góc" in x[2] for x in listed)
        if two:
            L.prop(st, "dual")
        if not (two and st.dual):
            L.prop(st, "neutral")
            if st.neutral == 'FRAME':
                L.prop(st, "neutral_frame")
        col = L.column(align=True)
        col.prop(st, "cycle", toggle=True, icon='FILE_REFRESH')
        if st.cycle:
            row = col.row(align=True)
            row.prop(st, "cycle_len")
            row.prop(st, "mirror", toggle=True)
            row = col.row(align=True)
            row.enabled = st.head
            row.prop(st, "head_full", toggle=True, icon='USER')
        col = L.column(align=True)
        col.prop(st, "smooth", slider=True)
        if not (two and st.dual):
            col.prop(st, "depth", slider=True)
        grid = L.grid_flow(columns=2, align=True)
        for p in ("move", "lock", "jump", "arms", "hands", "head"):
            grid.prop(st, p)


class SRP_PT_video_keys(ui._Base, bpy.types.Panel):
    bl_label = "Pose chính → block out"
    bl_idname = "SRP_PT_video_keys"
    bl_parent_id = "SRP_PT_video"

    @classmethod
    def poll(cls, context):
        return super().poll(context) and TEXT in bpy.data.texts

    def draw(self, context):
        L = self.layout
        st = context.scene.srp_video
        L.prop(st, "auto_count")
        if not (st.cycle and st.auto_count):
            L.prop(st, "tolerance" if st.auto_count else "count")
        if not st.cycle:
            L.operator("srp.video_keys", icon='KEYFRAME_HLT')
        ks, track = keys(), load_track()
        if st.cycle:
            L.label(text="Một vòng: %d pose" % (8 if st.auto_count else st.count), icon='FILE_REFRESH')
        elif ks and track is not None:
            L.label(text="%d pose: %s" % (len(ks), ", ".join(
                str(k + track['first']) for k in ks[:14]) + ("…" if len(ks) > 14 else "")))
        if not st.cycle:
            row = L.row(align=True)
            row.operator("srp.video_jump", text="", icon='PREV_KEYFRAME').step = -1
            row.operator("srp.video_key_edit", icon='KEY_HLT')
            row.operator("srp.video_jump", text="", icon='NEXT_KEYFRAME').step = 1
        L.separator()
        L.prop(st, "name")
        L.prop(st, "start")
        row = L.row(align=True)
        row.prop(st, "stepped", toggle=True)
        if not st.cycle:
            row.prop(st, "loop", toggle=True)
        row = L.row(align=True)
        row.scale_y = 1.4
        row.operator("srp.video_build", icon='ACTION').every = False
        row.operator("srp.video_build", text="", icon='KEYFRAME').every = True
        row = L.row(align=True)
        row.operator("srp.video_interp", text="Stepped", icon='IPO_CONSTANT').mode = 'CONSTANT'
        row.operator("srp.video_interp", text="Spline", icon='IPO_BEZIER').mode = 'BEZIER'


class SRP_PT_video_setup(ui._Base, bpy.types.Panel):
    bl_label = "Bộ nhận khớp"
    bl_idname = "SRP_PT_video_setup"
    bl_parent_id = "SRP_PT_video"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return super().poll(context) and VP.installed()

    def draw(self, context):
        L = self.layout
        L.label(text="Đã cài, chạy trên máy", icon='CHECKMARK')
        L.operator("srp.video_install", text="Cài lại", icon='FILE_REFRESH')
        L.operator("srp.video_uninstall", icon='TRASH')


CLASSES = (SRP_VideoSettings, SRP_OT_video_install, SRP_OT_video_uninstall, SRP_OT_video_detect,
           SRP_OT_video_keys, SRP_OT_video_scene, SRP_OT_video_key_edit, SRP_OT_video_jump, SRP_OT_video_build,
           SRP_OT_video_interp, SRP_OT_video_ref,
           SRP_PT_video, SRP_PT_video_solve, SRP_PT_video_keys, SRP_PT_video_setup)


def register_extra():
    bpy.types.Scene.srp_video = PointerProperty(type=SRP_VideoSettings)


def unregister_extra():
    job = _run['job']
    if job is not None and hasattr(job, "cancel") and not isinstance(job, bpy.types.Operator):
        job.cancel()
    _run.update(job=None, text="", fraction=0.0)
    try:
        del bpy.types.Scene.srp_video
    except AttributeError:
        pass
