from __future__ import annotations

from dataclasses import replace
from typing import Any

from smartpc.explanation import (
    build_data_disclaimer,
    explain_no_result,
    explain_recommendation,
    format_vnd,
)
from smartpc.inference import infer
from smartpc.models import (
    ConsultationResult,
    DeviceRecommendations,
    KnowledgeBase,
    KnowledgeSchema,
    UserRequirements,
)
from smartpc.recommendation import recommend_desktops, recommend_laptops


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_user_input(
    req: UserRequirements,
    schema: KnowledgeSchema,
) -> tuple[dict[str, Any] | None, tuple[str, ...]]:
    errors: list[str] = []

    if not _is_strict_int(req.budget_vnd) or req.budget_vnd <= 0:
        errors.append("Ngân sách phải là số nguyên dương (VND).")

    purposes_clean: list[str] = []
    if isinstance(req.purposes, (str, bytes)) or not isinstance(req.purposes, (list, tuple, set)):
        errors.append("Vui lòng chọn ít nhất một mục đích sử dụng hợp lệ.")
    else:
        seen_purposes: set[str] = set()
        purpose_error_added = False
        for item in req.purposes:
            if not isinstance(item, str) or item not in schema.purposes:
                errors.append(f"Mục đích sử dụng không được hỗ trợ: '{item}'.")
                purpose_error_added = True
                continue
            if item not in seen_purposes:
                seen_purposes.add(item)
                purposes_clean.append(item)
        if not purposes_clean and not purpose_error_added:
            errors.append("Cần chọn ít nhất một mục đích sử dụng.")

    if not isinstance(req.device_preference, str) or req.device_preference not in schema.device_preferences:
        errors.append(
            f"Loại thiết bị không hợp lệ: '{req.device_preference}'. "
            f"Giá trị hợp lệ: {', '.join(schema.device_preferences)}."
        )

    if not isinstance(req.mobility, str) or req.mobility not in schema.mobilities:
        errors.append(
            f"Mức độ di chuyển không hợp lệ: '{req.mobility}'. "
            f"Giá trị hợp lệ: {', '.join(schema.mobilities)}."
        )

    if not isinstance(req.workload, str) or req.workload not in schema.workloads:
        errors.append(
            f"Mức độ tải công việc không hợp lệ: '{req.workload}'. "
            f"Giá trị hợp lệ: {', '.join(schema.workloads)}."
        )

    if not isinstance(req.upgrade_priority, bool):
        errors.append("Ưu tiên nâng cấp phải là giá trị đúng/sai (boolean).")

    if not isinstance(req.has_peripherals, bool):
        errors.append("Trạng thái đã có ngoại vi phải là giá trị đúng/sai (boolean).")

    if req.peripheral_budget_vnd is not None:
        if not _is_strict_int(req.peripheral_budget_vnd) or req.peripheral_budget_vnd < 0:
            errors.append("Ngân sách dự phòng ngoại vi phải là số nguyên không âm (VND).")
        elif _is_strict_int(req.budget_vnd) and req.budget_vnd > 0 and req.peripheral_budget_vnd > req.budget_vnd:
            errors.append(
                f"Ngân sách dự phòng ngoại vi ({format_vnd(req.peripheral_budget_vnd)}) "
                f"không được lớn hơn tổng ngân sách ({format_vnd(req.budget_vnd)})."
            )

    if errors:
        return None, tuple(errors)

    facts: dict[str, Any] = {
        "budget_vnd": req.budget_vnd,
        "purposes": purposes_clean,
        "device_preference": req.device_preference,
        "mobility": req.mobility,
        "workload": req.workload,
        "upgrade_priority": req.upgrade_priority,
        "has_peripherals": req.has_peripherals,
    }
    if req.peripheral_budget_vnd is not None:
        facts["peripheral_budget_vnd"] = req.peripheral_budget_vnd
    return facts, ()


def consult(req: UserRequirements, knowledge: KnowledgeBase) -> ConsultationResult:
    disclaimer = build_data_disclaimer(knowledge)
    input_facts, input_errors = validate_user_input(req, knowledge.schema)
    if input_errors or input_facts is None:
        return ConsultationResult(
            ok=False,
            errors=input_errors,
            input_facts={},
            derived=None,
            inference_trace=(),
            device_results=(),
            data_disclaimer=disclaimer,
            effective_peripheral_reserve_vnd=0,
        )

    derived, trace = infer(input_facts, knowledge.rules, knowledge.schema)

    if not derived.recommended_device_types:
        return ConsultationResult(
            ok=False,
            errors=("Không xác định được loại thiết bị phù hợp từ tập luật suy diễn.",),
            input_facts=input_facts,
            derived=derived,
            inference_trace=trace,
            device_results=(),
            data_disclaimer=disclaimer,
            effective_peripheral_reserve_vnd=0,
        )

    if (
        derived.min_cpu_tier <= 0
        or derived.min_gpu_tier <= 0
        or derived.min_ram_gb <= 0
        or derived.min_ssd_gb <= 0
    ):
        return ConsultationResult(
            ok=False,
            errors=("Thiếu yêu cầu cấu hình tối thiểu (CPU/GPU/RAM/SSD) từ tập luật suy diễn.",),
            input_facts=input_facts,
            derived=derived,
            inference_trace=trace,
            device_results=(),
            data_disclaimer=disclaimer,
            effective_peripheral_reserve_vnd=0,
        )

    needs_reserve = derived.reserve_peripheral_budget or (
        "desktop" in derived.recommended_device_types and not req.has_peripherals
    )
    if needs_reserve and not derived.reserve_peripheral_budget:
        derived = replace(derived, reserve_peripheral_budget=True)

    effective_reserve = 0
    if needs_reserve:
        if req.peripheral_budget_vnd is None:
            return ConsultationResult(
                ok=False,
                errors=(
                    "PC để bàn được xem xét nhưng bạn chưa có ngoại vi. Vui lòng nhập rõ "
                    "ngân sách dự phòng ngoại vi (số nguyên không âm <= tổng ngân sách; "
                    "nhập 0 nếu xác nhận không phát sinh thêm chi phí ngoại vi).",
                ),
                input_facts=input_facts,
                derived=derived,
                inference_trace=trace,
                device_results=(),
                data_disclaimer=disclaimer,
                effective_peripheral_reserve_vnd=0,
            )
        effective_reserve = int(req.peripheral_budget_vnd)

    budget_vnd = int(req.budget_vnd)
    device_results: list[DeviceRecommendations] = []

    for device_type in derived.recommended_device_types:
        if device_type == "laptop":
            raw_res = recommend_laptops(
                catalog=knowledge.demo_catalog,
                derived=derived,
                budget_vnd=budget_vnd,
                rules=knowledge.rules,
            )
            reserve_for_device = 0
        elif device_type == "desktop":
            raw_res = recommend_desktops(
                catalog=knowledge.demo_catalog,
                derived=derived,
                budget_vnd=budget_vnd,
                peripheral_reserve_vnd=effective_reserve,
                rules=knowledge.rules,
            )
            reserve_for_device = effective_reserve
        else:
            continue

        enriched_items = tuple(
            replace(
                rec,
                reasons=explain_recommendation(rec, derived, trace, budget_vnd),
            )
            for rec in raw_res.items
        )
        no_result_reason = (
            explain_no_result(raw_res, derived, budget_vnd, reserve_for_device)
            if not enriched_items
            else None
        )
        device_results.append(
            replace(
                raw_res,
                items=enriched_items,
                no_result_reason=no_result_reason,
            )
        )

    return ConsultationResult(
        ok=True,
        errors=(),
        input_facts=input_facts,
        derived=derived,
        inference_trace=trace,
        device_results=tuple(device_results),
        data_disclaimer=disclaimer,
        effective_peripheral_reserve_vnd=effective_reserve,
    )
