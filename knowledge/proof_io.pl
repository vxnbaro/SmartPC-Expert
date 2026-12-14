:- encoding(utf8).
:- module(proof_io, [run/0, export_rules/0]).
:- use_module(library(http/json)).
:- use_module(library(assoc)).
:- use_module(backward).
:- use_module(upgrade_rules, [pack/3]).

export_rules :-
    set_stream(current_output, encoding(utf8)),
    ( validate_pack(Hash, Index) -> true ; throw(invalid_upgrade_pack) ),
    pack(Schema, Version, Hash),
    assoc_to_list(Index, Pairs),
    maplist(describe_goal, Pairs, Groups),
    dict_pairs(Rules, rules, Groups),
    json_write_dict(current_output, manifest{schema_version:Schema, rule_version:Version,
                                            base_sha256:Hash, rules:Rules}, [width(0)]), nl.

describe_goal(Goal-Rules, Goal-Descriptions) :-
    maplist(describe_rule, Rules, Descriptions).

describe_rule(r(Id,Goal,Priority,Terms,Source,Key),
              rule{rule:Id, goal:Goal, priority:Priority, source:Source,
                   explanation_key:Key, premises:Premises}) :-
    maplist(describe_term, Terms, Premises).

describe_term(Term, term{operation:Op, arguments:Args, inputs:Names}) :-
    Term =.. [Op|Args],
    ( Op == goal -> Names = [] ; inputs(Term, Names) ).

run :-
    set_stream(current_input, encoding(utf8)),
    set_stream(current_output, encoding(utf8)),
    json_read_dict(current_input, Envelope, [default_tag(request)]),
    read_string(current_input, _, Tail),
    normalize_space(string(""), Tail),
    dict_pairs(Envelope, _, [base_sha256-Hash, request-Request, schema_version-1]),
    ( validate_pack(Hash, Index) -> true ; throw(invalid_upgrade_pack) ),
    ( prove(Index, Request, Proof) -> true ; throw(invalid_proof_request) ),
    json_write_dict(current_output, response{schema_version:1, rule_version:"1.0.0",
                                            base_sha256:Hash, proof:Proof}, [width(0)]),
    nl.
