# SmartPC Expert

Hệ chuyên gia học thuật tư vấn chọn **Laptop** hoặc **PC để bàn** (tiếng Việt) xây dựng trên **Python 3.12**, **Streamlit**, cơ sở tri thức **JSON**, suy diễn tiến theo luật (forward chaining), 14 vị từ kiểm tra tương thích mô hình hóa (`COMP01–COMP14`) và tìm kiếm quay lui cắt tỉa theo ràng buộc.

> **Cảnh báo dữ liệu học thuật**: Toàn bộ sản phẩm, phân cấp hiệu năng (`tier`), thuộc tính vật lý và giá trong danh mục đề xuất đều là dữ liệu tổng hợp minh họa (`synthetic_demo`), không phải báo giá thị trường thực tế hay chứng nhận tương thích phần cứng. Các quan sát tham chiếu thị trường (`REF-*`) không bao giờ xuất hiện trong kết quả đề xuất.

## Cấu trúc dự án

- [app.py](app.py): Giao diện Streamlit tiếng Việt (một trang, chống hiển thị kết quả cũ khi đổi đầu vào).
- [smartpc/](smartpc/__init__.py):
  - [models.py](smartpc/models.py): Dataclasses và enums miền nghiệp vụ.
  - [knowledge.py](smartpc/knowledge.py): Nạp và xác thực cấu trúc/ngữ nghĩa JSON (`load_knowledge`, `validate_knowledge`).
  - [inference.py](smartpc/inference.py): Bộ suy diễn tiến tất định theo giai đoạn (`MAX` / `OR` / `UNION`, cô lập `TYPE04`).
  - [compatibility.py](smartpc/compatibility.py): 14 vị từ tương thích `COMP01–COMP14` theo allowlist.
  - [recommendation.py](smartpc/recommendation.py): Lọc/xếp hạng laptop và tìm kiếm PC quay lui + cắt tỉa cận dưới (`BUD01–BUD06`).
  - [explanation.py](smartpc/explanation.py): Sinh giải thích thực tế từ vết luật và kết quả kiểm tra tương thích.
  - [service.py](smartpc/service.py): Xác thực đầu vào và điều phối quy trình tư vấn (`consult`).
- [data/knowledge_base.json](data/knowledge_base.json): Cơ sở tri thức runtime (bản sao nguyên vẹn từ [handoff/knowledge_base.json](handoff/knowledge_base.json) — 35 luật, 38 bản ghi tổng hợp, 16 quan sát tham chiếu).
- [tests/](tests/test_service.py): Bộ kiểm thử đơn vị, tích hợp, đối chiếu vét cạn 11.520 tổ hợp PC (`test_recommendation.py`), UI `AppTest` (`test_app.py`) và kiểm thử harness ([test_harness.py](tests/test_harness.py)).

## Cài đặt và chạy cục bộ (Windows 11 / Python 3.12)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\streamlit.exe run app.py
```

Mở trình duyệt tại `http://localhost:8501`.

## Chạy kiểm thử

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Chạy kiểm thử theo từng mô-đun:

```powershell
.\.venv\Scripts\python.exe -m unittest -v tests/test_knowledge.py tests/test_inference.py tests/test_compatibility.py tests/test_recommendation.py tests/test_service.py tests/test_app.py
```

## Bảo trì cơ sở tri thức (FR38)

Chỉnh sửa trực tiếp [data/knowledge_base.json](data/knowledge_base.json) theo đúng schema và tập toán tử/vị từ được cho phép (`eq`, `ne`, `gt`, `gte`, `lt`, `lte`, `contains`; `max`, `or`, `union`; `COMP01–COMP14`; `BUD01–BUD06`). Ứng dụng tự nạp và xác thực lại dữ liệu khi chạy; mọi lỗi cấu trúc hoặc ngữ nghĩa đều được báo lỗi rõ ràng và chặn đề xuất không an toàn.
