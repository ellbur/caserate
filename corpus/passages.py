"""Cuts a case into the passages that both indices show. The embeddings index has one vector for each,
so any change here means paying to embed the corpus again."""
import re

MAX_WORDS = 250
ABBREVIATION = re.compile(
    r"(?:\b(?:[A-Za-z]|vs|cf|[Ii]d|[Ss]ee|Mass|App|Ct|Supp|Stat|Const|amend|art|cl|cert|[Nn]os?|pp|par|Rev|Ed|Sess"
    r"|Mr|Mrs|Ms|Dr|Jr|Sr|St|Inc|Co|Corp|Ltd|Ass'n|Dep't|Bd|Comm'n|Dist|Cir|Crim|Civ|Evid|Proc|Reg|Doc|Gen|Prof)"
    r"|\d[a-z]{1,2})\.$")


def words(text):
    return len(text.split())


def split_long(text, start, end):
    """Cut a paragraph into roughly equal pieces of at most MAX_WORDS, at sentence ends where possible."""
    if words(text[start:end]) <= MAX_WORDS:
        return [(start, end)]
    middle = (start + end) // 2
    spaces = [m for m in re.finditer(r"\s+", text[start:end]) if 0 < m.start() and m.end() < end - start]
    ends = [m for m in spaces
            if re.search(r"[.?!][\"'”’)\]]*$", text[start:start + m.start()][-6:])
            and re.match(r"[\"'“‘(\[]*[A-Z]", text[start + m.end():end][:4])
            and not ABBREVIATION.search(text[start:start + m.start()][-12:])]
    # Ignore sentence ends that would leave a sliver.
    ends = [m for m in ends if (end - start) * .2 < m.start() < (end - start) * .8]
    cut = min(ends or spaces, key=lambda m: abs(start + m.start() - middle))
    return split_long(text, start, start + cut.start()) + split_long(text, start + cut.end(), end)


def passages(text, sections):
    """Cut a case into (start, end, section) passages: whole paragraphs, joined while they stay short.

    A passage never mixes a majority with a dissent, or the opinion with a footnote.
    """
    found = []
    bounds = sorted(sections) + [[len(text), None]]
    for (start, section), (stop, _) in zip(bounds, bounds[1:]):
        current = None
        for m in re.finditer(r"[^\n]*\S", text[start:stop]):
            lead = len(m[0]) - len(m[0].lstrip())
            for a, b in split_long(text, start + m.start() + lead, start + m.end()):
                if current and words(text[current[0]:b]) <= MAX_WORDS:
                    current = (current[0], b)
                else:
                    if current:
                        found.append((*current, section))
                    current = (a, b)
        if current:
            found.append((*current, section))
    return found
