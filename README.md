# Công cụ tính toán

Sổ ghi số dư cuối buổi chơi, tối ưu cho iPhone.

- Nhập tên, số VIP và số dư cuối của từng người. Âm/dương = dư cuối − giá 1 VIP × số VIP.
- Tổng dương, tổng âm và độ lệch cập nhật ngay khi gõ; chốt buổi khi khớp.
- Lưu người chơi để chọn lại, lịch sử các buổi, tổng dương/âm theo tuần (thứ hai → chủ nhật).
- Giá 1 VIP mặc định 200, chỉnh được; mỗi buổi giữ giá riêng.

Không có đăng nhập: ai mở được trang là ghi được số của buổi đang chơi. Tab Người chơi và các
thao tác sửa (đổi tên, đổi giá VIP, mở lại buổi đã chốt, xoá buổi, tạo tên người chơi mới, sửa
người chơi) cần mã PIN; không có PIN thì chỉ thêm được người đã có tên vào buổi.
Nhập PIN đúng thì server cấp token 12 giờ, các API sửa kiểm token ở server (`Authorization: Bearer`).
Server chỉ lưu bản băm của PIN và của token; sai PIN 5 lần liên tiếp thì IP đó bị khoá 5 phút;
đổi PIN (`set-pin`) thì mọi token cũ bị thu hồi.

Nhiều máy cùng mở một buổi: máy nào sửa thì các máy khác cập nhật ngay (luồng Server-Sent Events
`/api/events`; app đóng/ẩn thì ngắt, mở lại thì nối lại; mỗi phút vẫn kiểm tra lại phòng khi SSE
bị chặn). Số liệu lưu theo từng người chơi, nên hai máy nhập hai người khác nhau cùng lúc không
đè mất số của nhau; ô đang gõ không bị giật hay đóng bàn phím khi máy khác sửa.

Có thể có nhiều mã PIN cùng lúc, nhập đúng mã nào cũng được (đọc từ stdin, 4–12 chữ số):

```bash
# thêm một mã, các mã cũ vẫn dùng được
printf '%s' "$PIN" | docker exec -i calculator python /app/server.py add-pin
# thay TẤT CẢ mã đang có bằng một mã mới
printf '%s' "$PIN" | docker exec -i calculator python /app/server.py set-pin
```

## Ảnh cashout (evidence)

Trong buổi đang mở, bấm avatar người chơi để mở camera chụp ảnh lúc cashout. Chụp xong ảnh hiện
mờ trong avatar; bấm lại avatar để xem ảnh hoặc chụp lại (ảnh mới thay ảnh cũ, mỗi người một ảnh
mỗi buổi). Buổi đã chốt vẫn xem được ảnh nhưng không chụp lại được.

Ảnh lưu ở `/data/evidence` (host: `/opt/calculator/data/evidence`), record ở bảng `evidence`.

## Tự xoá dữ liệu cũ hơn 2 tháng

Trang chỉ xem lại được 2 tháng. Mốc là thứ hai của tuần chứa ngày cách đây 2 tháng, trừ thêm
1 ngày dự phòng múi giờ. Lúc khởi động và mỗi 6 giờ, server xoá:

- các buổi **đã chốt** tạo trước mốc đó, kèm số liệu từng người trong buổi;
- record `evidence` và file ảnh của các buổi đó, cùng mọi ảnh evidence chụp trước mốc.

Buổi chưa chốt thì giữ lại dù cũ. Người chơi đã lưu không bị xoá. Xoá buổi bằng tay cũng xoá
luôn ảnh của buổi đó. Không lấy lại được dữ liệu đã xoá, trừ khi có bản backup.

## Ảnh chip mẫu (chuẩn bị model đếm chip)

Tab Người chơi → "Gửi ảnh chip mẫu" (cần mã PIN): chọn nhiều ảnh, nhập số chip thật từng màu cho
mỗi ảnh. Ảnh lưu ở `/data/samples` (host: `/opt/calculator/data/samples`), số chip ở file `.json`
cùng tên. Kế hoạch làm model đếm chip chạy trên điện thoại: [docs/chip-model.md](docs/chip-model.md).

## Chạy

Chỉ cần Python 3.11+, không có dependency.

```bash
CALC_DB=./calculator.db PORT=8080 python server.py
```

Hoặc Docker (dữ liệu ở `/data`, container lắng nghe cổng 8080):

```bash
docker build -t calculator .
docker run -d -p 8080:8080 -v "$PWD/data:/data" calculator
```

Backup nhất quán (an toàn khi app đang ghi), có kiểm `integrity_check`:

```bash
python server.py backup > calculator-backup.db
```
