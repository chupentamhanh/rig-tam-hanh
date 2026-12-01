# Rig Tẩm Hành

Bộ công cụ rig nhân vật cho Blender: dựng rig từ bộ xương ref hoặc theo một nhân vật
mẫu đã rig sẵn, bind skin và quần áo, sửa và tối ưu weight, dựng shape key khuôn mặt,
công cụ diễn hoạt (picker, snap FK/IK, onion skin) và xuất sang Unity dạng Humanoid.
Chạy trên máy, giao diện tiếng Việt. Riêng khu *Video* tải bộ nhận khớp một lần, sau đó
cũng chạy offline.

![Rig Tẩm Hành trong Blender](docs/images/hero.png)

## Tính năng chính

- **Dựng rig theo từng bước**: đặt bộ xương ref (thân, tay, bàn tay, chân, mặt, hàm, răng,
  lưỡi, môi, mũi, mắt, mí, mày, tai, chuỗi xương tự do) rồi dựng rig hoàn chỉnh — FK/IK,
  pole, công tắc, bone shape.
- **Khớp theo nhân vật mẫu**: có sẵn một nhân vật đã rig và tô weight? Addon tự khớp bộ
  xương, weight và shape key của nhân vật mẫu sang nhân vật mới.
- **Weight**: bind skin, lấp weight thiếu, dải chuyển hông / gối / khuỷu, **tối ưu weight
  bằng Delta Mush** (tối đa 4 xương mỗi vertex cho Unity), tự **giữ nguyên weight bạn vẽ
  tay**.
- **Quần áo, tóc, phụ kiện**: chép weight từ thân, gắn cứng vào xương, hoặc automatic;
  **cập nhật weight từ thân** sau mỗi lần sửa thân, có cảnh báo khi quần áo chưa cập nhật.
- **Shape key khuôn mặt**: dựng bộ shape key (âm vị, hàm, miệng, lưỡi, mắt, mày) từ xương
  mặt, biến pose thành shape key, đối xứng L↔R.
- **Face rig bằng bendy bone**: điều khiển mày, mí, môi bằng đường cong bendy bone kéo các
  xương mặt bên dưới — không cần shape key, xuất sang game engine như animation xương thường.
- **Diễn hoạt**: picker, chuyển và snap FK↔IK, bake theo đoạn, onion skin.
- **Xuất Unity Humanoid**: xuất FBX nhân vật + animation kèm bảng ánh xạ xương; script
  import cho Unity tự dựng Avatar, không cần map tay.
- **Video → block out** (khu *Video*): nhận khớp người trong video, tự chọn pose
  chính, dựng action block out trên rig để chỉnh tiếp.
- **Sửa & kiểm tra**: khám rig, dựng lại driver/constraint, dọn bone shape, đổi tên xương
  trong action.

## Yêu cầu

- Blender 5.0 trở lên (đã dùng hằng ngày trên Blender 5.2, Windows).
- Unity 2022.3 trở lên nếu dùng phần xuất Humanoid.

## Cài đặt

1. Tải file `rig_tam_hanh-<phiên bản>.zip` ở mục **Releases** của repo.
2. Blender → **Edit → Preferences → Add-ons** → nút ⌄ góc phải → **Install from Disk…** →
   chọn file zip.
3. Tick bật **Rig Tẩm Hành**.
4. Trong cửa sổ 3D, bấm **N** để mở thanh bên, chọn tab **Rig Tẩm Hành**.

Cài từ mã nguồn: clone repo vào thư mục addons của Blender, **thư mục phải tên
`rig_tam_hanh`**:

```
git clone https://github.com/chupentamhanh/rig-tam-hanh.git "%APPDATA%\Blender Foundation\Blender\5.2\scripts\addons\rig_tam_hanh"
```

## Hướng dẫn sử dụng

<img src="docs/images/next_step.png" width="420" align="right">

**Thanh "Bước tiếp theo"** nằm ngay dưới thanh khu: nó nhắc việc nên làm tiếp — bước dựng rig
chưa xong, quần áo chưa bind, thân đã sửa weight mà quần áo chưa cập nhật, lông mày chưa bám
theo key mặt mới… — bấm vào là mở đúng chỗ hoặc làm luôn. Hết việc thì nó báo sẵn sàng xuất.

<br clear="right">

Tab **Rig Tẩm Hành** chia làm 5 khu, theo đúng thứ tự làm việc:
**Dựng → Mặt → Diễn → Xuất → Sửa**. Mỗi lúc chỉ hiện panel của một khu. Vào Pose Mode thì
addon tự chuyển sang khu Diễn. Nút **?** ở mỗi panel mở hướng dẫn ngắn ngay trong Blender.

### 1. Dựng rig

Khu **Dựng** là một danh sách 7 bước. Bước đã xong có dấu ✓; bấm vào một bước để mở nó.

<img src="docs/images/build_step1.png" width="420" align="right">

**Bước 1 · Chọn mesh**

- Chọn mesh thân nhân vật và đặt tên cho rig.
- Nếu mắt là object riêng: thêm vào mục *Nhãn cầu rời* (trái / phải). Mắt được skin cứng
  100% vào xương mắt (armature modifier + một vertex group weight 1, như răng) thay vì chia
  weight như da.
- Răng, lưỡi, lông mày là mesh riêng: thêm vào mục bên dưới với đúng vai trò.

<br clear="right">

<img src="docs/images/build_step2_template.png" width="420" align="right">

**Bước 2 · Xương Hips** — có hai cách:

- **Tạo bộ ref + xương Hips**: bắt đầu bộ xương ref từ đầu, đặt Hips vào giữa hông.
- **Lấy từ nhân vật mẫu đã rig** (nhanh nhất nếu bạn đã có một nhân vật cùng kiểu):
  1. Chọn *Rig mẫu* và *Mesh mẫu*.
  2. Bấm **Dựng ref theo nhân vật mẫu**. Addon khớp hình nhân vật mẫu lên nhân vật mới
     (báo độ lệch trung bình, thường khoảng 1 mm) và đặt toàn bộ xương ref theo đó: vai
     theo nách, hông theo đáy quần, mặt phẳng gập gối và khuỷu theo mẫu.
  3. Giữ bật *Bind: chép weight + shape key từ mẫu*: lúc bind, weight và shape key của
     mẫu được chép sang thay cho automatic weights.

<br clear="right">

**Bước 3 · Các bộ phận** — thêm từng bộ phận ref: thân, tay, bàn tay, chân, mặt (hoặc từng
phần mặt lẻ: hàm, răng, lưỡi, môi, mũi, mắt, mí, mày, tai) và chuỗi xương tự do (đuôi, tóc
dài…). Kéo các xương ref vào đúng chỗ trên mesh.

**Bước 4 · Dựng rig + widget** — sinh rig hoàn chỉnh: xương deform, FK/IK, pole, công tắc
FK/IK, bone shape tự ôm theo thân. Muốn chỉnh vị trí xương của rig đã dựng (kể cả sau khi
bind): bấm **Chỉnh lại vị trí xương của rig** ở bước 2, kéo xương ref, rồi áp lại — chỉ những xương
bạn đã di chuyển thay đổi, weight giữ nguyên.

**Bước 5 · Nhóm vùng khuôn mặt** *(tuỳ chọn)* — đánh dấu môi, mí, răng… để bước bind tô
weight mặt chính xác và bước 7 dựng shape key.

<img src="docs/images/build_step6_bind.png" width="420" align="right">

**Bước 6 · Bind skin**

- **Bind mesh thân**: skin mesh thân vào rig (automatic weights, hoặc chép từ nhân vật mẫu).
  Xương hàm, mắt, răng được tô riêng. Mesh đã bind rồi thì addon hỏi lại trước, vì bind lại
  sẽ tính lại toàn bộ weight (kể cả chỗ bạn đã vẽ tay).
- **Quần áo, tóc, phụ kiện**: bấm *Tìm quần áo chưa bind* hoặc *Thêm đang chọn*, chọn cách
  bind cho từng món:
  - *Chép từ thân* — áo, quần, giày: lấy weight của điểm gần nhất trên da, nên gập tay
    không bị đâm xuyên.
  - *Gắn cứng* — tóc ngắn, mũ, kính: 100% vào một xương.
  - *Automatic* — đồ rộng, xa thân.
- **Cập nhật quần áo**: một nút cho mọi việc với quần áo — bind món mới thêm vào và chép lại
  weight của thân sang áo, quần, giày, lông mày. Bấm sau khi thêm quần áo hoặc sửa weight thân;
  panel báo đỏ khi thân đã sửa mà quần áo chưa cập nhật. Hộp thoại có hai tuỳ chọn:
  - *Cả tóc*: tóc đang gắn cứng cũng chép weight từ thân (tóc dài chạm vai, gáy).
  - *Sửa da dưới áo theo áo (đổi weight thân)*: da bị áo che lấy weight của áo phía trên,
    chống đâm xuyên — tuỳ chọn này **có sửa weight thân** (trừ chỗ bạn vẽ tay). Tắt thì thân
    giữ nguyên tuyệt đối.

<br clear="right">

**Bước 7 · Shape key khuôn mặt** — xem khu Mặt bên dưới.

**Kiểu chân và số ngón** (chọn ở Bước 3, trước khi bấm thêm bộ phận):

- **Chân**: *Người*, *Chó / thú* (đi bằng ngón), *Dê / móng guốc*. Chân thú dựng thành hình chữ
  Z: `Thigh` → gối ra trước → `Shin` → cổ chân sau ra sau → `Foot` (đoạn bàn dài) → `Toe` (bàn
  chân hoặc móng). Control `LegIK` nằm ở chỗ chạm đất; xoay `Ball` để nhấc cổ chân sau, bàn chân
  / móng vẫn nằm yên trên đất. FK/IK, snap, retarget và Unity Humanoid dùng được như chân người.
- **Foot roll** (mọi kiểu chân): `Heel` xoay dương là lăn gót, `ToeTip` và `Ball` xoay dương là nhấc
  gót; ngón / móng nằm yên trên đất. Rig dựng từ bản trước 1.37.1: bấm *Nâng cấp foot roll* ở Sửa &
  kiểm tra → Driver & rig logic (animation cũ của `Ball` được đổi theo).
- **Bàn tay**: chọn 1–5 ngón và có ngón cái hay không. Ngón còn lại tự giãn đều trên bàn tay.

Muốn đổi trên bộ ref đã có: xoá bộ phận Chân hoặc Bàn tay trong danh sách rồi thêm lại.

**Đặt marker từng khớp** (cách nhanh thay cho kéo xương trong Edit Mode, mục *Đặt marker từng khớp*):

1. Chọn kiểu chân, số ngón, bấm **Bắt đầu đặt marker**.
2. Click một marker hoặc chọn khớp trong danh sách ở panel. Khớp không tự nhảy.
3. Giữ và kéo để dời. Ctrl+click: đưa khớp đang chọn tới đó, vào giữa thịt (Ctrl+Shift: trên da).
   Chuột phải: lùi. Đặt các khớp chính là đủ, đốt giữa tự chia và vẫn kéo được.
   **G** (rê chuột trên khớp đang chọn): dời như grab, click / Enter xác nhận, Esc / chuột phải
   huỷ. Đang dời, **X / Y / Z** khoá theo trục, **Shift+X / Y / Z** khoá trong mặt phẳng, bấm lại
   để bỏ khoá.
   **Shift+S** mở pie Snap riêng cho marker: Selection to Cursor / Grid / Cursor (Keep Offset),
   Cursor to Selected; cùng các mục đó trong menu Object › Snap.
   **Shift+click** chọn thêm khớp (khớp click sau cùng là active); kéo, G hay Snap dời cả nhóm.
   Nút *Căn thẳng X / Y / Z* trên panel đưa cả nhóm về cùng toạ độ trục đó với khớp active.
   Snapping của Blender dùng được như khi G: bật nam châm, chọn Snap To trên header (Increment,
   Grid, Vertex, Edge, Face, Volume, Edge Center / Perpendicular, Face Center / Nearest, cùng
   Absolute Grid, Backface Culling, Peel Object). Đang kéo, giữ Ctrl để đảo snap, Shift cho
   bước mịn. Click đặt khớp và vẽ chuỗi cũng rơi vào điểm snap.
4. Bộ phận nghiêng: *Căn cả chuỗi vào giữa thịt*, *Trục gập theo chuỗi*, rồi xoay roll nếu cần
   (đỏ X là trục gập, xanh Z).
5. Tai, đuôi, cánh, tóc, áo: bấm nút ở *Thêm chuỗi xương*, click từ gốc ra ngọn, **Enter**. Chỉ
   click gốc và ngọn thì chia đều theo số đốt. Chuỗi toả sang một bên tự tạo cả hai bên (đuôi
   vẫn là chuỗi đơn); click đầu trúng marker có sẵn thì rẽ nhánh từ đó. Chọn khớp của chuỗi để
   đổi xương cha, xoá hoặc tạo bên đối xứng. Ở khớp rẽ nhánh, panel cho chọn nhánh cần chỉnh.
6. **Enter** để ghi vào bộ ref (Esc: tạm dừng), rồi dựng rig như bình thường.

### 2. Weight: sửa, tối ưu, vẽ tay

<img src="docs/images/fix.png" width="420" align="right">

Ở khu **Sửa → Trọng số skin**:

Nút **Tạo support bone** thêm xương phụ chống thắt khi xoắn (bắp tay, cẳng tay, cẳng chân,
đùi) và giữ thể tích khi gập (khuỷu, cổ tay, gối, cổ chân, vai, hông), rồi chia weight cho
chúng từ weight đang có. Vai, hông và xoắn đùi tắt sẵn: nhân vật béo hay gãy hơn ở đó. Bấm lại
để đổi lựa chọn, nút X để gỡ (weight về xương chi). Xuất Unity phải tắt *Chỉ xương Humanoid*
thì support bone mới đi theo; driver không theo FBX nên chúng chỉ chạy theo animation bake
từ Blender.

**Khám rig** báo thêm khớp gối / khuỷu gập lệch pole (ba khớp không thẳng hàng) và chi bị
cong ngoài vùng khớp (weight của khớp lan quá xa).

Nút **Sửa weight** trước hết *tính lại weight theo lưới nhân vật*: chia lưới thành các mảnh
rời, mảnh nào chỉ dùng xương nằm trong nó (mảnh không có xương -- vỏ, decal, nhãn cầu -- chép
weight từ mảnh có xương ngay dưới); khoảng cách tới xương đi dọc bề mặt lưới nên weight
không xuyên khe giữa hai chân hay từ tay sang thân; vùng chuyển rộng theo độ dày lưới (thân
to thì rộng, ngón tay hẹp); xương gốc chi (Shoulder, Pelvis) không giành da thân; ép đối xứng
trái / phải. Rồi làm hết các việc trong bảng dưới theo thứ tự: khu trú, rào vùng, (thử)
sửa hông / gối / khuỷu, (thử) tự làm mượt các khớp, rào lại, lấp chỗ thiếu, rồi dọn weight
vụn (< 0.01), tối đa 4 xương mỗi vertex, normalize. Bước *thử* được khám ~40 tư thế ngay sau
khi làm: không tốt hơn thì tự trả lại weight cũ (vd. sửa hông đo trên người, gặp nhân vật
không dáng người như Hotdog thì bị bỏ). Bước tính theo lưới cũng là bước thử: weight đã vẽ
tay tốt thì được giữ.

**Chép weight nhân vật mẫu (kiểu Mixamo).** Đã chọn *Rig mẫu / Mesh mẫu* ở bước dựng ref
(một nhân vật đã rig và tô weight tay trong cùng file, để cạnh nhân vật cũng được) thì nút
thử thêm hai cách lấy weight của mẫu: *theo xương* -- mỗi vertex lấy weight của vertex mẫu
cùng xương chính, cùng vị trí dọc xương và góc quanh xương, không cần hai lưới giống nhau;
và *uốn lưới mẫu* áp lên lưới mới (hợp nhân vật cùng dáng, ~40 giây). Cách nào khám tư thế
tốt hơn thì giữ. Kết quả từng bước in ở console. Hỏi lại trước khi
làm, vertex vẽ tay giữ nguyên, quần áo cập nhật theo thân.

Mũi tên cạnh nút mở menu chạy **riêng từng việc** (mỗi mục có chú thích khi rê chuột):

| Mục | Dùng khi |
|---|---|
| **Tự làm mượt weight các khớp** | Ngay sau khi bind. Cho nhân vật qua khoảng 40 tư thế, tìm weight để vai, nách, mông, khuỷu gập mượt hơn (cách tính "Delta Mush"). Tối đa 4 xương mỗi vertex cho Unity. |
| **Sửa hông, gối, khuỷu** | Háng gập thành khe, mông gãy khi giơ chân, khoeo/lòng khuỷu móp khi gập sâu. |
| **Sửa hông và gối (không đụng tay)** | Như trên nhưng không chạm vào tay. |
| **Rào weight theo vùng** | Xương lấn sang vùng không phải của nó: vai ăn lên má (nhún vai má bị kéo), hàm ăn ra sau gáy / xuống ngực (há miệng sau đầu bị kéo), đùi bên này ăn sang chân bên kia. Chỉ sửa vertex phạm luật, làm mượt chỗ vừa gỡ. |
| **Khu trú weight** | Tự chạy sau Bind (tắt được). Gom weight về đúng bộ phận: mắt / phụ kiện rời không dính xương râu, tai, cánh; chuỗi phụ không ăn da thân và chuỗi bên kia; trái không ăn phải; hai chân chỉ trộn ở háng. Chỉ đụng vertex sai, vertex vẽ tay giữ nguyên. |
| **Lấp chỗ thiếu weight** | Có vertex tổng weight < 1 (đứng yên khi pose). |

**Vùng weight & khám** (hộp ngay dưới menu):

- Mỗi xương deform thuộc một vùng — **Đầu, Thân, Tay trái/phải, Chân trái/phải** — lấy theo
  *cấu trúc rig*, không đoán theo tên: đầu và mọi xương con của nó; chuỗi tay / chân của rig
  cùng xương gốc chi (Shoulder, Pelvis); phần còn lại là thân. Một số "cầu nối" được sang vùng
  kề: cổ vào đầu, vai / đùi vào thân, xương thân chỗ chi bám vào chi, hai chân trộn nhau ở dải
  giữa háng, vai được ăn chỗ cổ giáp vai. Hàm chỉ được ăn phía trước khớp hàm, không lên đỉnh
  đầu, không xuống vai / ngực.
- Mỗi vertex thuộc vùng có tổng weight lớn nhất, tự tính ngay sau **Bind** (attribute
  `srp_region`). Vùng sai: vào Edit Mode của mesh thân, chọn vertex, bấm vùng đúng trong hộp.
- **Khám weight**: không sửa gì, ghi báo cáo vào text block `SRP_Weight_Check` — xương lấn
  vùng, chưa normalize, quá 4 xương, weight vụn, weight xa xương, lệch trái / phải; rồi cho
  nhân vật qua ~40 tư thế (tay, chân, lưng, cổ, há miệng) xem vùng nào bị kéo theo sai, cạnh
  lưới nào giãn quá mạnh.

Ngay bên dưới là nút **Cập nhật quần áo** (như ở bước 6).

<br clear="right">

**Vẽ tay được giữ nguyên.** Mỗi lần bạn vào Weight Paint (hoặc Edit Mode) rồi ra, addon ghi
nhận các vertex bạn đã đổi weight. Các nút sửa weight và bind quần áo sẽ **không ghi đè**
những vertex đó. Số vertex đang được giữ hiện ở cuối panel, kèm nút *Thôi giữ weight vẽ tay*
khi bạn muốn addon làm lại cả chỗ đó. Bind mesh lại từ đầu thì dấu này được xoá.

![Weight Paint](docs/images/weight_paint.png)

**Quy trình gợi ý cho nhân vật mới:**
Bind mesh thân → Sửa weight → vẽ tay chỗ còn chưa ưng →
Cập nhật quần áo.

### 3. Mặt — shape key hoặc bendy bone

Có hai cách điều khiển biểu cảm, dùng một trong hai (hoặc cả hai):

**Face rig bằng bendy bone** (không đụng tới shape key) — hộp đầu tiên trong khu *Mặt*:

- **Dựng**: mỗi đường mày, mí trên, mí dưới, môi trên, môi dưới thành một chuỗi bendy bone
  nối giữa vài control hình cầu (`FCtl_*`, collection *Face Controls*). Kéo control là đường
  cong uốn theo, các xương mặt đang skin (Eyebrow, Eyelid, Lip…) bám vào đúng một điểm trên
  đường cong. Góc mí và khoé miệng là control dùng chung của hai đường; môi dưới đi theo hàm,
  khoé miệng theo hàm một nửa.
- **Weight và tư thế nghỉ không đổi**: dựng xong mặt không xê dịch (lệch < 0.001 mm), không
  sửa một vertex weight nào.
- **Mí ôm nhãn cầu**: xương mí quay quanh tâm nhãn cầu thay vì trượt thẳng, và được đẩy ra
  một chút theo góc nhắm, nên nhắm mắt không bị nhãn cầu lòi qua da. Nhắm kín: kéo control
  mí trên xuống tới mí dưới, mí dưới lên khoảng 1/4.
- **Xuất game**: tắt *Chỉ xương Humanoid* khi xuất. Addon lấy mẫu từng frame các xương mặt
  thành animation xương thường (con của Head); control, bendy bone và xương cơ chế (`FBB_*`,
  `FSk_*`, `FMch_*`) không vào file FBX.
- **Gỡ**: trả xương mặt về cha cũ, xoá hết lớp điều khiển.

**Shape key khuôn mặt**:


<img src="docs/images/face.png" width="420" align="right">

- **Dựng bộ shape key**: sinh khoảng 56 shape key (âm vị `VIS_*`, hàm `JAW_*`, miệng
  `MTH_*`, lưỡi `TNG_*`, mắt `EYE_*`, mày `BRW_*`…) từ xương mặt, có chỉnh *Mức cường
  điệu*.
- **Kiểm định bộ shape key**: soi lỗi rách, gập lưới, nhãn cầu lộ khi chớp mắt.
- **Pose → Shape key**: pose xương mặt theo ý, bấm để lưu thành shape key mới (mesh phụ như
  lông mày đi theo bằng driver).
  - **Chỉ xương đang chọn**: chỉ lấy pose của những xương đang chọn, xương khác tạm về tư thế
    nghỉ lúc đo. Cách tách key trái / phải: pose cả hai bên → chọn các xương bên trái → nướng
    `..._L` → chọn các xương bên phải → nướng `..._R`. Nướng xong chỉ xương đã dùng về nghỉ,
    bên còn lại vẫn giữ pose. Hai key cộng lại đúng bằng key nướng cả hai bên cùng lúc.
    Tuỳ chọn tự bật khi bạn đang chọn một phần các xương đã pose.
- **Đối xứng shape key L ↔ R**: làm một bên, chép sang bên kia theo cặp vertex đối xứng.
- **Lông mày / râu rời bám da**: lông mày, râu, mi là mesh rời thì chỉ đi theo những key nó có. Nút này
  neo từng vertex của mesh phụ vào da bên dưới và dựng lại shape key cho nó theo **mọi** key của
  mặt (key thiếu thì tạo, kèm driver), nên khi thử biểu cảm hay chạy animation, lông mày luôn
  dán trên da. Chọn mesh phụ rồi bấm; không chọn gì thì addon lấy lông mày của nhân vật.
  **Dựng bộ shape key** và **Pose → Shape key** tự làm bước này luôn; tự sửa / thêm key mặt bằng
  tay thì thanh "Bước tiếp theo" nhắc bấm lại. *Làm mượt* > 0 nếu muốn lông mày bớt giãn theo da.
- **Thử biểu cảm**: bấm thử các biểu cảm mẫu (vui, buồn, ngạc nhiên…).

<br clear="right">

### 4. Diễn — animate

<img src="docs/images/anim.png" width="420" align="right">

- **Picker**: bấm để chọn control theo sơ đồ cơ thể, bàn tay, mặt.
- **FK / IK**: kéo công tắc từng chi; **→FK / →IK** snap tư thế sang chế độ kia mà nhân
  vật không nhúc nhích.
- **Bake theo đoạn**: bake cả action — FK theo IK, hoặc IK theo FK.
- **Công cụ**: ghi key, nhảy key, lật pose sang bên kia, chọn bên kia, reset (đang chọn /
  cả rig), tween 25–75%.
- **Onion skin**: hiện bóng các frame trước / sau.
- **Video → block out**, ở khu **Video** của panel Rig Tẩm Hành:
  1. Lần đầu bấm *Cài bộ nhận khớp*: tải khoảng 140 MB (onnxruntime từ pypi.org, mô hình
     MediaPipe Pose từ huggingface.co/opencv, RTMPose-l từ download.openmmlab.com, giấy phép
     MIT / Apache 2.0) vào thư mục riêng.
     Cần bật Preferences > System > Allow Online Access. Video xử lý trên máy, không gửi đi đâu.
  2. Chọn video và đoạn cần lấy, chọn rig, bấm *Nhận khớp*. Máy quay đứng yên, một người, thấy
     cả người; mp4 H.264 là chắc nhất.
  3. Video ghép góc trước + góc nghiêng thì tự *Ghép hai góc* để đo chiều sâu. Đi / chạy / thở:
     *Gộp chu kỳ* lấy trung vị mọi vòng thành một vòng khép kín, 8 pose. *Đầu diễn theo video*: thân vẫn lặp một vòng, riêng đầu diễn đúng như video (ngoái nhìn…), action dài nhiều vòng. Góc quay và chỗ cắt cảnh tự nhận, hiện thành danh sách trong khung; nhân vật luôn nhìn thẳng. Cảnh nào không muốn lấy thì bỏ tích. *Chuẩn* bù sai số ngả người theo một frame đứng thẳng.
  4. *Tìm pose chính*, thêm bớt pose, rồi *Dựng block out*: tay FK, chân IK, giữ pose (Stepped).
     Nút *Spline* để đổi sang chuyển động mượt.
  - Chỉ là block out: chiều sâu từ một góc quay là phần đoán, tay bị che hay sai; không có ngón
    tay và mặt.
- **Retarget animation**: chép animation từ bộ xương khác sang rig — Mixamo FBX, BVH mocap,
  FBX bất kỳ, hay rig Rig Tẩm Hành khác (Kid / Adult).
  1. **Nhập file animation** (FBX / BVH; file lạ trục bị nằm thì addon tự dựng đứng), hoặc chọn
     armature nguồn có sẵn trong file. Chọn animation (hoặc *Mọi animation của nguồn*).
  2. Xem số cặp xương ghép được; ghép sai thì bấm nút sửa bảng (text block `SRP_Retarget_Map`,
     dòng `LeftHand = tên bone nguồn`).
  3. **Bù tỉ lệ thân** (mặc định bật): hông dịch theo tỉ lệ độ cao hông đích / nguồn — nhân vật
     chibi chân ngắn bước ngắn lại, chân không trượt, không xuyên sàn. **Đứng tại chỗ**: bỏ phần
     hông đi ngang (giữ nhún).
  4. **Retarget**: ra action mới `<animation>_<rig>`. Thân, cổ, đầu, ngón key thẳng; tay / chân
     key vào FK, chi để IK thì control IK + pole được bake theo từng frame — chỉnh tiếp bằng tay
     được. Xuất Unity như animation thường.

  Tay / chân nắn theo tư thế nghỉ (A-pose của nguồn sang T-pose của đích không lệch); thân, cổ,
  đầu chép độ xoay và giữ dáng nghỉ riêng của nhân vật.

<br clear="right">

### 5. Xuất — Unity Humanoid

<img src="docs/images/export.png" width="420" align="right">

1. Chọn rig, thư mục xuất (chọn thẳng một thư mục trong `Assets/` của project Unity là
   tiện nhất) và tên nhân vật.
2. **Mesh xuất**: *Mọi mesh của rig*, *Mesh đang chọn*, *Mesh đang hiện* (đang ẩn thì bỏ)
   hoặc *Mesh trong collection*. Dòng bên dưới liệt kê mesh sẽ vào file. Khung xương luôn đủ.
3. Chọn clip: để *Các clip được tích*, danh sách bên dưới hiện mọi animation clip có **slot**
   dành cho rig (slot rig đang dùng, slot trùng tên rig, hoặc slot có kênh trỏ vào xương của rig),
   kèm khoảng frame. Tích clip nào thì clip đó được xuất; hai nút ☑ / ☐ để tích hết / bỏ hết.
   Lựa chọn lưu ngay trên từng action nên mở lại file vẫn nhớ. Mặc định mọi clip đều được tích.
   **Theo bộ action** (giống action collection): tạo các bộ có tên (Locomotion, Combat…), thêm
   action vào từng bộ (nút +, hoặc *Thêm các clip đang tích*). Mỗi bộ được tích ra một file
   `<tên>@<bộ>.fbx`, mỗi action một take; Unity tự đặt tên clip theo action. Bộ lưu trên rig.
4. **Kiểm tra Humanoid**: báo xương nào thiếu hay sai trước khi xuất, kèm clip nào sẽ bị bỏ.
5. **Xuất FBX cho Unity**: ra `<tên>.fbx` (mô hình), `<tên>@<action>.fbx` (mỗi animation một
   file, hoặc *Gộp animation vào file nhân vật*), `<tên>.humanoid.json` (bảng ánh xạ) và
   script `RigTamHanhHumanoidImporter.cs`.
6. Nếu thư mục xuất nằm trong project Unity, script tự vào `Assets/Editor/RigTamHanh`; không
   thì chép nó vào một thư mục `Editor` bất kỳ. Unity import FBX thành Humanoid với đúng bảng
   ánh xạ — không dùng auto-map.

**Avatar theo T-pose** (mặc định bật): Avatar lấy T-pose làm tư thế tham chiếu — tay,
bàn tay, ngón thẳng ngang, chân thẳng đứng — như nút *Enforce T-Pose* của Unity, nên animation
retarget sang không bị lệch góc. Mô hình vẫn giữ đúng dáng trong Blender.

Script import dựng Avatar sau khi Unity import xong cả đợt, nên chạy đúng cả khi Unity import
song song (AssetImportWorker), khi json tới sau FBX, hay khi file animation import trước mô
hình. Project chỉ nên có một script import Humanoid: còn script khác (bản cũ) thì Unity hỏi
xoá. Avatar hỏng thì Console báo; làm lại tay: chọn FBX → *Assets → Rig Tẩm Hành → Dựng lại
Avatar Humanoid*.

Mặc định chỉ xuất xương Humanoid; weight của xương phụ dồn về xương Humanoid gần nhất.
Unity mặc định dùng tối đa 4 xương mỗi vertex (Project Settings → Quality → Skin Weights).

<br clear="right">

### 6. Sửa & kiểm tra

- **Driver & rig logic → Áp lại**: dựng lại driver/constraint của rig nếu bị hỏng (file
  hỏng được quét tự động khi mở).
- **Khám rig đầy đủ**: kiểm tra toàn bộ rig, ghi báo cáo ra khối text `RigTamHanh_KhamRig`.
- **Dọn bone shape**, **Đổi tên xương trong action**, **Đổi kết quả solve**.

## Phát triển

- Lịch sử thay đổi kèm số đo: [`CHANGELOG.md`](CHANGELOG.md).
- Bộ test: [`tests/README.md`](tests/README.md). Chạy tất cả bằng một lệnh:
  `python tests/run_tests.py`.

## Maintainer

**Chú Pen Tẩm Hành**
