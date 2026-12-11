# SmartPC Expert v1.0 — Hướng dẫn sử dụng

## Cài đặt và chạy

Yêu cầu: Windows 11, Python 3.12, PowerShell. Mở PowerShell tại thư mục gốc project. Nếu chưa có môi trường ảo, thực hiện:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Khởi chạy ứng dụng chỉ trên máy cục bộ:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

Mở http://127.0.0.1:8501 hoặc địa chỉ cục bộ mà Streamlit thông báo. Dừng bằng Ctrl+C trong terminal. Nếu đã cài .venv thì bỏ qua bước cài đặt.

## Quy trình tư vấn

1. Nhập ngân sách nguyên dương (VND) bằng chữ số ASCII 0–9, tối đa 16 chữ số và không vượt 9.007.199.254.740.991 VND. Không dùng dấu phân cách, dấu âm/dương, số thập phân hoặc ký pháp khoa học.
2. Chọn một hoặc nhiều mục đích: học tập/văn phòng, lập trình, eSports, AAA, đồ họa 2D hoặc dựng phim/3D.
3. Chọn Laptop, PC hoặc Tự động; chọn mức di chuyển, mức tải và ưu tiên nâng cấp.
4. Khai báo đã có ngoại vi chưa. Khi PC được xem xét mà chưa có ngoại vi, nhập số tiền dự phòng từ 0 đến tổng ngân sách; 0 là xác nhận không phát sinh chi phí.
5. Nhấn **Tư vấn cấu hình**. Đọc yêu cầu tối thiểu, tối đa ba phương án mỗi loại máy, chi phí, ngân sách còn lại và bảng so sánh. Kết quả tạm ẩn khi đang chỉnh ô tiền; kết quả hiện rõ ngân sách của lần tư vấn đã gửi.
6. Mở phần vết suy diễn để giải thích luật đã kích hoạt; với PC, xem các kiểm tra tương thích. Thay đổi đầu vào và nhấn tư vấn lại.

Ứng dụng có thể không tìm được phương án. Không tự hạ yêu cầu hoặc vượt ngân sách. Không dùng dữ liệu demo để quyết định mua máy thật.

## Kịch bản trình diễn trước giảng viên

| Kịch bản | Đầu vào | Kết quả cần quan sát |
|---|---|---|
| Laptop lập trình | 15 triệu; lập trình; tự động; di động cao; tải trung bình; đã có ngoại vi | Laptop; RAM từ 16 GB; giải thích TYPE02/SPEC02 |
| Nhiều mục đích | 26 triệu; lập trình + video/3D; tự động; di động trung bình; tải trung bình; đã có ngoại vi | Xem xét cả hai; RAM từ 32 GB; VRAM từ 8 GB; SSD từ 1000 GB |
| PC có ngoại vi dự phòng | 15 triệu; văn phòng; PC; di động thấp; tải nhẹ; chưa có ngoại vi; dự phòng 10 triệu | Tổng chi phí đã gồm dự phòng; không vượt 15 triệu |
| Không có kết quả | 1 đồng; laptop; video/3D; di động cao; tải nặng; đã có ngoại vi | Cảnh báo không có phương án, không nới lỏng yêu cầu |
| Dữ kiện không hợp lệ | Ngân sách 0; không chọn mục đích | Lỗi nhập liệu, không tư vấn |

## Bảo trì tri thức

Tệp runtime là [knowledge_base.json](../data/knowledge_base.json). Tệp [bản bàn giao gốc](../handoff/knowledge_base.json) là baseline đối chiếu, không phải runtime thứ hai. Sao lưu trước khi sửa. Giữ ID duy nhất, kiểu dữ liệu, miền giá trị, luật bắt buộc và bất biến suy diễn; không trộn bản ghi REF vào demo_catalog. Validator kiểm tra cấu trúc và ngữ nghĩa mô hình; người bảo trì vẫn chịu trách nhiệm xác minh chất lượng tri thức mới. Khởi chạy lại sau khi sửa dữ liệu và kiểm thử trước khi sử dụng.

Tệp phải là JSON UTF-8 hợp lệ. Khi ứng dụng nạp lại mà tri thức đổi hoặc lỗi, kết quả tư vấn cũ bị vô hiệu hóa. Sau khi sửa tệp, tải lại ứng dụng và tư vấn lại.

```powershell
.\.venv\Scripts\python.exe -B -c "from smartpc.knowledge import load_knowledge; k=load_knowledge('data/knowledge_base.json'); print(len(k.rules))"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Kiểm thử trình duyệt tùy chọn (chỉ khi Python hệ thống đã có Playwright và Google Chrome):

```powershell
python tests/browser_exploratory.py
```

Script sử dụng server cục bộ riêng và bản sao tri thức tạm; kết quả lưu tại `.harness/state/browser-audit-results.json`. Không cần bổ sung Playwright vào dependencies chạy sản phẩm.

## Xử lý sự cố

- Không tìm thấy Python: kiểm tra python --version và đường dẫn cài đặt.
- Không tìm thấy Streamlit: dùng Python trong .venv và cài requirements.txt.
- Cổng 8501 đang bận: thêm --server.port 8502 khi chạy.
- JSON lỗi: đọc thông báo xác thực, sửa hoặc khôi phục bản sao đã kiểm chứng.
- Không có kết quả: xem lý do và thay đổi đầu vào có chủ đích; không coi đó là lỗi mặc định.

Tham khảo [README](../README.md), [SRS](../handoff/SRS.md) và [SDS](../handoff/SDS.md).
