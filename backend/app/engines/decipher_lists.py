"""Answer lists a questionnaire keeps somewhere else, filled in before the survey is built.

Questionnaires often leave a question's list to a table or to another question: "SHOW
CATEGORY COMPETITORS FROM THE CATEGORY BRAND TABLE AWARE OF AT Q7, PLUS PRIVATE LABEL",
"SHOW BRAND LIST FROM Q9 (PARCHMENT) OR Q10 (SANDWICH/SNACK BAGS)", "UP TO 3 COMPETITORS
SELECTED ON LEAST FILL". The import keeps those tables word for word, but on the question or
hidden variable they were printed under, so the plan of the question that needs one could
not see it and the survey was built with empty lists (P#16126 Q19, Q25, Q26, Q27, Q34).

``with_lists`` reads the tables and the instructions by rule and completes the plan. It
runs each time a survey is built or tested, so a questionnaire imported earlier gains from
it too, and the stored questionnaire is not changed. A list the file gives, or one a person
typed, is never replaced.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.engines.decipher_expr import row_key
from app.schemas.expression import BoolExpr, Comparison, Expr
from app.schemas.questionnaire import (
    BlockedCells,
    DerivedValue,
    DerivedVariable,
    ListCondition,
    LoopSpec,
    Option,
    Pipe,
    PipeChoice,
    ProgrammingSpec,
    Question,
    Questionnaire,
    RowCondition,
)

_QUOTE = "\"'‘’“”"
_CODED = re.compile(r"^\s*(\d+)\s*=\s*(.+?)\s*$")
_NUMBER = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_COUNT = r"(\d+|one|two|three|four|five|six)"
_STORE_BRAND = re.compile(r"\b(?:private label|store brand)\b", re.I)
_LIST_TODO = re.compile(
    r"brand (?:table|list|rows|columns|answer)|answer (?:list|rows)|not supplied|"
    r"has an option condition for code|loop[- ]item|iteration|per[- ]category|"
    r"(?:row|column)s? .*(?:missing|filter|shuffle)|_BRANDS|_CURRENT|least[- ]fill|"
    r"no show-if|category-specific|product-specific|assigned category",
    re.I,
)


@dataclass
class ListTable:
    """A printed table whose columns are items ("1=Coffee Filters") and cells their lists."""

    owner: str
    name: str
    columns: dict[str, str]
    lists: dict[str, list[str]]


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _tables(text: str) -> list[tuple[str, list[list[str]]]]:
    """The tables printed in a text, each with the line above it."""
    found: list[tuple[str, list[list[str]]]] = []
    caption = ""
    rows: list[list[str]] = []
    for line in [*(text or "").splitlines(), ""]:
        if line.lstrip().startswith("|"):
            rows.append(_cells(line))
            continue
        if rows:
            found.append((caption, rows))
            rows = []
        if line.strip():
            caption = line.strip()
    return found


def list_tables(document: Questionnaire) -> list[ListTable]:
    """Every table in the questionnaire that gives one list per coded column."""
    texts = [(v.id, v.definition) for v in document.derived_variables]
    texts += [(q.id, q.source_excerpt or "") for q in document.questions]
    found: list[ListTable] = []
    for owner, text in texts:
        for name, rows in _tables(text):
            heads = {i: _CODED.match(cell) for i, cell in enumerate(rows[0])}
            columns = {i: match for i, match in heads.items() if match}
            if len(columns) < 2:
                continue
            lists = {
                match.group(1): [row[i] for row in rows[1:] if i < len(row) and row[i]]
                for i, match in columns.items()
            }
            if any(_tick(cell) for cells in lists.values() for cell in cells):
                continue
            found.append(
                ListTable(owner, name, {m.group(1): m.group(2) for m in columns.values()}, lists)
            )
    return found


def _tick(cell: str) -> bool:
    return cell.strip().lower() in {"✓", "✔", "x", "yes", "√"}


def _words(text: str) -> set[str]:
    return {word.rstrip("s") for word in re.findall(r"[a-z]+", row_key(text)) if len(word) > 2}


def _same_item(one: str, other: str) -> bool:
    """Whether two wordings name one item: "PARCHMENT" and "Parchment Baking Paper/Sheets"."""
    a, b = _words(one), _words(other)
    return bool(a and b and (a <= b or b <= a))


def _notes(question: Question) -> str:
    return " ".join([*question.programmer_notes, question.instruction or ""])


def _is(ref: str, code: object, row: object = None) -> Comparison:
    return Comparison(op="eq", ref=ref, value=code, row=row)


def _both(*parts: Expr | None) -> Expr | None:
    kept = [part for part in parts if part is not None]
    return kept[0] if len(kept) == 1 else BoolExpr(op="and", args=kept) if kept else None


class _Lists:
    """One pass over a questionnaire; ``questions`` and ``variables`` are updated in place."""

    def __init__(self, document: Questionnaire) -> None:
        self.document = document
        self.questions = {q.id: q for q in document.questions}
        self.order = [q.id for q in document.questions]
        self.variables = {v.id: v for v in document.derived_variables}
        self.tables = list_tables(document)
        self.changed = False

    # ---------------------------------------------------------------- helpers

    def put(self, question: Question, spec: dict | None = None, **update: object) -> Question:
        """Store a changed question; to-dos about the list just filled are dropped."""
        plan = (question.programming or ProgrammingSpec()).model_copy(update=spec or {})
        plan = plan.model_copy(
            update={"unresolved": [n for n in plan.unresolved if not _LIST_TODO.search(n)]}
        )
        question = question.model_copy(update={**update, "programming": plan})
        self.questions[question.id] = question
        self.changed = True
        return question

    def before(self, question: Question) -> list[Question]:
        return [self.questions[i] for i in self.order[: self.order.index(question.id)]]

    def values_of(self, ref: str) -> list[tuple[object, str]]:
        """Codes and labels of a question's answers or a variable's values."""
        if ref in self.questions:
            return [(o.code, o.label) for o in self.questions[ref].options]
        return [(v.code, v.label) for v in self.variables[ref].values] if ref in self.variables else []

    def source_in(self, text: str) -> str | None:
        """The question a note says awareness comes from ("AWARE OF AT Q7")."""
        found = re.search(r"\baware\b(?:\s+of)?\s+(?:at|in|from)\s+([A-Za-z]+\d\w*)", text, re.I)
        return found.group(1) if found and found.group(1) in self.questions else None

    def master(self, question: Question, labels: list[str]) -> list[tuple[object, str]]:
        """Codes for a list of labels: those of the earlier question that lists most of them.

        A label no question lists (Private Label) is numbered on after that list. The same
        brand then has one code everywhere, as scripters and data processing expect.
        """
        best: dict[str, object] = {}
        size = 0
        for other in self.before(question):
            if other.type not in {"multi_select", "single_select"}:
                continue
            codes = {row_key(o.label): o.code for o in other.options}
            hits = sum(row_key(label) in codes for label in labels)
            if hits > size:
                best, size = codes, hits
        numbers = [int(c) for c in best.values() if str(c).isdigit() and int(c) < 90]
        spare = max(numbers, default=0)
        out: list[tuple[object, str]] = []
        for label in labels:
            code = best.get(row_key(label))
            if code is None and re.match(r"other\s*\(", label, re.I):
                code = 98
            if code is None:
                spare += 1
                code = spare
            out.append((code, label))
        return out

    def loops(self) -> list[tuple[Question, list[Question], list[tuple[str, str]]]]:
        """Each loop: its owner, the questions inside, and the items' codes and labels."""
        from app.engines.decipher_questions import loop_plan

        questions = [self.questions[i] for i in self.order]
        found = []
        for owner_id, body in loop_plan(questions)[0].items():
            owner = self.questions[owner_id]
            loop = owner.programming.loop if owner.programming else None
            if loop is None:
                continue
            pairs = self.values_of(loop.source or "") or [(i.code, i.label) for i in loop.items]
            found.append((owner, body, [(str(code), label) for code, label in pairs]))
        return found

    # ---------------------------------------------------------------- lists per loop item

    def item_lists(self, question: Question, items: list[tuple[str, str]]) -> dict[str, list[str]]:
        """What each loop item lists: its table column, or the question named for it."""
        text = _notes(question)
        lists: dict[str, list[str]] = {}
        for table in self.tables:
            named = table.name and len(table.name) < 60 and table.name.lower() in text.lower()
            if table.owner != question.id and not named:
                continue
            for code, label in items:
                for column, head in table.columns.items():
                    if code not in lists and _same_item(head, label):
                        lists[code] = list(table.lists[column])
        keyed = {
            m.group(1): m.group(2) for m in re.finditer(r"\b([A-Z]+\d\w*)\s*\(([^)=]+)\)", text)
        }
        plain = re.search(r"\b(?:list|table)\b[^.]*", text, re.I)
        for ref in re.findall(r"\b([A-Z]+\d\w*)\b", plain.group(0) if plain else ""):
            keyed.setdefault(ref, "")
        for code, label in items:
            if code in lists:
                continue
            for ref, key in keyed.items():
                source = self.questions.get(ref)
                if source is None or source.id == question.id or not source.options:
                    continue
                if _same_item(key, label) if key else _words(label) <= _words(source.text):
                    lists[code] = [o.label for o in source.options if not o.exclusive]
                    break
        for code, label in items:
            if code in lists:
                continue
            for note in question.programmer_notes:
                head, _, rest = note.partition(":")
                names = [name for name in re.split(r",\s*", rest.strip(" .")) if name]
                if len(names) > 1 and _same_item(head, label):
                    lists[code] = names
                    break
        dropped = [
            row_key(name)
            for m in re.finditer(r"\bexcluding\s+([^.;]+)", text, re.I)
            for name in re.split(r",|\band\b", m.group(1).strip(_QUOTE + " "))
        ]
        return {
            code: [name for name in names if row_key(name) not in dropped]
            for code, names in lists.items()
        }

    def fill_loop_lists(self) -> None:
        """Lists that differ by loop item ("one category per screen")."""
        for _, body, items in self.loops():
            for question in body:
                question = self.questions[question.id]
                lists = self.item_lists(question, items)
                if len(lists) < 2:
                    continue
                if question.type in {"grid", "matrix"}:
                    if question.options and "columns" not in _notes(question).lower():
                        self._item_rows(question, items, lists)
                elif question.type in {"single_select", "multi_select"}:
                    self._item_options(question, items, lists)

    def _limits(
        self, entries: dict[object, list[str]], items: list[tuple[str, str]]
    ) -> list[ListCondition]:
        """A condition for each code that not every item lists."""
        return [
            ListCondition(code=code, items=codes)
            for code, codes in entries.items()
            if len(codes) < len(items)
        ]

    def _item_options(
        self, question: Question, items: list[tuple[str, str]], lists: dict[str, list[str]]
    ) -> None:
        from app.services.special_options import is_extra

        union: dict[str, str] = {}
        for names in lists.values():
            for name in names:
                union.setdefault(row_key(name), name)
        own = [o for o in question.options if not is_extra(o) and not _STORE_BRAND.search(o.label)]
        copied = {row_key(o.label) for o in own} <= union.keys() and question.codes_from_file is not True
        if own and not copied:
            return
        listed = self.master(question, list(union.values()))
        where = {
            code: [item for item, names in lists.items() if row_key(label) in map(row_key, names)]
            for code, label in listed
        }
        kept = {str(code) for code, _ in listed}
        options = [
            Option(
                code=code,
                label=label,
                open_text=bool(re.search(r"\(\s*specify", label, re.I)),
                anchor=bool(_STORE_BRAND.search(label) or re.match(r"other\s*\(", label, re.I)),
            )
            for code, label in listed
        ]
        # Reason: brands first, then the store brand and Other, then the question's own extras.
        options.sort(key=lambda o: (o.anchor, o.open_text))
        options += [
            o
            for o in question.options
            if is_extra(o) and str(o.code) not in kept and row_key(o.label) not in union
        ]
        self.put(
            question,
            {"item_rows": self._limits(where, items), "row_condition": None},
            options=options,
            randomize_options=question.randomize_options
            or bool(re.search(r"\brandomi[sz]e\b", _notes(question), re.I))
            or len(options) > 3,
        )

    def _item_rows(
        self, question: Question, items: list[tuple[str, str]], lists: dict[str, list[str]]
    ) -> None:
        text = _notes(question)
        rows = list(question.matrix_items)
        names = {row_key(name) for listed in lists.values() for name in listed}
        excerpt = row_key(question.source_excerpt or "")
        printed = all(row_key(row) in excerpt for row in rows)
        if not printed:
            # Reason: the plan copied another question's whole list; only the brands some
            # item lists can ever be shown.
            rows = [row for row in rows if row_key(row) in names]
        have = {row_key(row) for row in rows}
        if re.search(r"plus private label|always show private label", text, re.I) and not any(
            _STORE_BRAND.search(row) for row in rows
        ):
            store = next(
                (n for listed in lists.values() for n in listed if _STORE_BRAND.search(n)), None
            )
            if store:
                rows.append(store)
                have.add(row_key(store))
        if not have & names:
            return
        where: dict[object, list[str]] = {}
        for index, row in enumerate(rows, start=1):
            found = [i for i, listed in lists.items() if row_key(row) in map(row_key, listed)]
            if found and not _STORE_BRAND.search(row):
                where[index] = found
        spec: dict = {"item_rows": self._limits(where, items)}
        source = self.source_in(text)
        if source:
            # Reason: the plan pointed the rows at a helper variable it could not fill.
            spec["row_condition"] = RowCondition(source=source)
        # Reason: a list of brands is shuffled by house rule; a scale's rows are not touched.
        self.put(question, spec, matrix_items=rows, randomize_options=True)

    # ---------------------------------------------------------------- brands as columns

    _PICKED = re.compile(
        r"show\s+(?P<always>[^.(]+?)\s*\(if aware at (?P<source>\w+)\)\s*\+\s*up to\s+"
        rf"{_COUNT}(?P<rest>[^.]*)",
        re.I,
    )
    _NONE_COLUMN = re.compile(rf"add\s+[{_QUOTE}]([^{_QUOTE}]+)[{_QUOTE}]\s+column", re.I)

    def fill_columns(self) -> None:
        """Brands as columns, chosen for each respondent on least fill."""
        inside = {q.id: items for _, body, items in self.loops() for q in body}
        for question_id in list(self.order):
            question = self.questions[question_id]
            if question.type not in {"grid", "matrix"} or question.options:
                continue
            text = _notes(question)
            asked = self._PICKED.search(text)
            if not asked or asked.group("source") not in self.questions:
                continue
            source = self.questions[asked.group("source")]
            fixed = next(
                (o for o in source.options if row_key(o.label) == row_key(asked.group("always"))),
                None,
            )
            if fixed is None:
                continue
            count = self._count(asked.group(3))
            counts = bool(re.search(r"\(up to \w+ if\b.*?\bshown\)", text, re.I))
            items = inside.get(question_id)
            lists = self.item_lists(question, items) if items else {}
            if items and lists:
                self._columns(question, source, fixed, count, counts, items, lists)
            elif not items:
                self._columns(question, source, fixed, count, counts, None, self._all_lists())

    @staticmethod
    def _count(word: str) -> int:
        return int(word) if word.isdigit() else _NUMBER[word.lower()]

    def _all_lists(self) -> dict[str, list[str]]:
        named = [table for table in self.tables if table.owner not in self.questions]
        return named[0].lists if named else {}

    def _columns(
        self,
        question: Question,
        source: Question,
        fixed: Option,
        count: int,
        counts: bool,
        items: list[tuple[str, str]] | None,
        lists: dict[str, list[str]],
    ) -> None:
        planned = self.variables.get(f"{question.id}_BRANDS")
        asked = {row_key(o.label): o for o in source.options}
        listed = {row_key(name) for names in lists.values() for name in names}
        wanted = [
            v.label for v in (planned.values if planned and items is None else [])
        ] or [o.label for o in source.options if row_key(o.label) in listed]
        brands = [
            asked[row_key(label)]
            for label in dict.fromkeys(wanted)
            if row_key(label) in asked and not asked[row_key(label)].exclusive
        ]
        if len(brands) < 2:
            return
        if fixed not in brands:
            brands.insert(0, fixed)
        loop = next((o.programming.loop for o, b, _ in self.loops() if question in b), None)
        group = loop.source if loop else None
        after = group or source.id
        base = f"{question.id}_BRANDS"
        self.variables.pop(base, None)
        limits: list[ListCondition] = []
        shown: list[ListCondition] = []
        for item, _label in items or [("", "")]:
            pool = [
                brand
                for brand in brands
                if not items or row_key(brand.label) in map(row_key, lists.get(item, []))
            ]
            if not pool:
                continue
            name = f"{base}_{item}" if items else base
            values = []
            for brand in pool:
                prefer = None
                if not items and re.search(r"prioriti[sz]e", _notes(question), re.I):
                    prefer = self._assigned(brand, lists)
                values.append(
                    DerivedValue(
                        code=brand.code,
                        label=brand.label,
                        when=_both(
                            _is(group, item) if items and group else None, _is(source.id, brand.code)
                        ),
                        always=brand is fixed,
                        prefer=None if brand is fixed else prefer,
                    )
                )
            self.variables[name] = DerivedVariable(
                id=name,
                label=f"Brands shown at {question.id}" + (f", {_label}" if items else ""),
                definition=(
                    f"{fixed.label} when aware at {source.id}, and up to {count} other aware "
                    f"brands on least fill" + (f", for {_label}" if items else "")
                    + (f" (one fewer with {fixed.label})" if counts else "")
                ),
                multiple=True,
                after=after,
                values=values,
                assign="least_fill",
                pick=count,
                always_counts=counts,
            )
            only = [item] if items else []
            limits += [ListCondition(code=b.code, items=only, when=_is(name, b.code)) for b in pool]
            shown.append(
                ListCondition(
                    code="", items=only, when=Comparison(op="in", ref=name, value=[b.code for b in pool])
                )
            )
        options = [Option(code=b.code, label=b.label) for b in brands]
        none = self._NONE_COLUMN.search(_notes(question))
        if none:
            label = none.group(1).strip()
            label = label.capitalize() if label.isupper() else label
            options.append(Option(code=99, label=label, exclusive=True, anchor=True))
        text = _notes(question)
        self.put(
            question,
            {
                "item_columns": limits,
                "item_base": shown,
                "option_conditions": [],
                "multiple": True,
                "randomize_columns": True,
            },
            options=options,
            randomize_options=question.randomize_options or "RANDOMIZE" in text.upper(),
        )

    def _assigned(self, brand: Option, lists: dict[str, list[str]]) -> Expr | None:
        """ "PRIORITIZE COMPETITORS IN ASSIGNED CATEGORIES": the brand is in a category given."""
        owner = next((t.owner for t in self.tables if t.lists is lists), None)
        if owner not in self.variables:
            return None
        codes = [
            int(code) if code.isdigit() else code
            for code, names in lists.items()
            if row_key(brand.label) in map(row_key, names)
        ]
        return Comparison(op="in", ref=owner, value=codes) if codes else None

    # ---------------------------------------------------------------- hidden assignments

    def assignments(self) -> None:
        """How many values an assigned variable gives, to whom, and which come first."""
        for variable in list(self.variables.values()):
            if not variable.assign or not variable.values or any(v.when for v in variable.values):
                continue
            text = " ".join([variable.definition, *variable.unresolved])
            codes = {str(v.code) for v in variable.values}
            who = variable.assign_when
            if (
                isinstance(who, Comparison)
                and who.op == "in"
                and isinstance(who.value, list)
                and {str(v) for v in who.value} == codes
            ):
                # Reason: "pick one of the brands aware of at Q7": each brand is open only
                # to those who chose it, not every brand to anyone who chose one.
                values = [
                    v.model_copy(update={"when": _is(who.ref, v.code)}) for v in variable.values
                ]
                self._put_variable(variable, values=values)
                continue
            asked = re.search(
                rf"assign up to {_COUNT}\b[^.\n]*?\bfrom the\b[^.\n(]*\((\w+)\)", text, re.I
            )
            if not asked or not variable.multiple:
                continue
            source = asked.group(2)
            if not codes <= {str(code) for code, _ in self.values_of(source)}:
                continue
            first = re.search(r"\((\w+),\s*([^()]+?)\s+row\)\s*first\b", text, re.I)
            grid = self.questions.get(first.group(1)) if first else None
            row = next(
                (
                    index
                    for index, item in enumerate(grid.matrix_items if grid else [], start=1)
                    if row_key(item) == row_key(first.group(2))
                ),
                None,
            )
            values = [
                v.model_copy(
                    update={
                        "when": _is(source, v.code),
                        "prefer": _is(grid.id, v.code, row) if row else None,
                    }
                )
                for v in variable.values
            ]
            self._put_variable(
                variable, values=values, pick=min(self._count(asked.group(1)), len(values))
            )

    def _put_variable(self, variable: DerivedVariable, **update: object) -> None:
        # Reason: the to-dos asked for exactly what is now programmed.
        kept = [
            note
            for note in variable.unresolved
            if not re.search(r"assign|restrict|brand table", note, re.I)
        ]
        self.variables[variable.id] = variable.model_copy(update={**update, "unresolved": kept})
        self.changed = True

    # ---------------------------------------------------------------- wording

    _INSERT = re.compile(
        rf"[{_QUOTE}]([^{_QUOTE}]+)[{_QUOTE}]\s+if\s+([A-Za-z]+\d\w*)\s*=\s*([\d,\s–-]+)", re.I
    )
    _INSTEAD = re.compile(
        rf"if\s+([A-Za-z]+\d\w*)\s*=\s*(\d+)\s*,?\s*insert\s+[{_QUOTE}]+([^{_QUOTE}]+)[{_QUOTE}]", re.I
    )

    def wording(self) -> None:
        """ "INSERT 'BETTER' IF Q34a=4-5, 'WORSE' IF Q34a=1-2" and "IF Q34=96, INSERT ..."."""
        instead: dict[str, list[PipeChoice]] = {}
        for question_id in self.order:
            for match in self._INSTEAD.finditer(_notes(self.questions[question_id])):
                if match.group(1) in self.questions:
                    instead.setdefault(match.group(1), []).append(
                        PipeChoice(
                            when=_is(match.group(1), int(match.group(2))), text=match.group(3)
                        )
                    )
        for question_id in self.order:
            question = self.questions[question_id]
            spec = question.programming or ProgrammingSpec()
            pipes = [
                pipe.model_copy(update={"choices": instead[pipe.source]})
                if pipe.source in instead and pipe.option is None and not pipe.choices
                else pipe
                for pipe in spec.pipes
            ]
            used = pipes != spec.pipes
            for match in re.finditer(r"\[INSERT:\s*([^\]]+?)\s*\]", question.text, re.I):
                words = [word.strip() for word in match.group(1).split("/")]
                choices = [
                    PipeChoice(
                        when=Comparison(op="in", ref=m.group(2), value=_codes(m.group(3))),
                        text=next(w for w in words if w.lower() == m.group(1).lower()),
                    )
                    for m in self._INSERT.finditer(_notes(question))
                    if m.group(1).lower() in {w.lower() for w in words} and m.group(2) in self.questions
                ]
                taken = {pipe.placeholder for pipe in pipes}
                if len(words) > 1 and len(choices) == len(words) and match.group(0) not in taken:
                    pipes.append(Pipe(placeholder=match.group(0), source="", choices=choices))
            if pipes == spec.pipes:
                continue
            update: dict = {"pipes": pipes}
            if used:
                # Reason: the same wording planned as a whole second version of the question.
                update["text_variants"] = [
                    v
                    for v in spec.text_variants
                    if not any(c.text.lower() in v.text.lower() for p in pipes for c in p.choices)
                ]
            update["unresolved"] = [
                n for n in spec.unresolved if not re.search(r"insert|pipes the selected", n, re.I)
            ]
            self.put(question, update)

    # ---------------------------------------------------------------- loops

    def loop_neighbours(self) -> None:
        """Questions before a loop that insert the loop's own item belong in the loop.

        Reason: "[INSERT CATEGORY]" taken from a select-all question prints every category
        at once; asked per category, as the next question is, it prints one.
        """
        for owner, _, _ in self.loops():
            loop = owner.programming.loop
            if not loop.placeholder or not loop.source:
                continue
            start = self.order.index(owner.id)
            first = start
            while first > 0 and self._inserts(self.questions[self.order[first - 1]], loop):
                first -= 1
            if first == start:
                continue
            ids = self.order[first:start]
            for question_id in ids:
                question = self.questions[question_id]
                pipes = [p for p in question.programming.pipes if p.placeholder != loop.placeholder]
                moved = (
                    loop.model_copy(update={"questions": [*ids[1:], owner.id, *loop.questions]})
                    if question_id == ids[0]
                    else None
                )
                self.put(question, {"pipes": pipes, "loop": moved})
            self.put(owner, {"loop": None})

    def _inserts(self, question: Question, loop: LoopSpec) -> bool:
        spec = question.programming
        return bool(
            spec
            and spec.loop is None
            and loop.placeholder in question.text
            and any(p.placeholder == loop.placeholder and p.source == loop.source for p in spec.pipes)
        )

    def write_in_loops(self) -> None:
        """A write-in whose own answers are the loop's items keeps their wording as items.

        "Top brands for each category: 1 Cooking & Baking Prep brands (e.g., parchment
        paper...)" planned as a loop over the categories bought dropped those lines, so the
        respondent was never told which category a screen was about (P#16126 Q2).
        """
        for question_id in self.order:
            question = self.questions[question_id]
            spec = question.programming or ProgrammingSpec()
            loop = spec.loop
            if (
                question.type != "text"
                or loop is None
                or loop.questions
                or loop.placeholder
                or not loop.source
                or not question.options
            ):
                continue
            codes = [str(option.code) for option in question.options]
            if not set(codes) <= {str(code) for code, _ in self.values_of(loop.source)}:
                continue
            noun = re.search(rf"\bup to {_COUNT}\s+([a-z]+?)s\b", question.instruction or "", re.I)
            self.put(
                question,
                {
                    "loop": None,
                    "row_condition": RowCondition(source=loop.source),
                    "box_label": spec.box_label or (noun.group(2).capitalize() if noun else ""),
                    "unresolved": [
                        n for n in spec.unresolved if not re.search(r"box|text rows|loop", n, re.I)
                    ],
                },
                randomize_options=question.randomize_options or loop.randomize,
            )

    def brand_grids(self) -> None:
        """ "ASK FOR EACH BRAND SELECTED AT Q12: where did you hear about [INSERT BRAND]?".

        One question names one brand, so it is asked once per brand chosen. As a grid the
        title would print every brand and "Other (specify)" would have no box per brand.
        """
        for question_id in self.order:
            question = self.questions[question_id]
            spec = question.programming or ProgrammingSpec()
            asked = re.search(
                r"ask for each \w+ (?:selected|chosen|picked) at (\w+)", _notes(question), re.I
            )
            source = self.questions.get(asked.group(1)) if asked else None
            pipe = next((p for p in spec.pipes if source and p.source == source.id), None)
            if (
                source is None
                or pipe is None
                or spec.loop is not None
                or source.type != "multi_select"
                or question.type not in {"grid", "matrix"}
                or not spec.multiple
                or pipe.placeholder not in question.text
                or not any(o.open_text for o in question.options)
                or not {row_key(i) for i in question.matrix_items}
                <= {row_key(o.label) for o in source.options}
            ):
                continue
            self.put(
                question,
                {
                    "loop": LoopSpec(source=source.id, placeholder=pipe.placeholder),
                    "pipes": [p for p in spec.pipes if p is not pipe],
                    "row_condition": None,
                    "multiple": False,
                    "randomize_columns": False,
                },
                type="multi_select",
                matrix_items=[],
                randomize_options=bool(re.search(r"\brandomi[sz]e\b", _notes(question), re.I)),
            )

    def current_items(self) -> None:
        """Conditions on a "current item" helper become conditions on the loop's own item."""
        for _, body, items in self.loops():
            codes = [code for code, _ in items]
            for question in body:
                question = self.questions[question.id]
                spec = question.programming or ProgrammingSpec()
                kept, limits = [], []
                for condition in spec.option_conditions:
                    when = condition.when
                    if isinstance(when, Comparison) and self._current(when.ref, codes):
                        value = when.value if isinstance(when.value, list) else [when.value]
                        if when.op in {"in", "eq"}:
                            limits.append(
                                ListCondition(code=condition.code, items=[str(v) for v in value])
                            )
                            continue
                    kept.append(condition)
                pipes = [p for p in spec.pipes if not self._current(p.source, codes)]
                if limits or len(pipes) != len(spec.pipes):
                    self.put(
                        question,
                        {
                            "option_conditions": kept,
                            "item_rows": [*spec.item_rows, *limits],
                            "pipes": pipes,
                        },
                    )

    def _current(self, ref: str, codes: list[str]) -> bool:
        variable = self.variables.get(ref)
        return bool(
            variable
            and not variable.assign
            and not any(value.when or value.link_values for value in variable.values)
            and re.search(r"current", f"{variable.id} {variable.definition}", re.I)
            and [str(value.code) for value in variable.values] == codes
        )

    # ---------------------------------------------------------------- one question

    def same_lists(self) -> None:
        """ "SAME LIST AS Q30a" copies the whole list: Don't remember and the shuffle too."""
        for question_id in self.order:
            question = self.questions[question_id]
            found = re.search(r"\bsame list as (\w+)", _notes(question), re.I)
            source = self.questions.get(found.group(1)) if found else None
            if source is None or question.type != source.type or question.codes_from_file:
                continue
            listed = [(str(o.code), o.label) for o in source.options]
            own = [(str(o.code), o.label) for o in question.options]
            missing = [o for o in source.options if (str(o.code), o.label) not in own]
            if own and (not set(own) <= set(listed) or any(not o.exclusive for o in missing)):
                continue
            if not missing and question.randomize_options == source.randomize_options:
                continue
            self.put(
                question,
                options=[o.model_copy(update={"terminate": False}) for o in source.options],
                exclusive_codes=list(source.exclusive_codes),
                randomize_options=source.randomize_options,
            )

    def half_reversed(self) -> None:
        """ "FOR HALF SAMPLE SHOW OPTIONS AS 1-2-3-4-5 AND FOR THE OTHER HALF AS 5-4-3-2-1"."""
        for question_id in self.order:
            question = self.questions[question_id]
            runs = re.findall(r"\d(?:\s*[-–]\s*\d){2,}", _notes(question))
            if (
                len(runs) != 2
                or not re.search(r"\bhalf\b", _notes(question), re.I)
                or re.findall(r"\d", runs[0]) != re.findall(r"\d", runs[1])[::-1]
                or question.type not in {"single_select", "multi_select", "rating"}
            ):
                continue
            name = f"{question.id}_ORDER"
            planned = self.variables.get(name)
            if planned is None:
                at = self.order.index(question.id)
                self.variables[name] = DerivedVariable(
                    id=name,
                    label=f"{question.id} option order",
                    definition=f"Half see {question.id} in the order written, half reversed.",
                    after=self.order[at - 1] if at else None,
                    values=[
                        DerivedValue(code=1, label=runs[0]),
                        DerivedValue(code=2, label=runs[1]),
                    ],
                    assign="least_fill",
                )
            elif len(planned.values) != 2 or not planned.assign:
                continue
            code = self.variables[name].values[1].code
            spec = question.programming or ProgrammingSpec()
            self.put(
                question,
                {
                    "reverse_when": _is(name, code),
                    "unresolved": [n for n in spec.unresolved if "order" not in n.lower()],
                },
            )

    def ticks(self) -> None:
        """A ✓ table on a grid: the boxes of the other cells are not offered."""
        for question_id in self.order:
            question = self.questions[question_id]
            spec = question.programming or ProgrammingSpec()
            if question.type not in {"grid", "matrix"} or not spec.multiple or spec.blocked_cells:
                continue
            for _, rows in _tables(question.source_excerpt or ""):
                heads = [_CODED.match(cell) for cell in rows[0]]
                at = {i: m.group(1) for i, m in enumerate(heads) if m}
                body = rows[1:]
                if (
                    len(at) < 2
                    or [row_key(o.label) for o in question.options]
                    != [row_key(heads[i].group(2)) for i in at]
                    or len(body) != len(question.matrix_items)
                    or not any(_tick(row[i]) for row in body for i in at if i < len(row))
                ):
                    continue
                blocked = [
                    BlockedCells(row=index, columns=[c for i, c in at.items() if not _tick(row[i])])
                    for index, row in enumerate(body, start=1)
                    if all(i < len(row) for i in at)
                ]
                blocked = [cell for cell in blocked if cell.columns]
                if blocked:
                    self.put(
                        question,
                        {
                            "blocked_cells": blocked,
                            "unresolved": [
                                n
                                for n in spec.unresolved
                                if not re.search(
                                    r"✓|always show|each column|specify|None of these|Q1a", n, re.I
                                )
                            ],
                        },
                    )

    def sliders(self) -> None:
        """Statement pairs planned as a plain grid although the notes ask for a slider."""
        from app.engines.decipher_layouts import bipolar_problem

        for question_id in self.order:
            question = self.questions[question_id]
            spec = question.programming or ProgrammingSpec()
            text = _notes(question)
            if (
                question.type in {"grid", "matrix"}
                and not spec.bipolar
                and spec.style is None
                and re.search(r"\bpair\b.*\bslider\b|\bslider\b.*\bstatement a\b", text, re.I)
                and bipolar_problem(question) is None
            ):
                sides = bool(re.search(r"randomi[sz]e[^.]*\bleft\b", text, re.I))
                self.put(
                    question,
                    {
                        "bipolar": True,
                        "random_sides": sides,
                        "unresolved": [
                            n for n in spec.unresolved if not re.search(r"slider|orientation|statement", n, re.I)
                        ],
                    },
                )

    # ---------------------------------------------------------------- result

    def unused(self) -> None:
        """Drop helper variables nothing reads any more now their list is built directly."""
        # Reason: only logic counts; a note or to-do may still mention the helper by name.
        words = {"unresolved", "done_todos", "requested"}
        texts = [
            q.model_dump_json(
                exclude={
                    "source_excerpt": True,
                    "programmer_notes": True,
                    "notes": True,
                    "programming": words,
                }
            )
            for q in self.questions.values()
        ]
        document = self.document
        texts += [document.quotas.model_dump_json() if document.quotas else ""]
        texts += [document.quota_file.model_dump_json() if document.quota_file else ""]
        texts += [r.model_dump_json() for r in [*document.rotations, *document.requests]]
        for name, variable in list(self.variables.items()):
            helper = name.split("_")[0] in self.questions and name.endswith(("_BRANDS", "_CURRENT"))
            left = re.fullmatch(r"(Q\w+?)_ORIENTATION_r?\d+", name)
            slid = left and getattr(self.questions.get(left.group(1)), "programming", None)
            if not (helper or "_CURRENT" in name or (slid and slid.random_sides)):
                continue
            others = [v.model_dump_json(exclude={"definition", "unresolved", "done_todos"}) for k, v in self.variables.items() if k != name]
            word = re.compile(rf"(?<![\w]){re.escape(name)}(?![\w])")
            read = any(word.search(text) for text in [*texts, *others])
            if not read:
                del self.variables[name]
                self.changed = True

    def document_after(self) -> Questionnaire:
        return self.document.model_copy(
            update={
                "questions": [self.questions[i] for i in self.order],
                "derived_variables": list(self.variables.values()),
            }
        )


def with_lists(document: Questionnaire) -> Questionnaire:
    """The questionnaire with the lists, choices and wording its notes point to filled in.

    Args:
        document: Planned questionnaire; it is not changed.

    Returns:
        A completed copy, or the same document when no rule applies.
    """
    if not document.questions or len({q.id for q in document.questions}) != len(document.questions):
        return document  # Reason: repeated ids are reported by the build itself.
    lists = _Lists(document)
    lists.same_lists()
    lists.loop_neighbours()
    lists.write_in_loops()
    lists.brand_grids()
    lists.current_items()
    lists.fill_loop_lists()
    lists.assignments()
    lists.fill_columns()
    lists.wording()
    lists.half_reversed()
    lists.ticks()
    lists.sliders()
    if not lists.changed:
        return document
    lists.unused()
    return lists.document_after()


def _codes(text: str) -> list[int]:
    """ "4-5" or "1, 3" as codes."""
    found: list[int] = []
    for part in re.split(r"[,\s]+", text.strip(" ,-–")):
        ends = [int(n) for n in re.findall(r"\d+", part)]
        if ends:
            found.extend(range(ends[0], ends[-1] + 1))
    return found


__all__ = ["ListTable", "list_tables", "with_lists"]
