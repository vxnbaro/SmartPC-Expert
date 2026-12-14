:- encoding(utf8).

specification_rule("SPEC01", "specification", 50,
    [test("purposes", "contains", "office")],
    [derive("min_cpu_tier", "max", literal(1)), derive("min_gpu_tier", "max", literal(1)), derive("min_ram_gb", "max", literal(8)), derive("min_ssd_gb", "max", literal(256))],
    "Học tập và văn phòng: cấu hình cơ bản.", "P02/P04/P05; educational heuristic").

specification_rule("SPEC02", "specification", 50,
    [test("purposes", "contains", "programming")],
    [derive("min_cpu_tier", "max", literal(2)), derive("min_gpu_tier", "max", literal(1)), derive("min_ram_gb", "max", literal(16)), derive("min_ssd_gb", "max", literal(512))],
    "Lập trình phổ thông: tối thiểu RAM 16 GB.", "P02/P04/P05; educational heuristic").

specification_rule("SPEC03", "specification", 50,
    [test("purposes", "contains", "programming"), test("workload", "eq", "heavy")],
    [derive("min_ram_gb", "max", literal(32))],
    "Lập trình tải nặng: RAM mục tiêu 32 GB.", "P02/P04/P05; educational heuristic").

specification_rule("SPEC04", "specification", 50,
    [test("purposes", "contains", "aaa_gaming")],
    [derive("min_cpu_tier", "max", literal(3)), derive("min_gpu_tier", "max", literal(3)), derive("min_ram_gb", "max", literal(16)), derive("requires_dedicated_gpu", "or", literal(true))],
    "Gaming AAA: CPU và GPU tier 3, GPU rời.", "P02/P04/P05; educational heuristic").

specification_rule("SPEC05", "specification", 50,
    [test("purposes", "contains", "aaa_gaming")],
    [derive("min_ssd_gb", "max", literal(1000))],
    "Gaming AAA: dung lượng lưu trữ mục tiêu 1 TB.", "P02/P04/P05; educational heuristic").

specification_rule("SPEC06", "specification", 50,
    [test("purposes", "contains", "design_2d")],
    [derive("min_cpu_tier", "max", literal(2)), derive("min_gpu_tier", "max", literal(1)), derive("min_ram_gb", "max", literal(16)), derive("min_ssd_gb", "max", literal(512))],
    "Đồ họa 2D: cấu hình phổ thông, RAM 16 GB.", "P02/P04/P05; educational heuristic").

specification_rule("SPEC07", "specification", 50,
    [test("purposes", "contains", "video_3d")],
    [derive("min_cpu_tier", "max", literal(3)), derive("min_gpu_tier", "max", literal(3)), derive("min_ram_gb", "max", literal(32)), derive("min_ssd_gb", "max", literal(1000)), derive("requires_dedicated_gpu", "or", literal(true))],
    "Dựng phim 4K/3D: CPU và GPU tier 3, RAM 32 GB.", "P02/P04/P05; educational heuristic").

specification_rule("SPEC08", "specification", 50,
    [test("purposes", "contains", "video_3d")],
    [derive("min_vram_gb", "max", literal(8))],
    "Dựng phim 4K/3D: VRAM mục tiêu từ 8 GB.", "P02/P04/P05; educational heuristic").

specification_rule("SPEC09", "specification", 50,
    [test("workload", "eq", "heavy")],
    [derive("min_ram_gb", "max", literal(32))],
    "Tác vụ nặng: RAM mục tiêu 32 GB.", "P02/P04/P05; educational heuristic").

specification_rule("SPEC10", "specification", 50,
    [test("purposes", "contains", "esports")],
    [derive("min_cpu_tier", "max", literal(2)), derive("min_gpu_tier", "max", literal(2)), derive("min_ram_gb", "max", literal(16)), derive("min_ssd_gb", "max", literal(512))],
    "eSports: CPU và GPU tier 2 trở lên.", "P02/P04/P05; educational heuristic").
