from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from smartpc.models import (
    DerivedRequirements,
    DeviceRecommendations,
    InferenceStep,
    KnowledgeBase,
    PredicateStatus,
    Recommendation,
)


def format_vnd(amount: int) -> str:
    return f"{amount:,}".replace(",", ".") + " VND"


def build_data_disclaimer(knowledge: KnowledgeBase) -> str:
    policy_map = dict(knowledge.data_policy)
    demo_note = policy_map.get("demo", "")
    return (
        "Cảnh báo dữ liệu học thuật: Toàn bộ cấu hình, điểm phân cấp và giá hiển thị thuộc "
        "danh mục tổng hợp minh họa (synthetic_demo), không phải báo giá thị trường thực tế hay "
        "chứng nhận tương thích phần cứng của nhà sản xuất. Các quan sát tham chiếu thị trường "
        "(REF-*) bị loại hoàn toàn khỏi kết quả đề xuất."
        + (f" [{demo_note}]" if demo_note else "")
    )


def summarize_trace(trace: Sequence[InferenceStep]) -> tuple[dict[str, Any], ...]:
    rows: list[dict[str, Any]] = []
    for step in trace:
        rows.append(
            {
                "rule_id": step.rule_id,
                "stage": step.stage,
                "priority": step.priority,
                "explanation": step.explanation,
                "matched_facts": dict(step.matched_facts),
                "proposed_conclusions": list(step.proposed_conclusions),
                "resulting_facts": dict(step.resulting_facts),
                "changed": step.changed,
            }
        )
    return tuple(rows)


def _format_requirements_summary(derived: DerivedRequirements) -> str:
    parts = [
        f"CPU tier >= {derived.min_cpu_tier}",
        f"GPU tier >= {derived.min_gpu_tier}",
        f"RAM >= {derived.min_ram_gb} GB",
        f"SSD >= {derived.min_ssd_gb} GB",
    ]
    if derived.requires_dedicated_gpu:
        parts.append("yêu cầu GPU rời")
    if derived.min_vram_gb > 0:
        parts.append(f"VRAM >= {derived.min_vram_gb} GB")
    return ", ".join(parts)


def explain_recommendation(
    rec: Recommendation,
    derived: DerivedRequirements,
    trace: Sequence[InferenceStep],
    budget_vnd: int,
) -> tuple[str, ...]:
    reasons: list[str] = []
    activated_ids = tuple(step.rule_id for step in trace)
    if activated_ids:
        reasons.append(f"Luật suy diễn đã kích hoạt: {', '.join(activated_ids)}.")
    if rec.applied_budget_rules:
        reasons.append(f"Luật ngân sách/xếp hạng áp dụng: {', '.join(rec.applied_budget_rules)}.")

    if rec.device_type == "laptop" and rec.laptop is not None:
        lap = rec.laptop
        gpu_desc = f"GPU rời (VRAM {lap.vram_gb} GB)" if lap.dedicated_gpu else "Đồ họa tích hợp"
        reasons.append(
            f"Đáp ứng đủ yêu cầu suy diễn ({_format_requirements_summary(derived)}): "
            f"CPU tier {lap.cpu_tier}, GPU tier {lap.gpu_tier}, RAM {lap.ram_gb} GB, "
            f"SSD {lap.ssd_gb} GB, {gpu_desc}."
        )
        reasons.append(
            f"Chi phí: {format_vnd(rec.total_price_vnd)} / ngân sách {format_vnd(budget_vnd)} "
            f"(còn dư {format_vnd(rec.remaining_budget_vnd)})."
        )
    elif rec.device_type == "desktop" and rec.desktop_build is not None:
        build = rec.desktop_build
        if build.gpu is not None:
            gpu_desc = f"GPU rời {build.gpu.name} (tier {build.gpu.gpu_tier}, VRAM {build.gpu.vram_gb} GB)"
        else:
            gpu_desc = f"iGPU tích hợp trên {build.cpu.name} (tier {build.cpu.igpu_tier})"
        reasons.append(
            f"Đáp ứng đủ yêu cầu suy diễn ({_format_requirements_summary(derived)}): "
            f"CPU {build.cpu.name} (tier {build.cpu.cpu_tier}, kèm tản nhiệt đã tính trong giá CPU), "
            f"{gpu_desc}, RAM {build.ram.capacity_gb} GB, SSD {build.ssd.capacity_gb} GB."
        )
        if rec.compatibility is not None:
            passed = sum(1 for c in rec.compatibility.checks if c.status == PredicateStatus.PASS)
            not_app = [
                c.rule_id
                for c in rec.compatibility.checks
                if c.status == PredicateStatus.NOT_APPLICABLE
            ]
            if not_app:
                reasons.append(
                    f"Kiểm tra tương thích mô hình hóa: {passed} quy tắc đạt, "
                    f"{len(not_app)} quy tắc không áp dụng ({', '.join(not_app)} do dùng iGPU)."
                )
            else:
                reasons.append(
                    f"Kiểm tra tương thích mô hình hóa: đạt toàn bộ {passed}/{len(rec.compatibility.checks)} quy tắc COMP."
                )
        if rec.peripheral_reserve_vnd > 0:
            reasons.append(
                f"Chi phí linh kiện {format_vnd(rec.parts_price_vnd)} + dự phòng ngoại vi "
                f"{format_vnd(rec.peripheral_reserve_vnd)} = {format_vnd(rec.total_price_vnd)} "
                f"(còn dư {format_vnd(rec.remaining_budget_vnd)})."
            )
        else:
            reasons.append(
                f"Chi phí linh kiện {format_vnd(rec.parts_price_vnd)} (dự phòng ngoại vi 0 VND) = "
                f"{format_vnd(rec.total_price_vnd)} (còn dư {format_vnd(rec.remaining_budget_vnd)})."
            )

    if rec.exceeded_specs:
        reasons.append(
            f"Điểm vượt ngưỡng yêu cầu ({rec.fit_score}): {', '.join(rec.exceeded_specs)}."
        )
    else:
        reasons.append("Điểm vượt ngưỡng yêu cầu: 0 (đạt đúng ngưỡng tối thiểu theo chi phí thấp nhất).")

    reasons.append(f"Nguồn dữ liệu: {rec.data_status} (dữ liệu tổng hợp minh họa, không phải báo giá thị trường).")
    return tuple(reasons)


def explain_no_result(
    device_result: DeviceRecommendations,
    derived: DerivedRequirements,
    budget_vnd: int,
    peripheral_reserve_vnd: int,
) -> str:
    diag = device_result.diagnostics
    label = "Laptop" if device_result.device_type == "laptop" else "PC để bàn"
    req_text = _format_requirements_summary(derived)

    if device_result.device_type == "desktop":
        available_parts = budget_vnd - peripheral_reserve_vnd
        if available_parts <= 0:
            return (
                f"Không tìm thấy cấu hình {label} phù hợp (BUD06). Ngân sách cho linh kiện sau khi trừ "
                f"dự phòng ngoại vi ({format_vnd(peripheral_reserve_vnd)}) là {format_vnd(available_parts)}, "
                f"không đủ để mua bộ linh kiện tối thiểu. Hệ thống không tự nới lỏng yêu cầu ({req_text})."
            )
        if diag.cheapest_compatible_spec_price_vnd is not None:
            min_total = diag.cheapest_compatible_spec_price_vnd + peripheral_reserve_vnd
            return (
                f"Không tìm thấy cấu hình {label} phù hợp trong ngân sách {format_vnd(budget_vnd)} (BUD06). "
                f"Cấu hình tương thích rẻ nhất đáp ứng ({req_text}) có giá linh kiện "
                f"{format_vnd(diag.cheapest_compatible_spec_price_vnd)} + dự phòng ngoại vi "
                f"{format_vnd(peripheral_reserve_vnd)} = {format_vnd(min_total)} "
                f"(vượt ngân sách {format_vnd(min_total - budget_vnd)}). Hệ thống không tự nới lỏng ràng buộc."
            )
        if diag.psu_unapproved_rejected > 0 and diag.evaluated_candidates == 0 and diag.compatibility_rejected == 0:
            return (
                f"Không tìm thấy cấu hình {label} phù hợp (BUD06). Không có bộ nguồn đạt xác minh "
                f"an toàn (BUD02) hoặc thiếu linh kiện đáp ứng ({req_text})."
            )
        return (
            f"Không tìm thấy cấu hình {label} hợp lệ nào trong danh mục hiện tại đáp ứng đầy đủ "
            f"({req_text}) và toàn bộ ràng buộc tương thích COMP01-COMP14 (BUD06). "
            f"Hệ thống không tự nới lỏng ràng buộc."
        )

    if diag.cheapest_compatible_spec_price_vnd is not None:
        min_price = diag.cheapest_compatible_spec_price_vnd
        return (
            f"Không tìm thấy {label} phù hợp trong ngân sách {format_vnd(budget_vnd)} (BUD06). "
            f"Mẫu {label} rẻ nhất đáp ứng ({req_text}) có giá {format_vnd(min_price)} "
            f"(vượt ngân sách {format_vnd(min_price - budget_vnd)}). Hệ thống không tự nới lỏng ràng buộc."
        )
    return (
        f"Không tìm thấy {label} nào trong danh mục tổng hợp đáp ứng đầy đủ yêu cầu ({req_text}) (BUD06). "
        f"Hệ thống không tự nới lỏng ràng buộc."
    )
