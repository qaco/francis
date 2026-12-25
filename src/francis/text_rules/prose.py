# The prose of a Markdown text, which the rules of a prose language read.
import re


# The lines with their code blanked, so a prose rule reads prose alone at its place:
# a code block line, fenced or indented, becomes empty, and an inline code span
# becomes as many spaces.
def prose_lines(lines: list[str]) -> list[str]:
    # Deferred: only prose needs it, and the import costs.
    from markdown_it import MarkdownIt

    code: set[int] = set()
    # Skip inline parsing, which takes time: the regex below blanks inline code spans.
    parser = MarkdownIt("commonmark").disable(["inline", "text_join"])
    for token in parser.parse("\n".join(lines)):
        if token.type in ("code_block", "fence") and token.map is not None:
            code.update(range(*token.map))
    return [
        ""
        if number in code
        else re.sub(r"(`+).+?\1", lambda span: " " * len(span[0]), line)
        for number, line in enumerate(lines)
    ]
