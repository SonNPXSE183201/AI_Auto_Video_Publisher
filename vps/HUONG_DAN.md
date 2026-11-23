# AI Auto Video Publisher — bản chạy trên VPS

Tool chạy 24/7 trên một máy chủ ảo (VPS) của Google Cloud. **Máy tính của bạn tắt cũng không sao.**

Hằng ngày bạn chỉ cần:

- **Sửa lịch đăng trong Google Sheet** (trên máy tính hoặc điện thoại). Sheet này thay cho file Excel.
- **Bấm đúp `2_MO_BANG_DIEU_KHIEN.bat`** khi muốn xem tool đang làm gì.

Mục lục:

1. [Chọn VPS — nghiên cứu băng thông](#1-chọn-vps--nghiên-cứu-băng-thông)
2. [Chuẩn bị trước khi bắt đầu](#2-chuẩn-bị-trước-khi-bắt-đầu)
3. [Tạo VPS miễn phí trên Google Cloud (từng bước)](#3-tạo-vps-miễn-phí-trên-google-cloud-từng-bước)
4. [Đặt cảnh báo phí](#4-đặt-cảnh-báo-phí)
5. [Chuyển file Excel thành Google Sheet](#5-chuyển-file-excel-thành-google-sheet)
6. [Đưa tool lên VPS](#6-đưa-tool-lên-vps)
7. [Kiểm tra tool đã chạy đúng](#7-kiểm-tra-tool-đã-chạy-đúng)
8. [Dùng hằng ngày](#8-dùng-hằng-ngày)
9. [Tool upload theo thứ tự nào](#9-tool-upload-theo-thứ-tự-nào)
10. [Xử lý sự cố](#10-xử-lý-sự-cố)
11. [Dùng VPS khác (Hetzner, Contabo…)](#11-dùng-vps-khác-hetzner-contabo)
12. [Cấu trúc thư mục](#12-cấu-trúc-thư-mục)

---

## 1. Chọn VPS — nghiên cứu băng thông

### Mỗi tháng tool cần bao nhiêu băng thông?

- Mỗi tập khoảng 8 GB. Tool **tải về** 8 GB từ Drive rồi **đẩy lên** 8 GB sang YouTube, tức khoảng **16 GB/tập**.
- Quota YouTube giới hạn khoảng **5 tập/ngày**, tức khoảng **80 GB/ngày** và **≈ 2,4 TB/tháng**.
- RAM tool dùng khoảng 150 MB. Video không lưu xuống ổ cứng, nên ổ cứng không quan trọng.

**Băng thông là yếu tố quyết định khi chọn VPS.** Nhiều gói VPS rẻ chỉ cho 1–2 TB/tháng, không đủ dùng.

| Lựa chọn | Giá/tháng | Băng thông | Nhận xét |
|---|---|---|---|
| **Google Cloud e2-micro (ĐANG DÙNG)** | **0 đ** (gói Free Tier) | Lưu lượng **tới YouTube và Drive không tính phí**. Tải vào luôn miễn phí. | Nằm ngay trong mạng Google: một tập 8 GB upload trong khoảng **6 phút**, máy tính nhà mất khoảng 30 phút. |
| Hetzner (Đức/Phần Lan/Mỹ) | khoảng 4–6 € | 20 TB/tháng (EU/US) | Dư sức. Gói rẻ đôi khi hết hàng. |
| Contabo (có Singapore) | khoảng 5–7 € | "Không giới hạn", bị bóp còn 100 Mbit/s nếu trung bình vượt 100 Mbit/s suốt 10 ngày | Tool chỉ dùng trung bình khoảng 8 Mbit/s nên không bị bóp. |
| VPS Việt Nam | 100–200 nghìn đ | Băng thông **quốc tế** hay bị giới hạn | Không khuyên dùng. |

Nguồn đã kiểm tra (11/2026):

- [Bảng giá mạng Google Cloud](https://cloud.google.com/vpc/network-pricing): lưu lượng tới YouTube và Drive được ghi "No charge".
- [Google Cloud Free Tier](https://cloud.google.com/free/docs/compute-getting-started): 1 máy e2-micro miễn phí ở us-west1/us-central1/us-east1, kèm 30 GB ổ standard.
- [Hetzner 20 TB](https://betterstack.com/community/guides/web-servers/hetzner-cloud-review/)
- [Contabo Singapore](https://contabo.com/en/vps-singapore)

---

## 2. Chuẩn bị trước khi bắt đầu

| Cần có | Ở đâu |
|---|---|
| Tài khoản Google **của kênh YouTube** | Tài khoản dùng để đăng nhập YouTube Studio |
| Project Google Cloud **Story Publisher** (`story-publisher-513916`) | Đã tạo từ bản tool chạy trên máy tính |
| File **`client_secret.json`** (OAuth client loại *Desktop app*) | Google Cloud → APIs & Services → Credentials → tải về. Đặt cạnh file `1_CAI_DAT_LEN_VPS.bat`, hoặc ở thư mục cha. **Không đưa file này lên GitHub.** |
| Tài khoản thanh toán Google Cloud có gắn thẻ | Bắt buộc để tạo VPS, kể cả gói miễn phí |
| Windows 10/11 có **OpenSSH Client** | Thường có sẵn. Nếu thiếu: Settings → System → Optional features → Add → *OpenSSH Client* |
| File Excel lịch đăng `AI_Auto_Video_Publisher_Theo_Bo_Truyen.xlsx` | Thư mục tool cũ |

---

## 3. Tạo VPS miễn phí trên Google Cloud (từng bước)

> Làm **đúng từng mục** dưới đây. Chọn sai vùng, loại máy hoặc loại ổ đĩa là bị tính phí.

### 3.1. Bật Compute Engine API

1. Mở https://console.cloud.google.com/compute/instances?project=story-publisher-513916
2. Nếu thấy trang **Compute Engine API**, bấm **Enable**. Đợi 1–2 phút cho đến khi hiện trang *VM instances*.
   - Nếu Google hỏi tài khoản thanh toán, chọn tài khoản đã gắn thẻ.

### 3.2. Tạo khóa SSH trên máy tính (để máy tính kết nối được VPS)

Bấm đúp `1_CAI_DAT_LEN_VPS.bat` một lần, rồi đóng cửa sổ khi nó hỏi IP. File `.bat` sẽ tự tạo khóa tại `%USERPROFILE%\.ssh\story_publisher_ed25519`.

Mở PowerShell và chạy lệnh dưới để xem khóa công khai:

```powershell
Get-Content $env:USERPROFILE\.ssh\story_publisher_ed25519.pub
```

Kết quả là một dòng dạng `ssh-ed25519 AAAA… publisher`. **Copy cả dòng.** Chữ `publisher` ở cuối chính là tên đăng nhập VPS.

### 3.3. Điền form CREATE INSTANCE

Trên trang *VM instances*, bấm **Create instance**. Đóng bảng *Tutorial* bên phải nếu nó che màn hình.

**Mục *Machine configuration*:**

| Ô | Giá trị |
|---|---|
| Name | `story-publisher` |
| Region | **`us-central1 (Iowa)`**. Cũng được `us-west1` hoặc `us-east1`. **Không chọn vùng khác.** |
| Zone | Any |
| Series | **E2** (thường đã chọn sẵn) |
| Machine type | Kéo xuống *Machine type* → *Preset* → nhóm **Shared-core** → **`e2-micro (0.25-2 vCPU, 1 GB memory)`**. Mặc định là e2-medium, **phải đổi**. |
| Provisioning model | Standard |

**Mục *OS and storage*:** bấm **Change**.

| Ô | Giá trị |
|---|---|
| Operating system | **Debian** (Debian 12/13) hoặc Ubuntu 24.04 LTS |
| Boot disk type | **`Standard persistent disk`**. Mặc định là *Balanced*, loại đó **tốn phí**. |
| Size (GB) | **30** |

Bấm **Select**.

**Mục *Data protection*:** chọn **No backups**. Snapshot tính phí lưu trữ, còn dữ liệu quan trọng đã nằm ở Drive và Sheet.

**Mục *Networking*:** để mặc định. Không cần tích HTTP/HTTPS.

**Mục *Observability*:** **bỏ tích** *Install Ops Agent for Monitoring and Logging*. Máy 1 GB RAM không nên chạy thêm, và Ops Agent có thể phát sinh phí logging.

**Mục *Security*:**

1. Kéo xuống *VM access*, bấm **Manage access**.
2. Ở *Add manually generated SSH keys*, bấm **+ Add item**.
3. Dán dòng khóa đã copy ở bước 3.2 (`ssh-ed25519 AAAA… publisher`).

Bảng *Monthly estimate* bên phải sẽ ghi khoảng **$6/tháng**. Đây là **giá niêm yết**, gói Free Tier sẽ trừ phần e2-micro này. Dòng *30 GB standard persistent disk* phải ghi **$0.00**.

Bấm **Create**. Đợi khoảng 1 phút đến khi cột *Status* có dấu ✔ xanh.

### 3.4. Lấy địa chỉ IP

Ở trang *VM instances*, copy số trong cột **External IP** (ví dụ `34.xx.xx.xx`).

> IP này có thể đổi nếu bạn **Stop** rồi **Start** lại máy ảo, còn *Reset* thì không đổi. Nếu IP đổi, chạy lại `1_CAI_DAT_LEN_VPS.bat`, gõ `k` để nhập IP mới.

### 3.5. Bật Google Sheets API

1. Mở https://console.cloud.google.com/apis/library/sheets.googleapis.com?project=story-publisher-513916
2. Bấm **Enable**.

---

## 4. Đặt cảnh báo phí

Gói miễn phí không tốn tiền nếu làm đúng mục 3. Dù vậy vẫn nên đặt cảnh báo để Google gửi email ngay khi có phí.

1. Mở https://console.cloud.google.com/billing/budgets, bấm **Create new** (hoặc *Create budget*).
2. **Define:** chọn **Alerts only**. Name: `Story Publisher VPS - canh bao phi`. Bấm **Next**.
3. **Scope:**
   - *Projects*: để mặc định.
   - *Services*: bấm vào ô, gõ `Compute Engine`, **chỉ tích *Compute Engine***, rồi bấm **OK**.

   Lý do: nếu không lọc theo dịch vụ, cảnh báo sẽ tính luôn tiền của các dịch vụ khác cùng tài khoản thanh toán (ví dụ Gemini API) và báo động sai.

   Bấm **Next**.
4. **Amount:** *Specified amount* = `25000` nếu tài khoản tính bằng VND (≈ 1 USD), hoặc `1` nếu tính bằng USD. Bấm **Next**.
5. **Actions:** giữ 50% / 90% / 100% và tích *Email alerts to billing admins and users*.
6. Bấm **Finish**.

Sau khoảng 1 tuần, mở lại trang Budgets: cột *Spend* phải là **0**.

---

## 5. Chuyển file Excel thành Google Sheet

> Google **không cho** ứng dụng xin quyền tạo file Drive (`drive.file`) cùng lúc với quyền YouTube (lỗi `400 invalid_request`). Vì vậy bước này bạn làm bằng tay, mất khoảng 1 phút.

1. **Tắt tool trên máy tính trước** (cửa sổ đen `start_publisher.bat`). Như vậy file Excel có trạng thái mới nhất và không bị ghi tiếp.
2. Mở https://drive.google.com bằng **tài khoản Google của kênh**.
3. Bấm **Mới → Tải tệp lên**, chọn `AI_Auto_Video_Publisher_Theo_Bo_Truyen.xlsx`.
4. Mở file vừa tải lên, bấm **Tệp → Lưu dưới dạng Google Trang tính**.
5. Copy **link** của Google Sheet mới, dạng `https://docs.google.com/spreadsheets/d/…/edit`. Giữ link này cho mục 6.

Các tab, cột, dropdown và công thức được giữ nguyên. File `.xlsx` gốc trên Drive có thể xóa sau.

---

## 6. Đưa tool lên VPS

1. Kiểm tra `client_secret.json` đã nằm cạnh `1_CAI_DAT_LEN_VPS.bat`, hoặc ở thư mục cha.
2. Bấm đúp **`1_CAI_DAT_LEN_VPS.bat`**.
3. Nhập **IP** của VPS (mục 3.4). Ở câu *Tên đăng nhập*, nhấn **Enter** để dùng `publisher`.
   - Script lưu IP vào `windows\vps.txt`. Những lần sau chỉ cần nhấn Enter ở câu *Dùng VPS này?*.
4. Nếu báo *"Chưa kết nối được bằng khóa"*: kiểm tra lại mục 3.3 phần *Security* (khóa SSH). Có thể thêm khóa sau: bấm tên máy → **Edit** → *SSH Keys* → **Add item** → dán → **Save**, rồi nhấn Enter trong cửa sổ đen.
5. Chọn **1. CÀI LẦN ĐẦU**.
   - Nếu tool trên máy tính còn chạy, script hỏi để tắt. Nhấn **Enter** để đồng ý.
   - Script gửi lên VPS: code, `client_secret.json` và **lịch sử upload** (`%APPDATA%\StoryPublisher\publisher.db`), để không đăng trùng và upload dở thì làm tiếp.
   - Script cài Python, thư viện, dịch vụ chạy nền và lệnh `ap` (lần đầu mất 1–3 phút).
6. Script tự mở **Cài đặt lần đầu** trên VPS (5 bước):
   - **Bước 1 — client_secret:** tự động.
   - **Bước 2 — Đăng nhập Google:**
     1. Bôi đen cả đường link hiện ra, chuột phải để copy, rồi dán vào Chrome.
     2. Chọn **tài khoản Google của kênh**. Nếu được hỏi chọn kênh, chọn đúng kênh YouTube.
     3. Màn hình *"Google chưa xác minh ứng dụng này"*: bấm **Nâng cao** → **Đi tới Story Publisher (không an toàn)** → tích chọn hết các quyền → **Tiếp tục**.
     4. Chrome báo *"Không thể truy cập trang web này"* (localhost). Vậy là **đúng**.
     5. Copy **toàn bộ địa chỉ** trên thanh địa chỉ (bắt đầu bằng `http://localhost:8765/?state=…&code=…`), dán vào cửa sổ đen bằng chuột phải, rồi nhấn **Enter**.
     6. Mỗi link chỉ dùng được một lần. Nếu lỗi, tool tự tạo link mới.
   - **Bước 3 — Google Sheet:** dán link Sheet ở mục 5. Tool tự thêm 3 dòng `tam_dung`, `vps_lan_chay_cuoi`, `vps_quota_hom_nay` vào tab `CAU_HINH`.
   - **Bước 4 — Lịch sử upload:** tự nhập dữ liệu từ máy tính.
   - **Bước 5 — Bật tool:** tự bật dịch vụ nền `story-publisher`.
7. Thấy dòng *"Tool đang chạy. Tắt máy tính thoải mái"* là xong.

> ⚠️ Từ đây **không mở lại `start_publisher.bat`** trên máy tính và **không dùng file Excel cũ**. Hai nơi cùng chạy sẽ upload trùng video.

---

## 7. Kiểm tra tool đã chạy đúng

1. Bấm đúp **`2_MO_BANG_DIEU_KHIEN.bat`**, chọn **1. Xem tình trạng**:
   - *Tool nền: ĐANG CHẠY*
   - *Đang upload:* thanh tiến độ của tập đang làm
   - *Sắp phát:* các tập đã lên lịch kèm link `youtu.be`
2. Mở Google Sheet, tab của bộ truyện: cột `yt_upload_progress` tăng 5%, 10%… và `yt_status` đổi sang `DA_LEN_LICH` khi xong.
3. Mở YouTube Studio → Nội dung: video mới ở trạng thái **Đã lên lịch**, đúng giờ, đúng thumbnail và danh sách phát.

---

## 8. Dùng hằng ngày

### Sửa lịch, thêm tập: chỉ làm trong Google Sheet

Cách làm giống hệt file Excel trước đây: các tab `TRUYEN_*`, các cột `approved`, `yt_date`, `yt_time`...

- Sửa xong **không cần lưu, không cần đóng**. Tối đa **10 phút** sau tool sẽ đọc thấy.
- Đổi `yt_date`/`yt_time` của tập **đã upload nhưng chưa phát**: tool tự đổi giờ trên YouTube (tốn 50 quota).
- Tool tự ghi vào Sheet: `yt_status`, % upload, link video, lỗi (`yt_error`), và nhật ký ở tab `NHAT_KY`.

### Tab `CAU_HINH` — điều khiển từ điện thoại

| Dòng | Ý nghĩa |
|---|---|
| `tam_dung` | Đổi thành **YES** để tạm dừng upload tập mới (tập đã lên lịch vẫn phát). Đổi lại **NO** để chạy tiếp. |
| `vps_lan_chay_cuoi` | Tool tự ghi lần chạy gần nhất. **Quá 30 phút không đổi** = tool có vấn đề → mở bảng điều khiển. |
| `vps_quota_hom_nay` | Quota YouTube đã dùng hôm nay / 10.000. |

### Bảng điều khiển `2_MO_BANG_DIEU_KHIEN.bat`

```
 1. Xem tình trạng (đang upload gì, sắp phát gì, lỗi gì)
 2. Xem nhật ký hoạt động
 3. Kiểm tra lịch trong Google Sheet có lỗi không
 4. Bật / Tắt tool
 5. Khởi động lại tool
 6. Đăng nhập Google lại
 7. Cài đặt lần đầu / đổi Google Sheet
 0. Thoát (tool vẫn chạy nền)
```

### Hết quota thì sao?

Cứ để tool chạy. Khi quota hôm nay không đủ cho một tập, tool ghi *"Quota hôm nay còn … dừng"* rồi chờ. Khoảng **14–15h giờ VN** quota reset và tool tự chạy tiếp. Máy e2-micro chạy cả tháng vẫn trong gói miễn phí.

### Cập nhật tool khi có bản mới

Bấm đúp `1_CAI_DAT_LEN_VPS.bat`, chọn **2. CHỈ CẬP NHẬT CODE**. Dữ liệu trên VPS giữ nguyên.

---

## 9. Tool upload theo thứ tự nào

Mỗi lượt (10 phút một lần), tool:

1. Lấy các tập `approved = ENABLE` chưa upload **của mọi bộ** (mọi tab `TRUYEN_*`).
2. Chỉ giữ tập có giờ phát trong **`upload_lead_days`** ngày tới (đặt ở `CAU_HINH_BO`, hiện là 7).
3. Xếp theo **giờ phát sớm nhất**, không phân biệt bộ nào.
4. Upload lần lượt. Trước mỗi tập, kiểm tra quota còn đủ khoảng 1.710 đơn vị không; không đủ thì chờ hôm sau.

**Trùng giờ phát:** bộ có **tab nằm bên trái** trong Sheet được upload trước. Cùng một bộ thì phần số nhỏ hơn trước. Trên YouTube cả hai vẫn công khai đúng giờ.

**Lưu ý dung lượng:** quota 10.000/ngày ≈ **5 tập/ngày**. Tổng số tập phát mỗi ngày của tất cả các bộ **không nên vượt 5**, nếu không tool sẽ upload trễ dần và báo `LOI` *"giờ phát đã qua"*. Muốn nhiều hơn thì xin tăng quota (YouTube API audit).

---

## 10. Xử lý sự cố

| Hiện tượng | Cách xử lý |
|---|---|
| Chrome báo **"Đã chặn quyền truy cập: Lỗi uỷ quyền — Lỗi 400: invalid_request … scopes that cannot be requested together"** | Code cũ còn xin quyền `drive.file`. Cập nhật tool (mục 8 → *Cập nhật tool*) rồi đăng nhập lại. |
| **"API Google chưa được bật cho project"** | Mở link tool in ra và bấm **Enable** (thường là Google Sheets API), đợi 1 phút, chạy lại. |
| **"Chưa kết nối được bằng khóa"** khi chạy `.bat` | Kiểm tra IP (mục 3.4) và khóa SSH trong *Edit → SSH Keys* của máy ảo. Tên đăng nhập phải trùng chữ cuối của dòng khóa (`publisher`). |
| Tập bị **`LOI`** trong Sheet | Đọc `yt_error`, sửa trong Sheet, rồi đặt `yt_status = CHUA_DANG`. Tool thử lại ở lượt sau. |
| **"Đăng nhập Google … đã hết hạn hoặc bị thu hồi"** | Bảng điều khiển → **6. Đăng nhập Google lại**. |
| `vps_lan_chay_cuoi` không đổi quá 30 phút | Bảng điều khiển → **2. Xem nhật ký** để đọc lỗi → **5. Khởi động lại tool**. Nếu không vào được VPS: Google Cloud → VM instances → ⋮ → **Reset**. |
| Thiếu thumbnail | Tool vẫn upload video và tự đặt thumbnail khi ảnh xuất hiện trên Drive (thử lại mỗi lượt). |
| Upload dở thì VPS khởi động lại | Không sao. Tool tự bật lại và upload tiếp từ chỗ đang dừng. |

---

## 11. Dùng VPS khác (Hetzner, Contabo…)

1. Tạo VPS **Ubuntu 24.04** hoặc **Debian 12/13**, tối thiểu 1 GB RAM. Chọn gói có **≥ 3 TB/tháng** băng thông.
2. Ghi lại **IP** và **mật khẩu root** nhà cung cấp gửi.
3. Chạy `1_CAI_DAT_LEN_VPS.bat`, nhập IP, tên đăng nhập gõ **`root`**.
4. Khi báo chưa kết nối được, gõ **`b`**, rồi nhập mật khẩu root **một lần** (gõ mật khẩu sẽ không hiện chữ). Script tự cài khóa SSH.
5. Làm tiếp từ mục 6 bước 5.

---

## 12. Cấu trúc thư mục

```
1_CAI_DAT_LEN_VPS.bat      Bấm đúp: cài lần đầu / cập nhật code lên VPS
2_MO_BANG_DIEU_KHIEN.bat   Bấm đúp: mở bảng điều khiển trên VPS
app.py                     Bảng điều khiển, cài đặt lần đầu, vòng chạy nền
publisher/                 Lõi: Drive, YouTube, Google Sheet, lập lịch, database
linux/install.sh           Cài đặt trên VPS (Python, systemd, lệnh ap, swap)
windows/deploy.ps1         Kết nối SSH, đóng gói, gửi lên VPS
windows/vps.txt            IP + tên đăng nhập VPS (tự tạo, KHÔNG đưa lên GitHub)
```

Trên VPS:

- Code nằm ở `~/story-publisher`.
- Dữ liệu (token, database, nhật ký) ở `~/.story-publisher`.
- Dịch vụ nền tên `story-publisher`; xem trạng thái bằng `systemctl status story-publisher`.

**Không bao giờ đưa lên GitHub:** `client_secret*.json`, `token*.json`, `*.db`, `windows/vps.txt` (đã có trong `.gitignore`).
