# SmartPC Expert v1.0 — Hồ sơ bàn giao đồ án

Ngày lập: 2026-12-11. Phạm vi: hệ chuyên gia học thuật chạy cục bộ trên Windows 11 / Python 3.12, không phải dịch vụ thương mại. P09 được khách hàng chấp thuận chuyển sang P10 trong cuộc trò chuyện.

## Thành phần bàn giao

| Thành phần | Vị trí |
|---|---|
| 38 FR, 12 NFR, 18 BR, 9 use case | [SRS](../handoff/SRS.md) |
| Thiết kế phần mềm và thuật toán | [SDS](../handoff/SDS.md) |
| 24 tiêu chí nghiệm thu | [AC](../handoff/ACCEPTANCE_CRITERIA.md) |
| Baseline cơ sở tri thức | [JSON](../handoff/knowledge_base.json) |
| Cơ sở tri thức runtime | [JSON](../data/knowledge_base.json) |
| Giao diện | [app.py](../app.py) |
| Logic nghiệp vụ | [smartpc](../smartpc/__init__.py) |
| Môi trường | [requirements.txt](../requirements.txt) |
| Hướng dẫn | [README](../README.md), [User Guide](USER_GUIDE.md) |
| Kiểm thử | [Service tests](../tests/test_service.py), [UI tests](../tests/test_app.py) |
| Harness | [AGENTS](../AGENTS.md), [Architecture](harness-architecture.md) |

## Tóm tắt chuyên môn

Hệ chuyên gia dựa trên luật IF–THEN, lưu JSON, suy diễn tiến với Working Memory và MAX/OR/UNION. Chọn loại máy theo nhu cầu, suy diễn cấu hình tối thiểu, lọc và xếp hạng laptop; PC dùng backtracking và pruning cùng 14 vị từ tương thích. Loại cấu hình thiếu bằng chứng bắt buộc, không vượt ngân sách, xếp hạng giá thấp trước, sau đó mức vượt yêu cầu và ID. Kết quả có dấu vết luật, kiểm tra linh kiện và lý do lựa chọn.

Knowledge Base: 35 luật (5 TYPE, 10 SPEC, 14 COMP, 6 BUD), 38 bản ghi synthetic_demo; 16 quan sát REF tách biệt không dùng tư vấn. 11.520 tổ hợp PC thô của fixture, 1.488 tương thích theo mô hình kiểm chứng ban đầu. Các ngưỡng hiệu năng và giá là giả lập học thuật.

## Bằng chứng kiểm định trước bàn giao

| Bằng chứng | Kết quả |
|---|---|
| P08: receipt harness-1zh | 87 test PASS |
| Sửa lỗi P09 vòng 1: receipt harness-8o1 | 98 test PASS |
| Sửa lỗi P09 vòng 2: receipt harness-do6 | 104 test PASS / 44,102 s (thời gian unittest) |
| Guard và Hunt tại receipt harness-do6 | 0 phát hiện |
| P09 vòng 1 (độc lập) | 216 phiên / 680 phương án, 0 vi phạm các bất biến đã kiểm tra trên KB gốc; 4 nhóm lỗi khi bảo trì |
| P09 vòng 2 (độc lập) | 1.701 phiên / 1.835 phương án, 0 vi phạm các bất biến đã kiểm tra trên KB gốc; 3 nhóm lỗi khi bảo trì |
| P09 vòng 3 (độc lập) | 648 phiên / 1.982 phương án, 0 vi phạm các bất biến đã kiểm tra; không phát hiện lỗi mới trong phạm vi đó |
| Độ trễ 648 phiên P09 vòng 3 | Median 2,407 ms, max 261,586 ms; chỉ hàm consult |
| UI độc lập cuối | 4 tình huống AppTest PASS (dự phòng vượt ngân sách, sửa dự phòng, đổi loại máy, không có kết quả) |
| HTTP smoke P09 cuối | Health ok, trang chủ 200, khởi chạy/kiểm tra 2,617 s |

Fingerprint P09: 8a4acf937cf2c45f. SHA-256 JSON gốc và runtime: 6e77bce9855ffc4f5eacfd250fcc1c9f13f7e9e79f7ea4cec4aaeba85bd5287c. Biên nhận cục bộ nằm ở .harness/evidence (được Git ignore); không coi biên nhận lịch sử là biên nhận cho các sửa đổi tiếp theo.

## Kết quả khắc phục độc lập

| Lỗi | Nội dung | Trạng thái |
|---|---|---|
| BUG-001 | Thiếu vị từ tương thích | Đã xác nhận sửa |
| BUG-002 | value_from sai kiểu | Đã xác nhận sửa |
| BUG-003 | Ghi đè lựa chọn thiết bị | Đã xác nhận sửa |
| BUG-004 | JSON sai kiểu gây crash | Đã xác nhận sửa |
| BUG-005 | Thiếu luật nghiệp vụ bắt buộc | Đã xác nhận sửa |
| BUG-006 | Trùng tên dữ kiện đầu vào/suy diễn | Đã xác nhận sửa |
| BUG-007 | Điều kiện không đơn điệu | Đã xác nhận sửa |

## Giới hạn và sử dụng

Ứng dụng là bản demo học thuật. Không phải catalog 110 sản phẩm thật; không chứng nhận tương thích phần cứng thực tế. Chưa có kiểm thử trực quan bằng Playwright; đã có AppTest và HTTP smoke. Hiệu năng đo riêng miền nghiệp vụ, không phải độ trễ trình duyệt. Không tuyên bố phần mềm tuyệt đối không còn lỗi. Không cần tài khoản, máy chủ DB, AI API hoặc triển khai cloud. Không có màn hình quản trị hay lắp PC thủ công theo phạm vi đã duyệt.

## Bàn giao và bảo trì

Chạy theo [hướng dẫn sử dụng](USER_GUIDE.md). Khi chuyển sang máy khác, cài lại môi trường ảo từ requirements.txt, không sao chép .venv. Giữ nguyên các thành phần Harness và sử dụng Beads khi tiếp tục sửa. Checkpoint Git cục bộ cần thực hiện bằng hook hiện có; không push hoặc bypass hook. Trạng thái commit thực tế được xác nhận bằng git status và git log.
