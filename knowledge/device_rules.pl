:- encoding(utf8).

device_rule("TYPE01", "device_selection", 90,
    [test("device_preference", "ne", "auto")],
    [derive("recommended_device_types", "union", from("device_preference"))],
    "Tôn trọng loại máy người dùng đã chọn.", "P02/P04/P05; educational heuristic").

device_rule("TYPE02", "device_selection", 70,
    [test("device_preference", "eq", "auto"), test("mobility", "eq", "high")],
    [derive("recommended_device_types", "union", literal(["laptop"]))],
    "Thường xuyên di chuyển: ưu tiên laptop.", "P02/P04/P05; educational heuristic").

device_rule("TYPE03", "device_selection", 70,
    [test("device_preference", "eq", "auto"), test("mobility", "eq", "low"), test("upgrade_priority", "eq", true)],
    [derive("recommended_device_types", "union", literal(["desktop"]))],
    "Ít di chuyển và ưu tiên nâng cấp: ưu tiên PC.", "P02/P04/P05; educational heuristic").

device_rule("TYPE04", "device_fallback", 10,
    [test("device_preference", "eq", "auto"), test("recommended_device_types", "eq", [])],
    [derive("recommended_device_types", "union", literal(["laptop", "desktop"]))],
    "Không có ưu tiên rõ: xem xét cả hai loại máy.", "P02/P04/P05; educational heuristic").

device_rule("TYPE05", "budget_preparation", 50,
    [test("recommended_device_types", "contains", "desktop"), test("has_peripherals", "eq", false)],
    [derive("reserve_peripheral_budget", "or", literal(true))],
    "Cần dự trù chi phí ngoại vi cho PC.", "P02/P04/P05; educational heuristic").
