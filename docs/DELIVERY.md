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
| BUG-008 | Cắt cụt phần thập phân của tiền | Đã xác nhận sửa |
| BUG-009 | Ký pháp khoa học bị diễn giải sai | Đã xác nhận sửa |
| BUG-010 | Ô ngân sách trống tự phục hồi | Đã xác nhận sửa |
| BUG-011 | Kết quả cũ với số ngoài phạm vi; dự phòng bị ép kiểu | Đã xác nhận sửa |
| BUG-012 | Telemetry Streamlit | Đã xác nhận sửa |
| BUG-013 | Chuỗi 4400 chữ số gây ngoại lệ | Đã xác nhận sửa |
| BUG-014 | Biến thể số không có dấu âm được chấp nhận | Đã xác nhận sửa |
| BUG-015 | Kết quả cũ vẫn hiện khi đang chỉnh ô tiền chưa gửi | Đã xác nhận sửa trên Chrome |
| BUG-016 | Nhấn đúp làm mất yêu cầu tư vấn | Đã xác nhận sửa trên Chrome |
| BUG-017 | KB sai UTF-8 hoặc số JSON quá lớn gây ngoại lệ | Đã xác nhận sửa trên Chrome |
| BUG-018 | Thay KB nhưng giữ kết quả cũ trong cùng phiên | Đã xác nhận sửa trên Chrome |
| BUG-019 | Giá và thông số metric bị cắt ở viewport 1000px | Đã sửa CSS và xác nhận trên Chrome |

## Kiểm thử khám phá trình duyệt mở rộng

Bead `harness-7cy`, baseline Git `faba852` cùng các sửa lỗi đã được kiểm định bởi receipt `harness-53e` (109 test PASS). Khám phá ban đầu: 11/15 kịch bản đạt; nhấn đúp thất bại 3/3 lần trong thử nghiệm tái hiện riêng; AppTest độc lập xác nhận KB thay đổi vẫn giữ giá cũ. Sau sửa, [script kiểm thử browser](../tests/browser_exploratory.py) chạy trên Google Chrome thật qua Playwright với 18/18 kịch bản PASS. Không cài dependencies mới; server và tệp KB lỗi được cách ly, tiến trình kiểm thử đã dừng. Cơ sở tri thức gốc giữ nguyên.

| Nhóm | Kịch bản đạt ở lần chạy cuối |
|---|---|
| E01–E03 | Nhập chưa hoàn tất, thay đổi nhiều trường và nhấn đúp, refresh |
| E04–E06 | Hai phiên độc lập; cộng giá từ bảng linh kiện đối chiếu tổng và ngân sách dư, kiểm tra trace; ranh giới giá 7.499.999/7.500.000 VND |
| E07–E09 | Bàn phím, chạm trên viewport giả lập 390px không tràn hoặc cắt metric, WebSocket đóng và tự kết nối lại sau khởi động lại server |
| E10–E15 | Thiếu tệp, JSON cắt dở, sai UTF-8, JSON lồng sâu, số JSON 4400 chữ số, đường dẫn là thư mục; từ chối an toàn và phục hồi khi khôi phục bản sao |
| E16–E18 | KB đổi giá trong cùng phiên, nhấn gửi trực tiếp khi ô tiền đang được chỉnh, điều hướng Tab/Enter (12 bước Tab) |

Đối chiếu E05: ngân sách 26.000.000 VND, dự phòng 3.500.000 VND; tổng ba phương án PC 8.150.000, 8.350.000 và 8.400.000 VND; tổng từ các dòng linh kiện và số dư khớp bảng so sánh; trace TYPE01/TYPE05/SPEC01. E16 chỉ đổi giá bản sao từ 7.500.000 lên 8.000.000 VND; kết quả cũ biến mất khi rerun và giá mới xuất hiện sau khi tư vấn lại.

Khắc phục bằng trạng thái yêu cầu tư vấn bền qua rerun, `form_submit_button` (thay selector AppTest tương ứng, không bỏ assertion), ẩn vùng kết quả khi ô tiền đang được focus, ghi ngân sách đã gửi, vô hiệu hóa kết quả khi KB thay đổi hoặc lỗi, xử lý lỗi đọc/giải mã/parse có kiểm soát. Evidence cục bộ: `.harness/state/browser-audit-before.json`, `.harness/state/browser-audit-results.json`, `.harness/state/browser-audit-server.log`. Script là kiểm thử tùy chọn, dùng Python hệ thống có Playwright và Chrome, không thuộc unittest discovery. Các phép kiểm tra dùng giá demo và yêu cầu đã duyệt, không dùng làm tư vấn mua thực tế.

Hai bài hồi quy mới bổ sung vào unittest; 11 AppTest và 25 test knowledge đã chạy đạt riêng. Biên nhận đầy đủ cuối kỳ của nhiệm vụ này: `.harness/evidence/harness-7cy.json` (kết quả, số test, fingerprint và phạm vi xác minh đọc từ biên nhận; không dùng kết quả lịch sử thay thế).

## Kiểm định độ tin cậy của bộ kiểm thử sau reviewer

Bead `harness-5cr`, baseline fingerprint `0241d523291cc9d1`. Reviewer xác nhận E02/E04 có thể PASS giả vì danh sách metric rỗng; E08 chỉ thu thập clipping; E09 chỉ kiểm tra heading và có thể nhầm kết quả cũ. Bằng chứng 18/18 trước đây là lịch sử, không thay thế các assertion mới. Cùng bộ test hiện kiểm tra caption ngân sách chính xác, danh sách phương án không rỗng khi fixture khả thi, số dư, ID và bảng so sánh, tổng linh kiện, giải thích chi phí; đợi vùng kết quả dựng xong. Phân biệt socket mới với socket đã đóng, phục hồi tự động với refresh thủ công. Kiểm tra Range của văn bản và vùng clipping, không chỉ scrollWidth của phần tử cha. Chạy chọn lọc ghi evidence riêng và không thể PASS khi chọn sai ID hoặc không chạy ca nào.

M01 phát hiện 5/5 biến thể cố tình sai trên DOM cách ly: mất thẻ, caption cũ, số dư sai, bảng so sánh sai, clipping. M02 phát hiện 3/3 bản sao mã nguồn ứng dụng cố tình sai: mất thẻ, caption cũ, CSS cắt metric. Đây là negative controls có chủ đích, không phải tám lỗi sản phẩm mới; bản sao mã nguồn và KB được chạy trên server tạm, không thay đổi sản phẩm gốc.

BUG-019: tại 1000px, giá 17.100.000 VND cần 232px nhưng vùng chỉ 190px, dòng VRAM cần 366px nhưng vùng chỉ 198px. CSS vùng kết quả cho phép xuống dòng; 6 viewport 320/390/640/768/1000/1280px đều không cắt metric sau sửa. Zoom Chrome 200% trong profile tạm được xác nhận bằng DPR 1 -> 2, innerWidth 1280 -> 640, 22 metric không cắt; không thay đổi profile người dùng.

| Kịch bản mới | Bằng chứng |
|---|---|
| E19 | Ba phiên: 26 triệu nhiều mục đích (office, programming, video_3d), PC văn phòng 5 triệu, auto high mobility 1 triệu không có phương án. Chuyển Laptop/PC/Auto ở phiên đầu, kiểm tra trace và giải thích khớp; hai phiên còn lại độc lập. Laptop 22.900.000/24.900.000 VND; PC 17.100.000/17.450.000/17.500.000 VND. |
| E20 | Ngân sách 12 triệu: reserve 7.350.000 vừa đủ PC 12 triệu, 7.350.001 hoặc 12 triệu thì không có PC; giá Laptop không đổi. |
| E21 | Đảo thứ tự và đặt giá bằng nhau trên bản sao KB hợp lệ; L04/L05 cùng 4 điểm, L03 3 điểm, đúng thứ tự ID khi đồng hạng theo BR14. |
| E22 | Back/Forward, phiên mới khi quay lại, tư vấn lại 21 triệu đúng ngân sách. |
| E23/E24 | Resize trong khi có kết quả; zoom Chrome thật 200%; giữ số liệu và không cắt metric. |
| E25 | Chặn đúng một gói submit WebSocket trước khi chuyển đến server; kết nối socket mới tự động, phải gửi lại yêu cầu đã bị mất, kết quả mới đúng 22 triệu. Không tuyên bố tự động phát lại yêu cầu. |
| E26 | Chọn Laptop bằng ArrowDown/Home/Enter, gửi bằng Enter, mở/đóng trace và Shift+Tab. |

Các oracle dùng đặc tả BR03–BR16, AC06/14–20 và giá fixture, kiểm tra trực tiếp DOM; không gọi hàm tư vấn để tạo kỳ vọng. Evidence tổng hợp ở `.harness/state/browser-audit-results.json`, ảnh zoom ở `.harness/state/browser-audit-zoom200.png`; các lần chạy trước và phát hiện lỗi test lưu dưới `browser-audit-review-*.json`. Bộ test browser chạy bằng `python tests/browser_exploratory.py`, không đưa Playwright vào dependencies sản phẩm. Biên nhận Harness của nhiệm vụ: `.harness/evidence/harness-5cr.json`.

Lượt chạy đầy đủ cuối cùng: exit code 0, `SUMMARY 28 28` (26 kịch bản E01–E26 và 2 nhóm negative controls M01–M02). Lượt trước 27/28 vì E18 đọc metric trước khi UI dựng xong; đã bổ sung chờ thành phần trace cuối vùng kết quả, không giảm assertion. Kết luận GO cho phạm vi đồ án đã kiểm thử, chờ phê duyệt checkpoint Git; không stage/commit/tạo remote/push.

## Giới hạn và sử dụng

Ứng dụng là bản demo học thuật. Không phải catalog 110 sản phẩm thật; không chứng nhận tương thích phần cứng thực tế. Đã có AppTest, HTTP smoke và Playwright trên Chrome. Chưa kiểm tra Firefox/WebKit, thiết bị cảm ứng vật lý, screen reader/WCAG toàn diện, tải đồng thời quy mô lớn, mạng WAN hoặc thay đổi quyền ACL thật (đã kiểm tra đường dẫn không đọc được là thư mục). Đã kiểm thử restart và mất gói submit WebSocket cục bộ, không đại diện mọi tình huống mạng hay việc server đã nhận yêu cầu nhưng chưa trả kết quả. Hiệu năng đo riêng miền nghiệp vụ, không phải độ trễ trình duyệt. Không tuyên bố phần mềm tuyệt đối không còn lỗi. Không cần tài khoản, máy chủ DB, AI API hoặc triển khai cloud. Không có màn hình quản trị hay lắp PC thủ công theo phạm vi đã duyệt.

## Bàn giao và bảo trì

Chạy theo [hướng dẫn sử dụng](USER_GUIDE.md). Khi chuyển sang máy khác, cài lại môi trường ảo từ requirements.txt, không sao chép .venv. Giữ nguyên các thành phần Harness và sử dụng Beads khi tiếp tục sửa. Checkpoint Git cục bộ cần thực hiện bằng hook hiện có; không push hoặc bypass hook. Trạng thái commit thực tế được xác nhận bằng git status và git log.
