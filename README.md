# AI Auto Video Publisher

Đăng video từ **Google Drive → YouTube** theo file `AI_Auto_Video_Publisher_Theo_Bo_Truyen.xlsx`.
Video được stream qua RAM (khoảng 100 MB), không ghi xuống ổ cứng. Tool chỉ dùng YouTube Data API chính thức.

## Cài đặt (một lần)
1. `pip install -r requirements.txt`
2. Đặt file OAuth client `client_secret.json` (project Google Cloud **Story Publisher**) vào thư mục này.
3. `python main.py auth YT_MAIN`: trình duyệt sẽ mở ra để đăng nhập kênh YouTube.

Token và database được lưu ở `%APPDATA%\StoryPublisher\`, không nằm trong thư mục dự án.

## Dùng hằng ngày
| Lệnh | Việc |
|---|---|
| `python main.py gen TRUYEN_A 20` | Tạo sẵn 20 dòng TAP-001…TAP-020 |
| `python main.py check` | Xem trước tiêu đề, lịch, lỗi (không upload) |
| `python main.py check --files` | Kiểm tra luôn file video trên Drive có tồn tại không |
| `python main.py run --once` | Chạy 1 lượt |
| `start_publisher.bat` | Chạy liên tục, 10 phút một lượt (có thể bỏ vào Startup của Windows) |

## Quy tắc
- Chỉ tập có `approved=ENABLE` và `youtube_enable=ENABLE` mới được đăng.
- Ô trống ở từng tập sẽ lấy giá trị ở `CAU_HINH_BO`. Lịch tự tính từ `start_date`, `publish_times`, `interval_days`, `weekdays`.
- Video được upload trước giờ phát `upload_lead_days` ngày ở chế độ Private kèm `publishAt`, đến giờ YouTube tự công khai. Máy không cần bật vào giờ phát.
- Hết quota thì tool tự dừng và chạy tiếp sau 0h giờ Pacific (khoảng 14–15h giờ Việt Nam).
- Tắt máy giữa chừng thì lần chạy sau tool upload tiếp từ chỗ đang dở.
- Tập bị `LOI` sau 3 lần: sửa dữ liệu rồi đặt `yt_status = CHUA_DANG` để chạy lại.
- Nếu Excel đang mở, tool vẫn đọc được nhưng chỉ ghi trạng thái khi bạn đóng file. Trạng thái được giữ trong database nên không bị mất.

## Bản chạy trên VPS (24/7)

Xem thư mục [`vps/`](vps/) và hướng dẫn chi tiết từng bước tại [`vps/HUONG_DAN.md`](vps/HUONG_DAN.md):
tạo VPS miễn phí trên Google Cloud, chuyển Excel sang Google Sheet, cài đặt bằng một cú bấm đúp.
