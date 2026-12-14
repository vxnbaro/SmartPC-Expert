:- encoding(utf8).

budget_rule("BUD01", "recommendation", 100,
    "total_within_budget", "reject",
    "Tổng chi phí, gồm ngoại vi và tản nhiệt nếu cần, không vượt ngân sách.", "P01/P04/P05; approved scope").

budget_rule("BUD02", "recommendation", 100,
    "approved_psu_and_requirements", "reject",
    "Nguồn phải được xác minh và đạt COMP07/08; không hạ ngưỡng an toàn.", "P01/P04/P05; approved scope").

budget_rule("BUD03", "recommendation", 50,
    "avoid_unneeded_discrete_gpu", "prune",
    "Nếu iGPU của CPU đang chọn đã đủ yêu cầu và không bắt buộc GPU rời, không thêm GPU rời không cần thiết.", "P01/P04/P05; approved scope").

budget_rule("BUD04", "recommendation", 50,
    "rank_adequate_by_cost", "rank",
    "Xếp hạng theo tổng giá tăng dần, sau đó điểm phù hợp giảm dần và ID ổn định.", "P01/P04/P05; approved scope").

budget_rule("BUD05", "recommendation", 100,
    "compatibility_before_ranking", "reject",
    "Chỉ xếp hạng phương án đạt tất cả ràng buộc bắt buộc.", "P01/P04/P05; approved scope").

budget_rule("BUD06", "recommendation", 50,
    "no_result", "report",
    "Nếu không tìm thấy phương án, thông báo rõ; không tự nới ràng buộc.", "P01/P04/P05; approved scope").
