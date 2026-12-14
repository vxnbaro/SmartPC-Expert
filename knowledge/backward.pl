:- encoding(utf8).
:- module(backward, [validate_pack/2, prove/3, conjunction/3, disjunction/3, inputs/2]).
:- use_module(upgrade_rules).
:- use_module(library(assoc)).

registered('RAM_OK', ram_ok).
registered('SSD_OK', ssd_ok).
registered('JOINT', joint).

valid_value(boolean, Value) :- memberchk(Value, [true, false]).
valid_value(positive_vnd, Value) :- integer(Value), Value > 0.
valid_value(nonnegative_vnd, Value) :- integer(Value), Value >= 0.

nonempty(Text) :- string(Text), normalize_space(string(Clean), Text), Clean \== "".

valid_premise(_, eq(Name, Expected)) :-
    fact_type(Name, Type), valid_value(Type, Expected).
valid_premise(_, selector(Name, Expected)) :-
    fact_type(Name, boolean), valid_value(boolean, Expected).
valid_premise(_, gte(Left, Right)) :-
    fact_type(Left, L), fact_type(Right, R),
    memberchk(L, [positive_vnd, nonnegative_vnd]),
    memberchk(R, [positive_vnd, nonnegative_vnd]).
valid_premise(_, cost_gte(Budget, Total, Floor)) :-
    fact_type(Budget, positive_vnd), fact_type(Total, nonnegative_vnd),
    fact_type(Floor, nonnegative_vnd).
valid_premise(_, predicate(Name)) :- registered(Name, _).
valid_premise(Goals, goal(Name)) :- memberchk(Name, Goals).

valid_rule(Goals, r(Id, Goal, Priority, Premises, Source, Key)) :-
    nonempty(Id), atom(Goal), Goal \== '', integer(Priority),
    between(0, 100, Priority), nonempty(Source), nonempty(Key),
    is_list(Premises), Premises = [_|_],
    maplist(valid_premise(Goals), Premises).

required("G01", current_ok).
required(Id, need) :- dimension(_, S), string_concat("G02.", S, Id).
required("G03", fixed_ok).
required("G04", ram_ready).
required("G05", ram_ready).
required("G06", ssd_ready).
required("G07", ssd_ready).
required("G08", affordable).
required("G09", plan_ok).
required("G10", upgrade_suitable).

validate_pack(Hash, Index) :-
    findall(pack(S, V, H), pack(S, V, H), [pack(1, "1.0.0", Hash)]),
    nonempty(Hash), string_length(Hash, 64),
    findall(Name, fact_type(Name, _), Names), is_set(Names),
    forall(fact_type(_, Type), memberchk(Type, [boolean, positive_vnd, nonnegative_vnd])),
    findall(Suffix, dimension(_, Suffix), ["CPU","GPU","RAM","SSD","DED","VRAM"]),
    findall(r(I,G,P,A,R,K), goal_rule(I,G,P,A,R,K), Rules),
    ground(Rules),
    findall(Id, member(r(Id,_,_,_,_,_), Rules), Ids), is_set(Ids),
    forall(required(Id,Root), memberchk(r(Id,Root,_,_,_,_), Rules)),
    setof(G, I^P^A^R^K^member(r(I,G,P,A,R,K), Rules), Goals),
    maplist(valid_rule(Goals), Rules),
    maplist(alternatives(Rules), Goals, Pairs),
    list_to_assoc(Pairs, Index).

alternatives(Rules, Goal, Goal-Ordered) :-
    findall(key(Neg, Id)-Rule,
            (member(Rule, Rules), Rule = r(Id,Goal,Priority,_,_,_), Neg is -Priority),
            Pairs),
    keysort(Pairs, Sorted),
    pairs_values(Sorted, Ordered).

conjunction(A, B, T) :-
    ( A == false ; B == false ), !, T = false.
conjunction(true, true, true) :- !.
conjunction(_, _, unknown).

disjunction(A, B, T) :-
    ( A == true ; B == true ), !, T = true.
disjunction(false, false, false) :- !.
disjunction(_, _, unknown).

valid_fact(Name-Entry) :-
    fact_type(Name, Type), is_dict(Entry),
    dict_pairs(Entry, _, [evidence-Ids, value-Value]),
    is_list(Ids), maplist(nonempty, Ids), is_set(Ids),
    ( Value == "unknown" -> true ; valid_value(Type, Value) ).

valid_inactive(Facts, Name) :-
    memberchk(Name, [dedicated_meets, vram_meets]),
    \+ get_dict(Name, Facts, _).

prove(Index, Request, Proof) :-
    ground(Request), is_dict(Request),
    dict_pairs(Request, _, [depth-D, expansions-N, facts-Facts, goal-Text, inactive-Inactive]),
    integer(D), between(1, 64, D), integer(N), between(1, 2048, N),
    nonempty(Text), atom_string(Goal, Text), get_assoc(Goal, Index, _),
    is_dict(Facts), dict_pairs(Facts, _, Entries), maplist(valid_fact, Entries),
    is_list(Inactive), maplist(string, Inactive), maplist(atom_string, Names, Inactive),
    is_set(Names), maplist(valid_inactive(Facts), Names),
    resolve(Goal, ctx(Index,Facts,Names,D), [], N, _, Proof).

resolve(Goal, Context, Stack, N, Rest, Node) :-
    Context = ctx(Index,_,_,MaxDepth),
    reverse([Goal|Stack], Path),
    (   memberchk(Goal, Stack)
    ->  Reason = cycle
    ;   length(Stack, Depth), Depth >= MaxDepth
    ->  Reason = depth_limit
    ;   N =< 0
    ->  Reason = expansion_limit
    ;   Reason = alternatives
    ),
    (   Reason == alternatives
    ->  get_assoc(Goal, Index, Rules),
        Next is N - 1,
        branches(Rules, Context, [Goal|Stack], Next, Rest, Branches),
        findall(V, (member(B, Branches), V = B.truth, V \== skipped), Values),
        ( Values == [] -> Truth = unknown ; foldl(disjunction, Values, false, Truth) )
    ;   Rest = N, Branches = [], Truth = unknown
    ),
    Node = proof{goal:Goal, truth:Truth, reason:Reason, path:Path, alternatives:Branches}.

branches([], _, _, N, N, []).
branches([r(Id,Goal,Priority,All,Source,Key)|Rules], Ctx, Stack, N, Rest, [Branch|More]) :-
    premises(All, Ctx, Stack, N, Next, evaluate, Children),
    findall(V, (member(C, Children), V = C.truth, V \== skipped), Values),
    ( Values == [] -> Truth = skipped, Reason = inactive
    ; foldl(conjunction, Values, true, Truth), Reason = conjunction ),
    Branch = branch{goal:Goal, rule:Id, priority:Priority, source:Source,
                    explanation_key:Key, premises:Children, truth:Truth, reason:Reason},
    branches(Rules, Ctx, Stack, Next, Rest, More).

premises([], _, _, N, N, _, []).
premises([Term|Terms], Ctx, Stack, N, Rest, Mode, [Node|Nodes]) :-
    Ctx = ctx(_,_,Inactive,_),
    (   Mode == selector_false
    ->  skipped(Term, Mode, Node), Next = N
    ;   Term = eq(Name,_), memberchk(Name, Inactive)
    ->  skipped(Term, inactive, Node), Next = N
    ;   Term = goal(Subgoal)
    ->  resolve(Subgoal, Ctx, Stack, N, Next, Node)
    ;   leaf(Term, Ctx, Node), Next = N
    ),
    ( Term = selector(_,_), Node.truth == false -> After = selector_false ; After = Mode ),
    premises(Terms, Ctx, Stack, Next, Rest, After, Nodes).

skipped(Term, Reason, node{operation:Op, arguments:Args, truth:skipped, reason:Reason, facts:[]}) :-
    Term =.. [Op|Args].

observation(Facts, Name, fact{name:Name, value:Value, evidence:Ids, reason:Reason}) :-
    (   get_dict(Name, Facts, Entry)
    ->  Value = Entry.value, Ids = Entry.evidence,
        ( Value == "unknown" -> Reason = unresolved ; Reason = supplied )
    ;   Value = "unknown", Ids = [], Reason = missing
    ).

inputs(predicate(P), [Name]) :- registered(P, Name).
inputs(eq(Name,_), [Name]).
inputs(selector(Name,_), [Name]).
inputs(gte(A,B), [A,B]).
inputs(cost_gte(A,B,C), [A,B,C]).

matches(eq(_,Expected), [Fact]) :- Fact.value == Expected.
matches(selector(_,Expected), [Fact]) :- Fact.value == Expected.
matches(predicate(_), [Fact]) :- Fact.value == true.
matches(gte(_,_), [Left,Right]) :- Left.value >= Right.value.

cost_comparison([Budget, Total, Floor], Truth, Reason) :-
    (   Budget.value == "unknown"
    ->  Truth = unknown, Reason = Budget.reason
    ;   integer(Total.value), integer(Floor.value), Floor.value > Total.value
    ->  Truth = unknown, Reason = conflicting_cost_floor
    ;   integer(Total.value)
    ->  ( Budget.value >= Total.value -> Truth = true, Reason = matched
        ; Truth = false, Reason = mismatch )
    ;   integer(Floor.value), Floor.value > Budget.value
    ->  Truth = false, Reason = mismatch
    ;   Truth = unknown, Reason = Total.reason
    ).

leaf(Term, ctx(_,Facts,_,_), node{operation:Op, arguments:Args, facts:Used,
                                  truth:Truth, reason:Reason}) :-
    Term =.. [Op|Args], inputs(Term, Names), maplist(observation(Facts), Names, Used),
    (   Op == cost_gte
    ->  cost_comparison(Used, Truth, Reason)
    ;   member(Fact, Used), Fact.value == "unknown"
    ->  Truth = unknown, Reason = Fact.reason
    ;   matches(Term, Used)
    ->  Truth = true, Reason = matched
    ;   Truth = false, Reason = mismatch
    ).
