# SmartPC Expert

Hệ chuyên gia học thuật tư vấn chọn **Laptop** hoặc **PC để bàn** (tiếng Việt) xây dựng trên **Python 3.12**, **Streamlit**, cơ sở tri thức **SWI-Prolog**, suy diễn tiến theo luật (forward chaining), 14 vị từ kiểm tra tương thích mô hình hóa (`COMP01–COMP14`) và tìm kiếm quay lui cắt tỉa theo ràng buộc.

> **Cảnh báo dữ liệu học thuật**: Toàn bộ sản phẩm, phân cấp hiệu năng (`tier`), thuộc tính vật lý và giá trong danh mục đề xuất đều là dữ liệu tổng hợp minh họa (`synthetic_demo`), không phải báo giá thị trường thực tế hay chứng nhận tương thích phần cứng. Các quan sát tham chiếu thị trường (`REF-*`) không bao giờ xuất hiện trong kết quả đề xuất.

## Cấu trúc dự án

- [app.py](app.py): Giao diện Streamlit tiếng Việt (một trang, chống hiển thị kết quả cũ khi đổi đầu vào).
- [smartpc/](smartpc/__init__.py):
  - [models.py](smartpc/models.py): Dataclasses và enums miền nghiệp vụ.
  - [knowledge.py](smartpc/knowledge.py): Xác thực cấu trúc và ngữ nghĩa dữ liệu từ Prolog (`load_knowledge`, `validate_knowledge`).
  - [inference.py](smartpc/inference.py): Bộ suy diễn tiến tất định theo giai đoạn (`MAX` / `OR` / `UNION`, cô lập `TYPE04`).
  - [compatibility.py](smartpc/compatibility.py): 14 vị từ tương thích `COMP01–COMP14` theo allowlist.
  - [recommendation.py](smartpc/recommendation.py): Lọc/xếp hạng laptop và tìm kiếm PC quay lui + cắt tỉa cận dưới (`BUD01–BUD06`).
  - [explanation.py](smartpc/explanation.py): Sinh giải thích thực tế từ vết luật và kết quả kiểm tra tương thích.
  - [service.py](smartpc/service.py): Xác thực đầu vào và điều phối quy trình tư vấn (`consult`).
- [prolog.py](smartpc/prolog.py): Cầu nối SWI-Prolog (timeout 10 giây). Python xử lý suy diễn tiến, tương thích, tìm kiếm và [Gap Analysis](smartpc/upgrade.py); [backward.py](smartpc/backward.py) kiểm định chứng minh suy diễn lùi thực thi bằng Prolog. [upgrade_service.py](smartpc/upgrade_service.py) đánh giá phương án RAM/SSD đã cung cấp (P14 đã nghiệm thu kỹ thuật qua review độc lập ngày 14/12/2026, trong phạm vi học thuật; giao diện nâng cấp P16 chưa triển khai).
- [knowledge/knowledge_base.pl](knowledge/knowledge_base.pl): Cơ sở tri thức runtime — 35 luật, 38 bản ghi tổng hợp, 16 quan sát tham chiếu.
- [requirements.txt](requirements.txt): Dependencies chạy ứng dụng.
- [.streamlit/config.toml](.streamlit/config.toml): Cấu hình Streamlit.

## Cài đặt và chạy cục bộ (Windows 11 / Python 3.12)

Cài [SWI-Prolog](https://www.swi-prolog.org/Download.html) và thêm thư mục bin vào PATH. Đã kiểm tra với SWI-Prolog 10.1.13 trên Windows. Không cần thư viện cầu nối Python.

```powershell
swipl --version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\streamlit.exe run app.py
```

Mở trình duyệt tại `http://localhost:8501`.

## Triển khai

Python 3.12 và [packages.txt](packages.txt) (swi-prolog-nox). Khả năng chạy trên Linux từng được kiểm chứng trước khi áp dụng quy định chỉ sử dụng Windows. Phiên bản Prolog chưa được kiểm chứng trên Cloud thực tế.

[SmartPC Expert trên Streamlit Community Cloud](https://smartpc-expert.streamlit.app/) — cần tài khoản được cấp quyền xem. Repository này chứa mã nguồn và các tệp cần thiết để chạy ứng dụng.

## Bảo trì cơ sở tri thức (FR38)

Chỉ sửa mã Prolog đáng tin cậy trong `knowledge/` (UTF-8). Các tệp `device_rules.pl`, `specification_rules.pl`, `compatibility_rules.pl`, `budget_rules.pl` lưu tri thức từng nhóm. `schema.pl` lưu lược đồ và thông tin nguồn. Tách `catalog.pl` khỏi `reference_observations.pl`. JSON chỉ dùng truyền dữ liệu trong bộ nhớ. Bản gốc nằm tại `979968a:data/knowledge_base.json` trong Git. Nếu SWI-Prolog thiếu, quá thời gian hoặc xuất dữ liệu lỗi, ứng dụng xóa kết quả cũ và ngừng tư vấn. Không dùng tệp do người dùng tải lên làm mã Prolog.

Chỉnh sửa theo đúng schema và tập toán tử/vị từ được cho phép (`eq`, `ne`, `gt`, `gte`, `lt`, `lte`, `contains`; `max`, `or`, `union`; `COMP01–COMP14`; `BUD01–BUD06`). Ứng dụng tự nạp và xác thực lại dữ liệu khi chạy; mọi lỗi cấu trúc hoặc ngữ nghĩa đều được báo lỗi rõ ràng và chặn đề xuất không an toàn.

## Phát triển và kiểm thử cục bộ

Quy trình duy nhất: giao nhiệm vụ → triển khai → kiểm thử → review độc lập → nghiệm thu. Sau nghiệm thu từng giai đoạn, commit và push các thay đổi runtime đã kiểm tra theo ủy quyền thường trực của chủ dự án. Bản phát triển cục bộ sử dụng AGENTS.md và bốn tài liệu trong docs/; các tệp này không thuộc bản công bố runtime-only. Cơ chế quản trị cũ không còn hoạt động; chỉ giữ một bản sao phục hồi cục bộ.

Các lệnh chạy trực tiếp trên Windows từ thư mục dự án (khi có bộ kiểm thử cục bộ):

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
swipl -q -f none --on-error=halt -s tests/backward_tests.pl -g run_tests -t halt
.\.venv\Scripts\python.exe tests/migration_parity.py
python tests/browser_exploratory.py
git diff --check
```

Bộ kiểm thử trình duyệt dùng Python trên Windows đã có Playwright và Chrome; ứng dụng chạy trong .venv. Tuân thủ quy trình trong AGENTS.md; tiến độ và quyết định nghiệm thu nằm trong docs/ROADMAP.md. Không force-add tài liệu, kiểm thử, kết quả kiểm thử hoặc bản sao phục hồi vào Git. Không sử dụng Docker, WSL, container hoặc máy ảo.
