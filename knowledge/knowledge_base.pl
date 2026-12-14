:- encoding(utf8).
:- module(smartpc_kb, [export_knowledge/0, knowledge/1, rule/1, candidate/2, reference/1]).
:- use_module(library(http/json)).
:- include(schema).
:- include(device_rules).
:- include(specification_rules).
:- include(compatibility_rules).
:- include(budget_rules).
:- include(catalog).
:- include(reference_observations).

condition(test(Field, Operator, Value),
          kb{fact:Field, operator:Operator, value:Value}).

conclusion(derive(Field, Merge, literal(Value)),
           kb{fact:Field, merge:Merge, value:Value}).
conclusion(derive(Field, Merge, from(Source)),
           kb{fact:Field, merge:Merge, value_from:Source}).

production(Id, Stage, Priority, Tests, Effects, Explanation, Source) :-
    device_rule(Id, Stage, Priority, Tests, Effects, Explanation, Source).
production(Id, Stage, Priority, Tests, Effects, Explanation, Source) :-
    specification_rule(Id, Stage, Priority, Tests, Effects, Explanation, Source).

rule(kb{id:Id, stage:Stage, priority:Priority, conditions:Conditions,
        conclusions:Conclusions, explanation:Explanation, source:Source}) :-
    production(Id, Stage, Priority, Tests, Effects, Explanation, Source),
    (   maplist(condition, Tests, Conditions),
        maplist(conclusion, Effects, Conclusions)
    ->  true
    ;   throw(invalid_production(Id))
    ).
rule(kb{id:Id, stage:Stage, priority:Priority, predicate:Predicate,
        on_false:Failure, on_unknown:Unknown, explanation:Explanation, source:Source}) :-
    compatibility_rule(Id, Stage, Priority, Predicate, Failure, Unknown, Explanation, Source).
rule(kb{id:Id, stage:Stage, priority:Priority, predicate:Predicate,
        action:Action, explanation:Explanation, source:Source}) :-
    budget_rule(Id, Stage, Priority, Predicate, Action, Explanation, Source).

candidate(Group, Item) :-
    demo_item(Group, Id, Attributes),
    (   sub_string(Id, 0, 5, _, "DEMO-"), Attributes.data_status == "synthetic_demo"
    ->  put_dict(id, Attributes, Id, Item)
    ;   throw(invalid_candidate(Id))
    ).

reference(Item) :-
    reference_observation(Id, Attributes),
    (   sub_string(Id, 0, 4, _, "REF-"),
        Attributes.data_status == "reference_unverified_for_recommendation"
    ->  put_dict(id, Attributes, Id, Item)
    ;   throw(invalid_reference(Id))
    ).

catalog_group(Name, Key-Items) :-
    atom_string(Key, Name),
    findall(Item, candidate(Name, Item), Items).

knowledge(Data) :-
    metadata(Meta),
    findall(Key-Value, schema_field(Key, Value), Fields),
    dict_create(Schema, kb, Fields),
    findall(Rule, rule(Rule), Rules),
    setof(Group, Id^Attrs^demo_item(Group, Id, Attrs), Groups),
    maplist(catalog_group, Groups, Pairs),
    dict_create(Catalog, kb, Pairs),
    findall(Ref, reference(Ref), References),
    source_urls(Sources),
    historical_verification(History),
    put_dict(kb{schema:Schema, rules:Rules, demo_catalog:Catalog,
                market_reference_observations:References, source_urls:Sources,
                verification:History}, Meta, Data),
    ground(Data).

export_knowledge :-
    set_stream(current_output, encoding(utf8)),
    findall(Data, knowledge(Data), [Snapshot]),
    json_write_dict(current_output, Snapshot, [width(0)]),
    nl.
