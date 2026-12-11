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

## Đếm chip bằng ảnh

Bấm vào avatar của người chơi trong buổi đang chơi để chụp ảnh chồng chip hoặc chọn ảnh có sẵn trong máy. Server gửi ảnh tới
Gemini API (gói miễn phí của Google), nhận số chip từng loại theo màu, hiện ra để kiểm lại/sửa
rồi điền vào "Dư cuối" (hoặc cộng thêm, khi chụp nhiều chồng riêng).

Bộ chip (Tournament Poker 1996V) khai báo ở `CHIPS` trong `server.py`: 1 trắng, 5 hồng,
10 xanh dương nhạt, 20 xanh lá, 50 cam, 100 đen. Cần biến môi trường `GEMINI_API_KEY` (lấy ở https://aistudio.google.com/apikey);
không có thì nút chụp ảnh không hiện. `GEMINI_MODEL` đổi model: danh sách cách nhau dấu phẩy, model quá tải (503) hoặc hết lượt (429) thì
thử model kế (mặc định `gemini-flash-latest,gemini-flash-lite-latest,gemini-3.6-flash`).
Mỗi IP tối đa 10 lần đếm/phút. Ảnh chỉ đi qua server tới Google, không lưu lại.

Ảnh chip mẫu (để xem hoặc huấn luyện model đếm chip riêng): tab Người chơi → "Gửi ảnh chip mẫu",
chọn nhiều ảnh cùng lúc. Cần mã PIN; ảnh lưu ở `samples/` cạnh file DB (`/data/samples`, trên host là
`/opt/calculator/data/samples`).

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
