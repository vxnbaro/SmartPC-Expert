from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from smartpc.models import (
    CaseItem,
    CompatibilityResult,
    CompatibilityStatus,
    CpuItem,
    DesktopBuild,
    GpuItem,
    MotherboardItem,
    PredicateCheck,
    PredicateStatus,
    PsuItem,
    RamItem,
    Rule,
    SsdItem,
)

DEFAULT_COMPATIBILITY_SPEC: tuple[tuple[str, str], ...] = (
    ("COMP01", "cpu_board_socket"),
    ("COMP02", "cpu_board_support_bios"),
    ("COMP03", "ram_board_standard_form"),
    ("COMP04", "ram_slot_count"),
    ("COMP05", "ram_capacity_limit"),
    ("COMP06", "gpu_pcie_slot"),
    ("COMP07", "psu_power"),
    ("COMP08", "psu_connectors"),
    ("COMP09", "case_board_form"),
    ("COMP10", "case_gpu_clearance"),
    ("COMP11", "board_ssd_support"),
    ("COMP12", "graphics_display"),
    ("COMP13", "case_psu_form"),
    ("COMP14", "cooler_compatibility"),
)


@dataclass(frozen=True)
class BuildContext:
    cpu: CpuItem | None
    motherboard: MotherboardItem | None
    ram: RamItem | None
    gpu: GpuItem | None
    gpu_decided: bool
    ssd: SsdItem | None
    psu: PsuItem | None
    case: CaseItem | None
    partial: bool


def calculate_required_psu_watts(
    cpu_max_power_w: int,
    gpu_max_power_w: int = 0,
    gpu_min_psu_w: int = 0,
) -> int:
    total_load_w = cpu_max_power_w + gpu_max_power_w + 80
    formula_w = ((5 * total_load_w) + 3) // 4
    return max(formula_w, gpu_min_psu_w)


def _missing_component_status(ctx: BuildContext, label: str) -> tuple[PredicateStatus, str]:
    if ctx.partial:
        return PredicateStatus.DEFERRED, f"Chưa chọn {label}; trì hoãn kiểm tra."
    return PredicateStatus.NOT_VERIFIED, f"Thiếu linh kiện bắt buộc ({label}); không thể xác minh."


def _check_cpu_board_socket(ctx: BuildContext) -> tuple[PredicateStatus, str]:
    if ctx.cpu is None or ctx.motherboard is None:
        return _missing_component_status(ctx, "CPU hoặc mainboard")
    if ctx.cpu.socket is None or ctx.motherboard.socket is None:
        return PredicateStatus.NOT_VERIFIED, "Thiếu thông tin socket của CPU hoặc mainboard."
    if ctx.cpu.socket == ctx.motherboard.socket:
        return PredicateStatus.PASS, f"CPU và mainboard dùng chung socket {ctx.cpu.socket}."
    return (
        PredicateStatus.FAIL,
        f"Lệch socket: CPU dùng {ctx.cpu.socket}, mainboard dùng {ctx.motherboard.socket}.",
    )


def _check_cpu_board_support_bios(ctx: BuildContext) -> tuple[PredicateStatus, str]:
    if ctx.cpu is None or ctx.motherboard is None:
        return _missing_component_status(ctx, "CPU hoặc mainboard")
    if ctx.motherboard.cpu_support is None:
        return PredicateStatus.NOT_VERIFIED, "Thiếu danh sách hỗ trợ CPU của mainboard."
    matched = next((entry for entry in ctx.motherboard.cpu_support if entry.cpu_id == ctx.cpu.id), None)
    if matched is None:
        return PredicateStatus.FAIL, f"Mainboard {ctx.motherboard.id} không liệt kê hỗ trợ CPU {ctx.cpu.id}."
    if matched.bios_verified is True:
        return PredicateStatus.PASS, f"Mainboard {ctx.motherboard.id} hỗ trợ CPU {ctx.cpu.id} (BIOS đã xác minh)."
    return (
        PredicateStatus.NOT_VERIFIED,
        f"Trạng thái BIOS cho cặp {ctx.cpu.id} + {ctx.motherboard.id} chưa được xác minh.",
    )


def _check_ram_board_standard_form(ctx: BuildContext) -> tuple[PredicateStatus, str]:
    if ctx.ram is None or ctx.motherboard is None:
        return _missing_component_status(ctx, "RAM hoặc mainboard")
    if (
        ctx.ram.standard is None
        or ctx.ram.form is None
        or ctx.motherboard.ram_standard is None
        or ctx.motherboard.ram_form is None
    ):
        return PredicateStatus.NOT_VERIFIED, "Thiếu thông tin chuẩn DDR hoặc dạng RAM của RAM/mainboard."
    if ctx.ram.standard == ctx.motherboard.ram_standard and ctx.ram.form == ctx.motherboard.ram_form:
        return PredicateStatus.PASS, f"RAM {ctx.ram.standard} {ctx.ram.form} khớp với mainboard."
    return (
        PredicateStatus.FAIL,
        f"Không khớp chuẩn/dạng RAM: RAM là {ctx.ram.standard} {ctx.ram.form}, mainboard hỗ trợ {ctx.motherboard.ram_standard} {ctx.motherboard.ram_form}.",
    )


def _check_ram_slot_count(ctx: BuildContext) -> tuple[PredicateStatus, str]:
    if ctx.ram is None or ctx.motherboard is None:
        return _missing_component_status(ctx, "RAM hoặc mainboard")
    if ctx.ram.modules is None or ctx.motherboard.ram_slots is None:
        return PredicateStatus.NOT_VERIFIED, "Thiếu số thanh RAM hoặc số khe RAM của mainboard."
    if ctx.ram.modules <= ctx.motherboard.ram_slots:
        return PredicateStatus.PASS, f"Số thanh RAM ({ctx.ram.modules}) <= số khe mainboard ({ctx.motherboard.ram_slots})."
    return (
        PredicateStatus.FAIL,
        f"Số thanh RAM ({ctx.ram.modules}) vượt quá số khe trên mainboard ({ctx.motherboard.ram_slots}).",
    )


def _check_ram_capacity_limit(ctx: BuildContext) -> tuple[PredicateStatus, str]:
    if ctx.ram is None or ctx.motherboard is None:
        return _missing_component_status(ctx, "RAM hoặc mainboard")
    if ctx.ram.capacity_gb is None or ctx.motherboard.max_ram_gb is None:
        return PredicateStatus.NOT_VERIFIED, "Thiếu dung lượng RAM hoặc giới hạn RAM tối đa của mainboard."
    if ctx.ram.capacity_gb <= ctx.motherboard.max_ram_gb:
        return PredicateStatus.PASS, f"Dung lượng RAM ({ctx.ram.capacity_gb} GB) <= giới hạn ({ctx.motherboard.max_ram_gb} GB)."
    return (
        PredicateStatus.FAIL,
        f"Dung lượng RAM ({ctx.ram.capacity_gb} GB) vượt giới hạn mainboard ({ctx.motherboard.max_ram_gb} GB).",
    )


def _check_gpu_pcie_slot(ctx: BuildContext) -> tuple[PredicateStatus, str]:
    if ctx.gpu_decided and ctx.gpu is None:
        return PredicateStatus.NOT_APPLICABLE, "Không sử dụng GPU rời; không áp dụng kiểm tra khe PCIe x16."
    if not ctx.gpu_decided or ctx.motherboard is None:
        return _missing_component_status(ctx, "lựa chọn GPU hoặc mainboard")
    if ctx.motherboard.pcie_x16 is None:
        return PredicateStatus.NOT_VERIFIED, "Thiếu thông tin khe PCIe x16 của mainboard."
    if ctx.motherboard.pcie_x16 is True:
        return PredicateStatus.PASS, "Mainboard có khe PCIe x16 cho GPU rời."
    return PredicateStatus.FAIL, "Mainboard không có khe PCIe x16 cho GPU rời."


def _check_psu_power(ctx: BuildContext) -> tuple[PredicateStatus, str]:
    if ctx.cpu is None or ctx.psu is None or not ctx.gpu_decided:
        return _missing_component_status(ctx, "CPU, GPU hoặc nguồn")
    if ctx.cpu.max_power_w is None or ctx.psu.power_w is None:
        return PredicateStatus.NOT_VERIFIED, "Thiếu công suất tối đa của CPU hoặc công suất nguồn."
    gpu_power_w = 0
    gpu_min_psu_w = 0
    if ctx.gpu is not None:
        if ctx.gpu.max_power_w is None or ctx.gpu.min_psu_w is None:
            return PredicateStatus.NOT_VERIFIED, "Thiếu công suất tiêu thụ hoặc ngưỡng nguồn tối thiểu của GPU."
        gpu_power_w = ctx.gpu.max_power_w
        gpu_min_psu_w = ctx.gpu.min_psu_w
    required_w = calculate_required_psu_watts(ctx.cpu.max_power_w, gpu_power_w, gpu_min_psu_w)
    if ctx.psu.power_w >= required_w:
        return PredicateStatus.PASS, f"Nguồn {ctx.psu.power_w} W đáp ứng ngưỡng yêu cầu {required_w} W."
    return PredicateStatus.FAIL, f"Nguồn {ctx.psu.power_w} W thấp hơn ngưỡng yêu cầu {required_w} W."


def _check_psu_connectors(ctx: BuildContext) -> tuple[PredicateStatus, str]:
    if ctx.motherboard is None or ctx.ssd is None or ctx.psu is None or not ctx.gpu_decided:
        return _missing_component_status(ctx, "mainboard, SSD, GPU hoặc nguồn")
    if ctx.motherboard.connectors is None or ctx.ssd.connectors is None or ctx.psu.connectors is None:
        return PredicateStatus.NOT_VERIFIED, "Thiếu thông tin đầu cấp điện của mainboard, SSD hoặc nguồn."
    if ctx.gpu is not None and ctx.gpu.connectors is None:
        return PredicateStatus.NOT_VERIFIED, "Thiếu thông tin đầu cấp điện của GPU."

    required: dict[str, int] = {}
    sources = [ctx.motherboard.connectors, ctx.ssd.connectors]
    if ctx.gpu is not None and ctx.gpu.connectors is not None:
        sources.append(ctx.gpu.connectors)
    for pair_list in sources:
        for conn_name, count in pair_list:
            if count > 0:
                required[conn_name] = required.get(conn_name, 0) + count

    supplied = dict(ctx.psu.connectors)
    missing_parts: list[str] = []
    for conn_name in sorted(required.keys()):
        needed = required[conn_name]
        available = supplied.get(conn_name, 0)
        if available < needed:
            missing_parts.append(f"{conn_name}: cần {needed}, có {available}")

    if missing_parts:
        return PredicateStatus.FAIL, "Thiếu đầu cấp điện từ nguồn (" + "; ".join(missing_parts) + ")."
    summary = ", ".join(f"{k}:{v}" for k, v in sorted(required.items()))
    return PredicateStatus.PASS, f"Nguồn đáp ứng đủ đầu cấp điện ({summary})."


def _check_case_board_form(ctx: BuildContext) -> tuple[PredicateStatus, str]:
    if ctx.case is None or ctx.motherboard is None:
        return _missing_component_status(ctx, "case hoặc mainboard")
    if ctx.case.board_forms is None or ctx.motherboard.form_factor is None:
        return PredicateStatus.NOT_VERIFIED, "Thiếu form factor mainboard hoặc danh sách hỗ trợ của case."
    if ctx.motherboard.form_factor in ctx.case.board_forms:
        return PredicateStatus.PASS, f"Case hỗ trợ mainboard chuẩn {ctx.motherboard.form_factor}."
    return (
        PredicateStatus.FAIL,
        f"Case chỉ hỗ trợ {', '.join(ctx.case.board_forms)}, không hỗ trợ mainboard {ctx.motherboard.form_factor}.",
    )


def _check_case_gpu_clearance(ctx: BuildContext) -> tuple[PredicateStatus, str]:
    if ctx.gpu_decided and ctx.gpu is None:
        return PredicateStatus.NOT_APPLICABLE, "Không sử dụng GPU rời; không áp dụng kiểm tra không gian GPU trong case."
    if not ctx.gpu_decided or ctx.case is None:
        return _missing_component_status(ctx, "lựa chọn GPU hoặc case")
    assert ctx.gpu is not None
    if (
        ctx.gpu.length_mm is None
        or ctx.gpu.slot_width is None
        or ctx.case.max_gpu_length_mm is None
        or ctx.case.gpu_slots is None
    ):
        return PredicateStatus.NOT_VERIFIED, "Thiếu kích thước GPU hoặc giới hạn lắp GPU của case."
    if ctx.gpu.length_mm <= ctx.case.max_gpu_length_mm and ctx.gpu.slot_width <= ctx.case.gpu_slots:
        return (
            PredicateStatus.PASS,
            f"GPU dài {ctx.gpu.length_mm} mm ({ctx.gpu.slot_width} khe) vừa case (tối đa {ctx.case.max_gpu_length_mm} mm, {ctx.case.gpu_slots} khe).",
        )
    return (
        PredicateStatus.FAIL,
        f"GPU ({ctx.gpu.length_mm} mm, {ctx.gpu.slot_width} khe) vượt giới hạn case ({ctx.case.max_gpu_length_mm} mm, {ctx.case.gpu_slots} khe).",
    )


def _check_board_ssd_support(ctx: BuildContext) -> tuple[PredicateStatus, str]:
    if ctx.motherboard is None or ctx.ssd is None:
        return _missing_component_status(ctx, "mainboard hoặc SSD")
    if ctx.motherboard.storage_support is None or ctx.ssd.interface is None or ctx.ssd.form is None:
        return PredicateStatus.NOT_VERIFIED, "Thiếu thông tin giao thức/dạng SSD hoặc hỗ trợ lưu trữ của mainboard."
    token = f"{ctx.ssd.interface}:{ctx.ssd.form}"
    if token in ctx.motherboard.storage_support:
        return PredicateStatus.PASS, f"Mainboard hỗ trợ SSD {token}."
    return PredicateStatus.FAIL, f"Mainboard không hỗ trợ SSD {token}."


def _check_graphics_display(ctx: BuildContext) -> tuple[PredicateStatus, str]:
    if ctx.cpu is None or ctx.motherboard is None or not ctx.gpu_decided:
        return _missing_component_status(ctx, "CPU, mainboard hoặc lựa chọn GPU")
    if ctx.gpu is not None:
        if ctx.gpu.display_output is None:
            return PredicateStatus.NOT_VERIFIED, "Thiếu thông tin cổng xuất hình của GPU rời."
        if ctx.gpu.display_output is True:
            return PredicateStatus.PASS, f"GPU rời {ctx.gpu.id} có cổng xuất hình."
        return PredicateStatus.FAIL, f"GPU rời {ctx.gpu.id} không có cổng xuất hình."
    if ctx.cpu.igpu_tier is None or ctx.motherboard.display_output is None:
        return PredicateStatus.NOT_VERIFIED, "Thiếu thông tin iGPU của CPU hoặc cổng xuất hình trên mainboard."
    if ctx.cpu.igpu_tier > 0 and ctx.motherboard.display_output is True:
        return PredicateStatus.PASS, f"Sử dụng iGPU (tier {ctx.cpu.igpu_tier}) và mainboard có cổng xuất hình."
    if ctx.cpu.igpu_tier <= 0:
        return PredicateStatus.FAIL, f"CPU {ctx.cpu.id} không có iGPU khả dụng và chưa chọn GPU rời."
    return PredicateStatus.FAIL, f"Mainboard {ctx.motherboard.id} không có cổng xuất hình cho iGPU."


def _check_case_psu_form(ctx: BuildContext) -> tuple[PredicateStatus, str]:
    if ctx.case is None or ctx.psu is None:
        return _missing_component_status(ctx, "case hoặc nguồn")
    if (
        ctx.case.psu_forms is None
        or ctx.case.max_psu_length_mm is None
        or ctx.psu.form_factor is None
        or ctx.psu.length_mm is None
    ):
        return PredicateStatus.NOT_VERIFIED, "Thiếu chuẩn hoặc kích thước nguồn/case."
    if ctx.psu.form_factor in ctx.case.psu_forms and ctx.psu.length_mm <= ctx.case.max_psu_length_mm:
        return (
            PredicateStatus.PASS,
            f"Nguồn chuẩn {ctx.psu.form_factor} dài {ctx.psu.length_mm} mm vừa case (tối đa {ctx.case.max_psu_length_mm} mm).",
        )
    return (
        PredicateStatus.FAIL,
        f"Nguồn ({ctx.psu.form_factor}, {ctx.psu.length_mm} mm) không vừa case ({', '.join(ctx.case.psu_forms)}, tối đa {ctx.case.max_psu_length_mm} mm).",
    )


def _check_cooler_compatibility(ctx: BuildContext) -> tuple[PredicateStatus, str]:
    if ctx.cpu is None:
        return _missing_component_status(ctx, "CPU")
    if ctx.cpu.cooler_included is None:
        return PredicateStatus.NOT_VERIFIED, "Thiếu xác nhận tản nhiệt đi kèm CPU."
    if ctx.cpu.cooler_included is False:
        return PredicateStatus.FAIL, f"CPU {ctx.cpu.id} không có tản nhiệt đi kèm."
    if (
        ctx.cpu.socket is None
        or ctx.cpu.max_power_w is None
        or ctx.cpu.cooler_socket is None
        or ctx.cpu.cooler_capacity_w is None
        or ctx.cpu.cooler_height_mm is None
    ):
        return PredicateStatus.NOT_VERIFIED, "Thiếu thông số socket, công suất hoặc chiều cao tản nhiệt đi kèm."
    if ctx.cpu.cooler_socket != ctx.cpu.socket:
        return (
            PredicateStatus.FAIL,
            f"Tản nhiệt đi kèm dùng socket {ctx.cpu.cooler_socket}, không khớp socket CPU {ctx.cpu.socket}.",
        )
    if ctx.cpu.cooler_capacity_w < ctx.cpu.max_power_w:
        return (
            PredicateStatus.FAIL,
            f"Khả năng tản nhiệt ({ctx.cpu.cooler_capacity_w} W) thấp hơn công suất CPU ({ctx.cpu.max_power_w} W).",
        )
    if ctx.case is None:
        return _missing_component_status(ctx, "case")
    if ctx.case.max_cooler_height_mm is None:
        return PredicateStatus.NOT_VERIFIED, "Thiếu giới hạn chiều cao tản nhiệt của case."
    if ctx.cpu.cooler_height_mm <= ctx.case.max_cooler_height_mm:
        return (
            PredicateStatus.PASS,
            f"Tản nhiệt đi kèm (socket {ctx.cpu.cooler_socket}, {ctx.cpu.cooler_capacity_w} W, cao {ctx.cpu.cooler_height_mm} mm) phù hợp và vừa case (tối đa {ctx.case.max_cooler_height_mm} mm).",
        )
    return (
        PredicateStatus.FAIL,
        f"Tản nhiệt đi kèm cao {ctx.cpu.cooler_height_mm} mm vượt giới hạn case ({ctx.case.max_cooler_height_mm} mm).",
    )


PREDICATE_REGISTRY: dict[str, Callable[[BuildContext], tuple[PredicateStatus, str]]] = {
    "cpu_board_socket": _check_cpu_board_socket,
    "cpu_board_support_bios": _check_cpu_board_support_bios,
    "ram_board_standard_form": _check_ram_board_standard_form,
    "ram_slot_count": _check_ram_slot_count,
    "ram_capacity_limit": _check_ram_capacity_limit,
    "gpu_pcie_slot": _check_gpu_pcie_slot,
    "psu_power": _check_psu_power,
    "psu_connectors": _check_psu_connectors,
    "case_board_form": _check_case_board_form,
    "case_gpu_clearance": _check_case_gpu_clearance,
    "board_ssd_support": _check_board_ssd_support,
    "graphics_display": _check_graphics_display,
    "case_psu_form": _check_case_psu_form,
    "cooler_compatibility": _check_cooler_compatibility,
}


def _resolve_rule_pairs(
    rules: Sequence[Rule] | None,
) -> tuple[tuple[tuple[str, str], ...], tuple[tuple[str, str], ...]]:
    if rules is None:
        return DEFAULT_COMPATIBILITY_SPEC, ()
    comp_rules = sorted(
        (rule for rule in rules if rule.stage == "compatibility"),
        key=lambda r: (-r.priority, r.id),
    )
    pairs: list[tuple[str, str]] = []
    covered: set[str] = set()
    for rule in comp_rules:
        if not isinstance(rule.predicate, str) or rule.predicate not in PREDICATE_REGISTRY:
            raise ValueError(f"Unsupported compatibility predicate '{rule.predicate}' in rule '{rule.id}'")
        if rule.on_false not in (None, "reject"):
            raise ValueError(f"Compatibility rule '{rule.id}' must enforce on_false='reject'")
        if rule.on_unknown not in (None, "not_verified"):
            raise ValueError(f"Compatibility rule '{rule.id}' must enforce on_unknown='not_verified'")
        pairs.append((rule.id, rule.predicate))
        covered.add(rule.predicate)
    missing = tuple(
        (default_id, pred_name)
        for default_id, pred_name in DEFAULT_COMPATIBILITY_SPEC
        if pred_name not in covered
    )
    return tuple(pairs), missing


def _evaluate_context(ctx: BuildContext, rules: Sequence[Rule] | None) -> CompatibilityResult:
    rule_pairs, missing_pairs = _resolve_rule_pairs(rules)
    checks: list[PredicateCheck] = []
    has_fail = False
    has_not_verified = False

    for rule_id, predicate_name in rule_pairs:
        fn = PREDICATE_REGISTRY[predicate_name]
        status, reason = fn(ctx)
        if status == PredicateStatus.FAIL:
            has_fail = True
        elif status == PredicateStatus.NOT_VERIFIED:
            has_not_verified = True
        elif not ctx.partial and status == PredicateStatus.DEFERRED:
            status = PredicateStatus.NOT_VERIFIED
            has_not_verified = True
        checks.append(
            PredicateCheck(
                rule_id=rule_id,
                predicate=predicate_name,
                status=status,
                reason=reason,
            )
        )

    for default_id, missing_pred in missing_pairs:
        has_not_verified = True
        checks.append(
            PredicateCheck(
                rule_id=default_id,
                predicate=missing_pred,
                status=PredicateStatus.NOT_VERIFIED,
                reason=f"Thiếu luật kiểm tra tương thích bắt buộc '{missing_pred}' ({default_id}); không thể xác nhận tương thích.",
            )
        )

    if has_fail:
        overall = CompatibilityStatus.INCOMPATIBLE
    elif has_not_verified:
        overall = CompatibilityStatus.NOT_VERIFIED
    else:
        overall = CompatibilityStatus.COMPATIBLE

    return CompatibilityResult(status=overall, checks=tuple(checks))


def check_partial_compatibility(
    *,
    cpu: CpuItem | None = None,
    motherboard: MotherboardItem | None = None,
    ram: RamItem | None = None,
    gpu: GpuItem | None = None,
    gpu_decided: bool = False,
    ssd: SsdItem | None = None,
    psu: PsuItem | None = None,
    case: CaseItem | None = None,
    rules: Sequence[Rule] | None = None,
) -> CompatibilityResult:
    ctx = BuildContext(
        cpu=cpu,
        motherboard=motherboard,
        ram=ram,
        gpu=gpu,
        gpu_decided=gpu_decided,
        ssd=ssd,
        psu=psu,
        case=case,
        partial=True,
    )
    return _evaluate_context(ctx, rules)


def check_compatibility(
    build: DesktopBuild,
    rules: Sequence[Rule] | None = None,
) -> CompatibilityResult:
    ctx = BuildContext(
        cpu=build.cpu,
        motherboard=build.motherboard,
        ram=build.ram,
        gpu=build.gpu,
        gpu_decided=True,
        ssd=build.ssd,
        psu=build.psu,
        case=build.case,
        partial=False,
    )
    return _evaluate_context(ctx, rules)
