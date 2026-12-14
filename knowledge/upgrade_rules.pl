:- encoding(utf8).
:- module(upgrade_rules, [pack/3, fact_type/2, dimension/2, goal_rule/6]).

pack(1, "1.0.0", "4445cd88e28ee6a3bf497b14ce9b8134a497033c0bc0acab3174b1b366367504").

dimension(cpu_meets, "CPU").
dimension(gpu_meets, "GPU").
dimension(ram_meets, "RAM").
dimension(ssd_meets, "SSD").
dimension(dedicated_meets, "DED").
dimension(vram_meets, "VRAM").

fact_type(Name, boolean) :- dimension(Name, _).
fact_type(submitted, boolean).
fact_type(ram_changed, boolean).
fact_type(ssd_changed, boolean).
fact_type(final_ram_meets, boolean).
fact_type(final_ssd_meets, boolean).
fact_type(budget_vnd, positive_vnd).
fact_type(installed_vnd, nonnegative_vnd).
fact_type(known_cost_floor_vnd, nonnegative_vnd).
fact_type(ram_ok, boolean).
fact_type(ssd_ok, boolean).
fact_type(joint, boolean).

goal_rule("G01", current_ok, 50, All, "R05", "current_targets") :-
    findall(eq(Name, true), dimension(Name, _), All).
goal_rule(Id, need, 50, [eq(Name, false)], "R05", "current_shortage") :-
    dimension(Name, Suffix),
    string_concat("G02.", Suffix, Id).
goal_rule("G03", fixed_ok, 50,
          [eq(cpu_meets, true), eq(gpu_meets, true),
           eq(dedicated_meets, true), eq(vram_meets, true)], "R10", "fixed_targets").
goal_rule("G04", ram_ready, 50,
          [selector(ram_changed, false), eq(ram_meets, true)], "R08", "ram_retained").
goal_rule("G05", ram_ready, 50,
          [selector(ram_changed, true), predicate('RAM_OK'), eq(final_ram_meets, true)],
          "R08", "ram_change").
goal_rule("G06", ssd_ready, 50,
          [selector(ssd_changed, false), eq(ssd_meets, true)], "R09", "ssd_retained").
goal_rule("G07", ssd_ready, 50,
          [selector(ssd_changed, true), predicate('SSD_OK'), eq(final_ssd_meets, true)],
          "R09", "ssd_change").
goal_rule("G08", affordable, 50,
          [cost_gte(budget_vnd, installed_vnd, known_cost_floor_vnd)], "R10", "installed_cost").
goal_rule("G09", plan_ok, 50,
          [selector(submitted, true), goal(fixed_ok), goal(ram_ready), goal(ssd_ready),
           predicate('JOINT'), goal(affordable)], "R10", "plan_requirements").
goal_rule("G10", upgrade_suitable, 50,
          [goal(need), goal(plan_ok)], "R11", "upgrade_targets").
