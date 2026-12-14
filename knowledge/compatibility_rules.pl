:- encoding(utf8).

compatibility_rule("COMP01", "compatibility", 100,
    "cpu_board_socket", "reject", "not_verified",
    "CPU và mainboard cùng socket.", "P02/P04; component manufacturer specifications required for real catalog").

compatibility_rule("COMP02", "compatibility", 100,
    "cpu_board_support_bios", "reject", "not_verified",
    "Cặp CPU-mainboard được xác nhận hỗ trợ; BIOS đáp ứng yêu cầu.", "P02/P04; component manufacturer specifications required for real catalog").

compatibility_rule("COMP03", "compatibility", 100,
    "ram_board_standard_form", "reject", "not_verified",
    "Chuẩn DDR và dạng RAM phù hợp mainboard.", "P02/P04; component manufacturer specifications required for real catalog").

compatibility_rule("COMP04", "compatibility", 100,
    "ram_slot_count", "reject", "not_verified",
    "Số thanh RAM không vượt số khe.", "P02/P04; component manufacturer specifications required for real catalog").

compatibility_rule("COMP05", "compatibility", 100,
    "ram_capacity_limit", "reject", "not_verified",
    "Dung lượng RAM không vượt giới hạn.", "P02/P04; component manufacturer specifications required for real catalog").

compatibility_rule("COMP06", "compatibility", 100,
    "gpu_pcie_slot", "reject", "not_verified",
    "GPU rời có khe PCIe phù hợp.", "P02/P04; component manufacturer specifications required for real catalog").

compatibility_rule("COMP07", "compatibility", 100,
    "psu_power", "reject", "not_verified",
    "Nguồn đáp ứng ngưỡng công suất đã khai báo.", "P02/P04; component manufacturer specifications required for real catalog").

compatibility_rule("COMP08", "compatibility", 100,
    "psu_connectors", "reject", "not_verified",
    "Nguồn có đủ đầu cấp điện cho mainboard, CPU, GPU và ổ lưu trữ.", "P02/P04; component manufacturer specifications required for real catalog").

compatibility_rule("COMP09", "compatibility", 100,
    "case_board_form", "reject", "not_verified",
    "Case hỗ trợ form factor mainboard.", "P02/P04; component manufacturer specifications required for real catalog").

compatibility_rule("COMP10", "compatibility", 100,
    "case_gpu_clearance", "reject", "not_verified",
    "GPU vừa chiều dài và số khe trong case.", "P02/P04; component manufacturer specifications required for real catalog").

compatibility_rule("COMP11", "compatibility", 100,
    "board_ssd_support", "reject", "not_verified",
    "Mainboard hỗ trợ giao thức và dạng SSD.", "P02/P04; component manufacturer specifications required for real catalog").

compatibility_rule("COMP12", "compatibility", 100,
    "graphics_display", "reject", "not_verified",
    "Có GPU rời xuất hình hoặc iGPU và cổng xuất hình phù hợp.", "P02/P04; component manufacturer specifications required for real catalog").

compatibility_rule("COMP13", "compatibility", 100,
    "case_psu_form", "reject", "not_verified",
    "Nguồn phù hợp chuẩn và kích thước case.", "P02/P04; component manufacturer specifications required for real catalog").

compatibility_rule("COMP14", "compatibility", 100,
    "cooler_compatibility", "reject", "not_verified",
    "Tản nhiệt đi kèm đúng socket, đủ khả năng và vừa case.", "P02/P04; component manufacturer specifications required for real catalog").
