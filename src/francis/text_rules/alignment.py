# How the lines a change writes pair with the lines it replaces, so that a
# change counts only for the breaches it adds.
import itertools

# The least difflib ratio at which a new line of a replaced block rewrites an old one.
_SIMILAR = 0.5

# Bounds on the cost of one replaced block, whatever its size or line lengths: the
# comparisons in all, the old lines each new line is compared with, and the
# characters compared of each line.
_MOST_COMPARED = 2_500
_MOST_REACH = 50
_COMPARED_LENGTH = 200


# The pairs (new index, old index) of a replaced block, increasing in both: a new
# line pairs with its most similar old line, if similar enough, among the next few
# after the last old line paired.
def _rewritten(old: list[str], new: list[str]) -> list[tuple[int, int]]:
    # Deferred, as in new_units, which alone calls this.
    from difflib import get_close_matches

    pairs: list[tuple[int, int]] = []
    first_free = 0
    # Compare each new line with at least the next old line, even past the budget.
    reach = min(_MOST_REACH, max(1, _MOST_COMPARED // max(1, len(new))))
    compared_old = [text[:_COMPARED_LENGTH] for text in old]
    for i, line in enumerate(new):
        compared = line[:_COMPARED_LENGTH]
        # Skip the old lines whose length alone keeps them under _SIMILAR: difflib's
        # ratio is at most 2 * min / sum of the two lengths.
        reachable = [
            j
            for j in range(first_free, min(first_free + reach, len(old)))
            if 2 * min(len(compared_old[j]), len(compared))
            >= _SIMILAR * (len(compared_old[j]) + len(compared))
        ]
        if not reachable:
            continue
        window = [compared_old[j] for j in reachable]
        close = get_close_matches(compared, window, n=1, cutoff=_SIMILAR)
        if close:
            best = reachable[window.index(close[0])]
            first_free = best + 1
            pairs.append((i, best))
    return pairs


# The unit of each line of new_text written over old_text: the index of the old line
# it was, kept, reindented, moved or rewritten in a replaced block; each added line
# gets its own unit, past the old indices. Lines are aligned with patiencediff, whose
# patience method stays fast on a long file that repeats many lines, such as braces.
def new_units(new_text: str, old_text: str) -> list[int]:
    # Deferred: most edits leave every match above the first line they change,
    # and the import costs.
    import patiencediff

    new = [line.strip() for line in new_text.split("\n")]
    old = [line.strip() for line in old_text.split("\n")]
    paired: dict[int, int] = {}
    # patiencediff types its matcher as difflib's, without the type of the lines.
    opcodes = patiencediff.PatienceSequenceMatcher(  # pyright: ignore[reportUnknownMemberType]
        None, old, new
    ).get_opcodes()
    for tag, old_start, old_end, new_start, new_end in opcodes:
        if tag == "equal":
            paired |= dict(
                zip(range(new_start, new_end), range(old_start, old_end), strict=True)
            )
        elif tag == "replace":
            rewrites = _rewritten(old[old_start:old_end], new[new_start:new_end])
            paired |= {new_start + i: old_start + j for i, j in rewrites}
    # An added line equal to a removed one was moved: pair it with that line.
    removed: dict[str, list[int]] = {}
    for j in sorted(set(range(len(old))) - set(paired.values())):
        removed.setdefault(old[j], []).append(j)
    for i, line in enumerate(new):
        if i not in paired and removed.get(line):
            paired[i] = removed[line].pop(0)
    added = itertools.count(len(old))
    return [paired[i] if i in paired else next(added) for i in range(len(new))]
