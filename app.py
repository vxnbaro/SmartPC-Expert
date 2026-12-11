from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import streamlit as st

from smartpc.explanation import build_data_disclaimer, format_vnd, summarize_trace
from smartpc.knowledge import load_knowledge
from smartpc.models import (
    ConsultationResult,
    DeviceRecommendations,
    KnowledgeBase,
    KnowledgeValidationError,
    PredicateStatus,
    Recommendation,
    UserRequirements,
)
from smartpc.service import consult, parse_strict_vnd_input, validate_user_input

DEFAULT_KB_PATH = Path(__file__).resolve().parent / "data" / "knowledge_base.json"

PURPOSE_LABELS: dict[str, str] = {
    "office": "Học tập & Văn phòng (office)",
    "programming": "Lập trình (programming)",
    "esports": "Game eSports (esports)",
    "aaa_gaming": "Game AAA (aaa_gaming)",
    "design_2d": "Đồ họa 2D (design_2d)",
    "video_3d": "Dựng phim 4K / 3D (video_3d)",
}

DEVICE_LABELS: dict[str, str] = {
    "auto": "Tự động suy diễn (auto)",
    "laptop": "Laptop (laptop)",
    "desktop": "PC để bàn (desktop)",
}

MOBILITY_LABELS: dict[str, str] = {
    "low": "Thấp — chủ yếu cố định (low)",
    "medium": "Trung bình (medium)",
    "high": "Cao — thường xuyên mang theo (high)",
}

WORKLOAD_LABELS: dict[str, str] = {
    "light": "Nhẹ (light)",
    "medium": "Trung bình (medium)",
    "heavy": "Nặng (heavy)",
}

PREDICATE_STATUS_LABELS: dict[PredicateStatus, str] = {
    PredicateStatus.PASS: "Đạt",
    PredicateStatus.FAIL: "Không đạt",
    PredicateStatus.NOT_VERIFIED: "Chưa xác minh",
    PredicateStatus.NOT_APPLICABLE: "Không áp dụng",
    PredicateStatus.DEFERRED: "Trì hoãn",
}


def _resolve_kb_path() -> Path:
    override = os.environ.get("SMARTPC_KB_PATH", "").strip()
    if override:
        return Path(override)
    return DEFAULT_KB_PATH


def _request_consultation() -> None:
    st.session_state["consultation_requested"] = True


def _render_laptop_card(rec: Recommendation) -> None:
    assert rec.laptop is not None
    lap = rec.laptop
    with st.container(border=True):
        st.markdown(f"#### #{rec.rank} — {lap.name} (`{lap.id}`)")
        st.caption(
            f"Nguồn dữ liệu: `{rec.data_status}` — Dữ liệu tổng hợp học thuật, không phải báo giá thị trường."
        )
        c1, c2, c3 = st.columns(3)
        c1.metric("Tổng chi phí", format_vnd(rec.total_price_vnd))
        c2.metric("Ngân sách còn dư", format_vnd(rec.remaining_budget_vnd))
        c3.metric("Điểm vượt ngưỡng", str(rec.fit_score))

        spec_rows = [
            {"Thông số": "CPU tier (mô phỏng)", "Giá trị": str(lap.cpu_tier)},
            {"Thông số": "GPU tier (mô phỏng)", "Giá trị": str(lap.gpu_tier)},
            {"Thông số": "RAM", "Giá trị": f"{lap.ram_gb} GB"},
            {"Thông số": "SSD", "Giá trị": f"{lap.ssd_gb} GB"},
            {"Thông số": "GPU rời", "Giá trị": "Có" if lap.dedicated_gpu else "Không (đồ họa tích hợp)"},
            {"Thông số": "VRAM", "Giá trị": f"{lap.vram_gb} GB"},
        ]
        st.table(spec_rows)

        st.markdown("**Giải thích đề xuất:**")
        for reason in rec.reasons:
            st.markdown(f"- {reason}")


def _render_desktop_card(rec: Recommendation) -> None:
    assert rec.desktop_build is not None
    build = rec.desktop_build
    with st.container(border=True):
        st.markdown(f"#### #{rec.rank} — {rec.name}")
        st.caption(
            f"Mã cấu hình: `{rec.canonical_id}` | Nguồn dữ liệu: `{rec.data_status}` — "
            "Dữ liệu tổng hợp học thuật, tương thích mô hình hóa (không phải chứng nhận phần cứng)."
        )
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Giá linh kiện", format_vnd(rec.parts_price_vnd))
        c2.metric("Dự phòng ngoại vi", format_vnd(rec.peripheral_reserve_vnd))
        c3.metric("Tổng chi phí PC", format_vnd(rec.total_price_vnd))
        c4.metric("Ngân sách còn dư", format_vnd(rec.remaining_budget_vnd))

        gpu_name = build.gpu.name if build.gpu is not None else f"iGPU tích hợp ({build.cpu.name})"
        gpu_id = build.gpu.id if build.gpu is not None else "iGPU"
        gpu_spec = (
            f"Tier {build.gpu.gpu_tier}, VRAM {build.gpu.vram_gb} GB, {build.gpu.max_power_w} W, dài {build.gpu.length_mm} mm"
            if build.gpu is not None
            else f"iGPU tier {build.cpu.igpu_tier}, không cần GPU rời"
        )
        gpu_price = format_vnd(build.gpu.price_vnd) if build.gpu is not None else "Bao gồm trong CPU"

        part_rows = [
            {
                "Loại": "CPU (+ tản nhiệt đi kèm)",
                "Mã": build.cpu.id,
                "Tên": build.cpu.name,
                "Thông số chính": (
                    f"Socket {build.cpu.socket}, CPU tier {build.cpu.cpu_tier}, iGPU tier {build.cpu.igpu_tier}, "
                    f"{build.cpu.max_power_w} W; tản kèm {build.cpu.cooler_capacity_w} W / {build.cpu.cooler_height_mm} mm"
                ),
                "Giá": format_vnd(build.cpu.price_vnd),
            },
            {
                "Loại": "Mainboard",
                "Mã": build.motherboard.id,
                "Tên": build.motherboard.name,
                "Thông số chính": (
                    f"Socket {build.motherboard.socket}, {build.motherboard.ram_standard} {build.motherboard.ram_form}, "
                    f"{build.motherboard.form_factor}, {build.motherboard.ram_slots} khe RAM (tối đa {build.motherboard.max_ram_gb} GB)"
                ),
                "Giá": format_vnd(build.motherboard.price_vnd),
            },
            {
                "Loại": "RAM",
                "Mã": build.ram.id,
                "Tên": build.ram.name,
                "Thông số chính": f"{build.ram.capacity_gb} GB ({build.ram.modules} thanh), {build.ram.standard} {build.ram.form}",
                "Giá": format_vnd(build.ram.price_vnd),
            },
            {
                "Loại": "Đồ họa (GPU/iGPU)",
                "Mã": gpu_id,
                "Tên": gpu_name,
                "Thông số chính": gpu_spec,
                "Giá": gpu_price,
            },
            {
                "Loại": "SSD",
                "Mã": build.ssd.id,
                "Tên": build.ssd.name,
                "Thông số chính": f"{build.ssd.capacity_gb} GB, {build.ssd.interface} {build.ssd.form}",
                "Giá": format_vnd(build.ssd.price_vnd),
            },
            {
                "Loại": "Nguồn (PSU)",
                "Mã": build.psu.id,
                "Tên": build.psu.name,
                "Thông số chính": f"{build.psu.power_w} W, {build.psu.form_factor}, dài {build.psu.length_mm} mm",
                "Giá": format_vnd(build.psu.price_vnd),
            },
            {
                "Loại": "Vỏ máy (Case)",
                "Mã": build.case.id,
                "Tên": build.case.name,
                "Thông số chính": (
                    f"Main {', '.join(build.case.board_forms or ())}, GPU <= {build.case.max_gpu_length_mm} mm "
                    f"({build.case.gpu_slots} khe), tản <= {build.case.max_cooler_height_mm} mm"
                ),
                "Giá": format_vnd(build.case.price_vnd),
            },
        ]
        st.table(part_rows)

        st.markdown("**Giải thích đề xuất:**")
        for reason in rec.reasons:
            st.markdown(f"- {reason}")

        if rec.compatibility is not None:
            with st.expander(f"Chi tiết kiểm tra tương thích COMP01–COMP14 ({rec.canonical_id})"):
                comp_rows = [
                    {
                        "Mã luật": chk.rule_id,
                        "Tiêu chí": chk.predicate,
                        "Trạng thái": PREDICATE_STATUS_LABELS[chk.status],
                        "Chi tiết đánh giá": chk.reason,
                    }
                    for chk in rec.compatibility.checks
                ]
                st.table(comp_rows)


def _render_comparison_table(device_res: DeviceRecommendations) -> None:
    if len(device_res.items) < 2:
        return
    st.markdown("#### So sánh nhanh các phương án")
    rows: list[dict[str, str]] = []
    for rec in device_res.items:
        if rec.device_type == "laptop" and rec.laptop is not None:
            lap = rec.laptop
            rows.append(
                {
                    "Hạng": f"#{rec.rank}",
                    "Mã": rec.canonical_id,
                    "Tên": rec.name,
                    "CPU / GPU tier": f"{lap.cpu_tier} / {lap.gpu_tier}",
                    "RAM / SSD": f"{lap.ram_gb} GB / {lap.ssd_gb} GB",
                    "VRAM": f"{lap.vram_gb} GB",
                    "Tổng chi phí": format_vnd(rec.total_price_vnd),
                    "Còn dư": format_vnd(rec.remaining_budget_vnd),
                    "Điểm vượt ngưỡng": str(rec.fit_score),
                }
            )
        elif rec.device_type == "desktop" and rec.desktop_build is not None:
            build = rec.desktop_build
            gpu_tier = build.gpu.gpu_tier if build.gpu is not None else build.cpu.igpu_tier
            vram = build.gpu.vram_gb if build.gpu is not None else 0
            rows.append(
                {
                    "Hạng": f"#{rec.rank}",
                    "Mã": rec.canonical_id,
                    "Tên": rec.name,
                    "CPU / GPU tier": f"{build.cpu.cpu_tier} / {gpu_tier}",
                    "RAM / SSD": f"{build.ram.capacity_gb} GB / {build.ssd.capacity_gb} GB",
                    "VRAM": f"{vram} GB",
                    "Tổng chi phí": format_vnd(rec.total_price_vnd),
                    "Còn dư": format_vnd(rec.remaining_budget_vnd),
                    "Điểm vượt ngưỡng": str(rec.fit_score),
                }
            )
    st.table(rows)


def _format_trace_rows(trace: tuple[Any, ...]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for step in summarize_trace(trace):
        rows.append(
            {
                "Mã luật": str(step["rule_id"]),
                "Giai đoạn": str(step["stage"]),
                "Ưu tiên": str(step["priority"]),
                "Sự kiện khớp": str(step["matched_facts"]),
                "Kết luận đề xuất": str(step["proposed_conclusions"]),
                "Kết quả sau gộp": str(step["resulting_facts"]),
                "Giải thích": str(step["explanation"]),
            }
        )
    return rows


def _render_result(result: ConsultationResult) -> None:
    if not result.ok:
        for err in result.errors:
            st.error(err)
        if result.inference_trace:
            with st.expander("Vết suy diễn luật trước khi dừng xác thực"):
                st.table(_format_trace_rows(result.inference_trace))
        return

    assert result.derived is not None
    derived = result.derived
    st.subheader("Yêu cầu cấu hình suy diễn")
    device_names = [
        "Laptop" if d == "laptop" else "PC để bàn"
        for d in derived.recommended_device_types
    ]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Loại máy đề xuất", ", ".join(device_names))
    m2.metric("CPU / GPU tối thiểu", f"Tier {derived.min_cpu_tier} / Tier {derived.min_gpu_tier}")
    m3.metric("RAM / SSD tối thiểu", f"{derived.min_ram_gb} GB / {derived.min_ssd_gb} GB")
    gpu_req_text = (
        f"Bắt buộc (VRAM >= {derived.min_vram_gb} GB)"
        if derived.requires_dedicated_gpu and derived.min_vram_gb > 0
        else ("Bắt buộc" if derived.requires_dedicated_gpu else "Không bắt buộc")
    )
    m4.metric("GPU rời", gpu_req_text)

    if derived.reserve_peripheral_budget:
        st.info(
            f"Dự phòng ngoại vi áp dụng riêng cho PC để bàn: "
            f"{format_vnd(result.effective_peripheral_reserve_vnd)} (không trừ vào ngân sách laptop)."
        )

    for dev_res in result.device_results:
        title = "Đề xuất Laptop" if dev_res.device_type == "laptop" else "Đề xuất PC để bàn"
        st.subheader(title)
        if not dev_res.items:
            st.warning(dev_res.no_result_reason or "Không tìm thấy phương án phù hợp.")
            continue
        _render_comparison_table(dev_res)
        for rec in dev_res.items:
            if rec.device_type == "laptop":
                _render_laptop_card(rec)
            else:
                _render_desktop_card(rec)

    with st.expander("Vết suy diễn luật đã kích hoạt (Rule Trace)"):
        st.table(_format_trace_rows(result.inference_trace))


def main() -> None:
    st.set_page_config(page_title="SmartPC Expert", layout="wide")
    st.title("SmartPC Expert — Hệ chuyên gia tư vấn chọn Laptop / PC")

    kb_path = _resolve_kb_path()
    try:
        kb: KnowledgeBase = load_knowledge(kb_path)
    except KnowledgeValidationError as exc:
        st.session_state["last_result"] = None
        st.session_state["last_snapshot"] = None
        st.session_state["last_knowledge"] = None
        st.session_state["consultation_requested"] = False
        st.error("Lỗi nạp hoặc xác thực cơ sở tri thức JSON. Không thể đưa ra đề xuất an toàn.")
        for err in exc.errors:
            st.error(err)
        return

    st.html(
        "<style>"
        "section[data-testid='stMain']:has(.st-key-budget_vnd input:focus) .st-key-consultation_results,"
        "section[data-testid='stMain']:has(.st-key-peripheral_budget_vnd input:focus) .st-key-consultation_results"
        "{display:none !important}"
        ".st-key-consultation_results [data-testid='stMetricValue'],"
        ".st-key-consultation_results [data-testid='stMetricValue'] *"
        "{white-space:normal !important;overflow-wrap:anywhere;min-width:0;text-overflow:clip}"
        "</style>"
    )

    st.warning(
        "Lưu ý dữ liệu học thuật: Danh mục sản phẩm và giá trong ứng dụng là dữ liệu tổng hợp minh họa "
        "(synthetic_demo), không phải báo giá thị trường thực tế hay chứng nhận tương thích phần cứng. "
        "Các mục quan sát thị trường (REF-*) không bao giờ được dùng làm phương án đề xuất."
    )

    st.subheader("Nhập nhu cầu tư vấn")
    st.caption("Kết quả tạm ẩn khi chỉnh ô tiền. Nhấn Enter hoặc rời ô để áp dụng, rồi nhấn Tư vấn cấu hình.")
    col_left, col_right = st.columns(2)

    with col_left:
        budget_raw = st.text_input(
            "Ngân sách tối đa (VND)",
            value="15000000",
            placeholder="Nhập số nguyên dương, ví dụ: 15000000",
            key="budget_vnd",
        )
        purposes = st.multiselect(
            "Mục đích sử dụng (chọn ít nhất 1)",
            options=list(kb.schema.purposes),
            default=["office"],
            format_func=lambda key: PURPOSE_LABELS.get(key, key),
            key="purposes",
        )
        device_preference = st.selectbox(
            "Loại máy mong muốn",
            options=list(kb.schema.device_preferences),
            index=list(kb.schema.device_preferences).index("auto")
            if "auto" in kb.schema.device_preferences
            else 0,
            format_func=lambda key: DEVICE_LABELS.get(key, key),
            key="device_preference",
        )

    with col_right:
        mobility = st.selectbox(
            "Mức độ di chuyển",
            options=list(kb.schema.mobilities),
            index=list(kb.schema.mobilities).index("medium")
            if "medium" in kb.schema.mobilities
            else 0,
            format_func=lambda key: MOBILITY_LABELS.get(key, key),
            key="mobility",
        )
        workload = st.selectbox(
            "Mức độ tải công việc",
            options=list(kb.schema.workloads),
            index=list(kb.schema.workloads).index("medium")
            if "medium" in kb.schema.workloads
            else 0,
            format_func=lambda key: WORKLOAD_LABELS.get(key, key),
            key="workload",
        )
        upgrade_priority = st.checkbox(
            "Ưu tiên khả năng nâng cấp linh kiện về sau",
            value=False,
            key="upgrade_priority",
        )
        has_peripherals = st.checkbox(
            "Đã có sẵn ngoại vi (màn hình, bàn phím, chuột)",
            value=True,
            key="has_peripherals",
        )

    peripheral_raw: str | None = None
    if not has_peripherals and device_preference != "laptop":
        peripheral_raw = st.text_input(
            "Ngân sách dự phòng ngoại vi cho PC (VND)",
            value="",
            placeholder="Nhập số nguyên >= 0 (0 nếu xác nhận không phát sinh chi phí)",
            key="peripheral_budget_vnd",
        )

    current_snapshot: tuple[Any, ...] = (
        budget_raw,
        tuple(purposes),
        device_preference,
        mobility,
        workload,
        upgrade_priority,
        has_peripherals,
        peripheral_raw,
    )

    with st.form("consultation_submit", border=False):
        st.form_submit_button("Tư vấn cấu hình", type="primary", on_click=_request_consultation)
    if st.session_state.get("consultation_requested", False):
        budget_val, budget_err = parse_strict_vnd_input(
            budget_raw,
            field_label="Ngân sách tối đa",
            allow_blank=False,
            allow_zero=False,
        )
        peripheral_val: int | None = None
        peripheral_err: str | None = None
        if peripheral_raw is not None:
            peripheral_val, peripheral_err = parse_strict_vnd_input(
                peripheral_raw,
                field_label="Ngân sách dự phòng ngoại vi",
                allow_blank=True,
                allow_zero=True,
            )

        if budget_err is not None or peripheral_err is not None:
            combined_errors: list[str] = []
            if budget_err is not None:
                combined_errors.append(budget_err)
            if peripheral_err is not None:
                combined_errors.append(peripheral_err)
            probe_req = UserRequirements(
                budget_vnd=budget_val if budget_val is not None else 1,
                purposes=list(purposes),
                device_preference=device_preference,
                mobility=mobility,
                workload=workload,
                upgrade_priority=upgrade_priority,
                has_peripherals=has_peripherals,
                peripheral_budget_vnd=None,
            )
            _, extra_errors = validate_user_input(probe_req, kb.schema)
            combined_errors.extend(extra_errors)
            result = ConsultationResult(
                ok=False,
                errors=tuple(combined_errors),
                input_facts={},
                derived=None,
                inference_trace=(),
                device_results=(),
                data_disclaimer=build_data_disclaimer(kb),
                effective_peripheral_reserve_vnd=0,
            )
        else:
            req = UserRequirements(
                budget_vnd=budget_val,
                purposes=list(purposes),
                device_preference=device_preference,
                mobility=mobility,
                workload=workload,
                upgrade_priority=upgrade_priority,
                has_peripherals=has_peripherals,
                peripheral_budget_vnd=peripheral_val,
            )
            result = consult(req, kb)

        st.session_state["last_snapshot"] = current_snapshot
        st.session_state["last_result"] = result
        st.session_state["last_knowledge"] = kb
        st.session_state["consultation_requested"] = False

    last_result: ConsultationResult | None = st.session_state.get("last_result")
    last_snapshot = st.session_state.get("last_snapshot")

    if last_result is not None and st.session_state.get("last_knowledge") != kb:
        st.session_state["last_result"] = None
        st.session_state["last_snapshot"] = None
        st.session_state["last_knowledge"] = None
        st.info("Cơ sở tri thức đã thay đổi. Nhấn 'Tư vấn cấu hình' để cập nhật kết quả mới.")
        return

    if last_result is not None and last_snapshot != current_snapshot:
        st.session_state["last_result"] = None
        st.info("Thông số đầu vào đã thay đổi. Nhấn 'Tư vấn cấu hình' để cập nhật kết quả mới.")
        return

    if last_result is not None:
        if last_result.ok:
            with st.container(key="consultation_results"):
                st.caption(f"Kết quả lần tư vấn đã gửi — ngân sách {format_vnd(last_result.input_facts['budget_vnd'])}.")
                _render_result(last_result)
        else:
            _render_result(last_result)


if __name__ == "__main__":
    main()
