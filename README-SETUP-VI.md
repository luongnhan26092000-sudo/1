# Tự động cập nhật giá xăng dầu cho GitHub Pages

## Vì sao bản cũ không tự cập nhật?

- `index.html` chỉ gọi `data.json` một lần lúc mở trang và khi bấm nút **Tải lại dữ liệu**; không có bộ hẹn giờ tải mới.
- `data.json` hiện lưu đến `dataThrough = 2026-12-30`, nhưng kỳ dữ liệu cuối cùng trong `periods[]` là `2026-12-24`.
- E10/E5 trong `index.html` cũng đang là mảng giá ghi cứng, không tự lấy từ Petrolimex. Giá mới từ 00:00 ngày 01/01/2027 chưa có trong dữ liệu cũ.

## Cấu trúc cần có ở thư mục gốc repository `luongnhan26092000-sudo/1`

```text
index.html
 data.json
scripts/
  update_fuel_prices.py
.github/
  workflows/
    update-fuel-prices.yml
```

## Cách cài một lần

1. Mở repository `luongnhan26092000-sudo/1` trên GitHub, nhánh `main`.
2. Thay `index.html` ở thư mục gốc bằng file `index.html` trong gói này.
3. Thay `data.json` ở thư mục gốc bằng file `data.json` trong gói này.
4. Tải thư mục `scripts/` và `.github/workflows/` lên đúng đường dẫn như sơ đồ trên. GitHub không nhận một thư mục rỗng, nên cần upload hai file bên trong.
5. Vào **Settings → Actions → General → Workflow permissions**, chọn **Read and write permissions**, rồi Save. Workflow cần quyền ghi `data.json` vào repository.
6. Vào tab **Actions**, chọn **Auto update Petrolimex fuel prices**, bấm **Run workflow** một lần để kiểm tra.

Sau khi cài, GitHub Actions tự kiểm tra mỗi 15 phút. Nếu giá thay đổi, workflow ghi thêm một kỳ vào `data.json` và tự commit. Nếu giá chưa đổi, không tạo kỳ lịch sử trùng. Trang web tự tải lại `data.json` mỗi 5 phút, khi quay lại tab hoặc khi mạng kết nối trở lại.

## Nguồn dữ liệu và giới hạn

- Nguồn chính: API công khai của Petrolimex (`portals.petrolimex.com.vn`), dựa theo CMS API đang được website Petrolimex sử dụng.
- Dự phòng: endpoint Petrolimex-only của VietFuel API cộng đồng. Script chỉ chấp nhận đủ 4 mặt hàng mà ứng dụng đang hiển thị: Diesel 0,05S-II, Diesel 0,001S-V, E10 RON 95-III và E5 RON 92-II; đồng thời cần có giá cả Vùng 1 và Vùng 2. Nếu thiếu mặt hàng, script dừng và **không ghi đè dữ liệu tốt đang có**.
- Script cố lấy giờ hiệu lực từ thông cáo điều chỉnh giá trên website Petrolimex. Nếu không đọc được giờ hiệu lực, nó dùng thời điểm phát hiện gần nhất (chu kỳ kiểm tra 15 phút), vì vậy giờ lịch sử có thể lệch tối đa khoảng một chu kỳ trong trường hợp nguồn thông cáo không truy cập được.
- GitHub Actions là lịch chạy ở máy chủ; chỉ thêm JavaScript trong `index.html` thì không thể tự cập nhật tệp `data.json` trên GitHub. Cần workflow một lần như gói này.
