# Công cụ tính toán

Sổ ghi số dư cuối buổi chơi, tối ưu cho iPhone.

- Nhập tên, số VIP và số dư cuối của từng người. Âm/dương = dư cuối − giá 1 VIP × số VIP.
- Tổng dương, tổng âm và độ lệch cập nhật ngay khi gõ; chốt buổi khi khớp.
- Lưu người chơi để chọn lại, lịch sử các buổi, tổng dương/âm theo tuần (thứ hai → chủ nhật).
- Giá 1 VIP mặc định 200, chỉnh được; mỗi buổi giữ giá riêng.

Không có đăng nhập: ai mở được trang là ghi được số của buổi đang chơi. Tab Người chơi và các
thao tác sửa (đổi tên, đổi giá VIP, mở lại buổi đã chốt, xoá buổi, sửa người chơi) cần mã PIN:
nhập PIN đúng thì server cấp token 12 giờ, các API sửa kiểm token ở server (`Authorization: Bearer`).
Server chỉ lưu bản băm của PIN và của token; sai PIN 5 lần liên tiếp thì IP đó bị khoá 5 phút;
đổi PIN thì mọi token cũ bị thu hồi.

Đặt hoặc đổi mã PIN (đọc từ stdin, 4–12 chữ số):

```bash
printf '%s' "$PIN" | docker exec -i calculator python /app/server.py set-pin
```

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
