# Model đếm chip từ ảnh

Mục tiêu: khi cashout, chụp ảnh các chồng chip của một người chơi, app tự đếm số chip từng
mệnh giá và tính "Dư cuối". Model chạy ngay trên điện thoại (không gửi ảnh đi đâu, không phụ
thuộc dịch vụ ngoài), mất dưới 1 giây.

Trạng thái (11/12/2026): **đang gom ảnh huấn luyện**. Chưa có model, tính năng đếm chip chưa có
trong app. Gemini đã bị loại (xem "Vì sao không dùng Gemini").

## Bộ chip

Tournament Poker (1996V), clay lõi thép, mặt chip in "POKER" và số mệnh giá.
Khai báo ở `CHIPS` trong `server.py`.

| Mệnh giá | Thân chip | Vạch ở viền |
|---|---|---|
| 1 | trắng | xanh dương nhạt |
| 5 | hồng đậm (magenta) | trắng |
| 10 | xanh dương nhạt | trắng (ô xanh đậm) |
| 20 | xanh lá | trắng |
| 50 | cam | đen |
| 100 | đen | đỏ cam |

Cặp dễ nhầm: 1 ↔ 10 (trắng vạch xanh ↔ xanh vạch trắng), 5 ↔ 10 dưới ánh sáng xấu.

Cách người chơi để chip khi cashout: **chồng trộn nhiều màu** (không tách theo màu), chụp từ
bên cạnh. Đây là trường hợp khó nhất: model phải nhận từng lát chip mỏng trong chồng.

## Bước 1: gom ảnh (đang làm)

Trong app: tab Người chơi → "Gửi ảnh chip mẫu" (cần mã PIN) → chọn nhiều ảnh → với mỗi ảnh
nhập số chip thật từng màu → "Gửi kèm số chip".

Server lưu ở `/opt/calculator/data/samples/` (trong container `/data/samples`):
- `YYYYMMDD-HHMMSS-xxxxxx.jpg`: ảnh, cạnh dài tối đa 2048 px.
- cùng tên `.json`: `{"counts": {"1": 7, "5": 7, "10": 2, "20": 3, "50": 2, "100": 2}}`, số
  chip thật trong ảnh. Ảnh không có `.json` thì chưa có số đúng, không dùng để chấm điểm.

Cần khoảng **80–150 ảnh có số đúng** trước khi huấn luyện. Cách chụp:
- Nhiều góc: thấp ngang (15–30° so với mặt bàn), chéo (~45°), và vài ảnh cao hơn như lúc
  chụp thực tế. Góc thấp cho viền chip dày nhất, dễ đếm nhất.
- Chồng chip chiếm phần lớn khung hình, không bị cắt mép, không chồng nào che chồng nào.
- Đủ sáng, tránh bóng đổ lên chồng. Đổi chỗ chụp, mặt bàn, ánh sáng (đèn vàng/trắng, ban ngày).
- Thay đổi số chồng (1–4), độ cao chồng (5–25 chip) và thứ tự màu trong chồng.
- Ảnh khó cũng cần: chồng hơi nghiêng, hơi mờ, có tay/vật khác trong ảnh.

## Bước 2: gắn nhãn

Định dạng YOLO: mỗi chip nhìn thấy là một khung chữ nhật (lát mỏng nằm ngang theo viền chip),
lớp = mệnh giá (6 lớp: 1, 5, 10, 20, 50, 100). Chip trên cùng (thấy mặt) cũng là một khung.

Gắn tay hàng nghìn lát rất mất công, nên làm công cụ gắn nhãn trong app (trang riêng, cần PIN):
1. Kéo một khung quanh cả chồng.
2. Chạm vào các ranh giới giữa các đoạn màu trong chồng, chọn màu mỗi đoạn và số chip trong đoạn.
3. Công cụ chia đều mỗi đoạn thành từng lát chip, sinh nhãn YOLO.
4. Đối chiếu với số đúng trong `.json`: tổng từng màu phải khớp thì mới lưu.

Nhãn lưu cạnh ảnh: `samples/<tên>.txt` (YOLO: `lớp cx cy w h`, toạ độ chuẩn hoá 0–1).

## Bước 3: huấn luyện

- Model: YOLO nhỏ để phát hiện vật thể (`yolo11n` hoặc `yolov8n` của Ultralytics). Lưu ý: thư viện
  Ultralytics theo giấy phép AGPL-3.0, dùng cho app cá nhân thì không sao.
- Ảnh đầu vào 960–1280 px (lát chip mỏng, 640 px dễ mất chi tiết).
- Chia tập: 70% train, 15% val, 15% test, **chia theo buổi chụp** (ảnh cùng một chồng không
  nằm ở cả train lẫn test).
- Augment: đổi sáng/tương phản, xoay nhẹ ±10°, phóng to/thu nhỏ. **Không đổi màu (hue)**
  vì màu là mệnh giá.
- Chạy trên Google Colab miễn phí (GPU, ~20–30 phút) hoặc CPU server i3-4160 (vài giờ).
- Script huấn luyện để trong repo (`tools/train_chips/`), dữ liệu và model không commit vào git.

## Bước 4: chấm điểm

Đo trên tập test, so với số đúng trong `.json`:
- Tỉ lệ ảnh đếm **đúng hoàn toàn** từng màu.
- Sai lệch tổng tiền mỗi ảnh (trung bình và tệ nhất).

Ngưỡng để đưa vào app (đề xuất): ≥ 90% ảnh đúng hoàn toàn, không ảnh nào lệch quá 1 chip.
Chưa đạt thì gom thêm ảnh ở những kiểu đang sai, huấn luyện lại.

## Bước 5: đưa vào app

- Xuất ONNX, lượng tử hoá int8 (~3 MB). Chạy bằng onnxruntime-web (~10 MB wasm), để file trong
  `static/` (không dùng CDN), tải lần đầu rồi trình duyệt giữ lại.
- CSP phải thêm `'wasm-unsafe-eval'` vào `script-src`.
- Giao diện: bấm avatar người chơi → chụp/chọn ảnh → model đếm → màn hình kiểm lại, sửa số
  từng màu (+/−) → "Điền vào dư cuối" hoặc "Cộng thêm vào số đang có". Màn hình này đã từng
  làm cho bản Gemini, lấy lại từ commit `c427f22` (hàm `scanChips` trong `static/app.js`).
- Luôn giữ bước kiểm lại: model sai thì người dùng sửa trước khi điền.

## Vì sao không dùng Gemini

Đã thử 11/12/2026 trên 2 ảnh có số đúng (chụp từ trên cao, chồng trộn màu), mỗi model 2 lần:

| Model | Thời gian | Ảnh 1 (đúng 422) | Ảnh 2 (đúng 600) |
|---|---|---|---|
| gemini-flash-lite-latest | 2–6 giây | 388 / 415 | 1.495 / 1.385 |
| gemini-3.6-flash | 25–73 giây | 440 / 377 | 642 / 660 |
| gemini-3.8-flash | 58–100 giây hoặc lỗi | 292 / lỗi 503 | quá giờ / 369 |
| gemini-flash-latest | thường quá 45 giây hoặc 503 | — | — |

Model nhanh thì sai nặng (đếm ra 7 chip đen ở ảnh không có chip đen nào), model khá hơn vẫn
lệch 18–60 điểm, mỗi lần chạy một kết quả, lại chậm và hay báo quá tải ở gói miễn phí.
