# Record in bash-words.json the words bash passes to printf for random command lines,
# which test_words_are_read_as_bash_reads_them compares with the reader's words.
import json
import random
import subprocess
from pathlib import Path

# Values on which word splitting acts: a double blank, an empty value, blanks
# at both ends.
_PREFIX = "x='a  b'; y=; z=' c '; "


def _word(generator: random.Random) -> str:
    pieces = [
        lambda: generator.choice(["a", "b1", "-x", "./p", "c.d", "e_f", "@g"]),
        lambda: "'" + generator.choice(["a b", "$x", "\\n", '"', "{a,b}", ""]) + "'",
        lambda: '"' + generator.choice(["a b", "$x", "${y}", "\\$x", "'", ""]) + '"',
        lambda: "$'" + generator.choice(["c", ""]) + "'",
        # In braces: text glued after `$x` would extend the name to a variable that the
        # reader takes as unknown and bash as empty.
        lambda: generator.choice(["${x}", "${y}", "${z}"]),
        lambda: generator.choice(["{a,b}", "{p,{q,r}}", "{,c}", "{d}"]),
    ]
    # An escape only starts a word and never escapes a blank or `$`: the reader
    # misreads those, as test_escaped_sign_set_apart in test_shell.py shows.
    escape = "\\" + generator.choice(["'", '"', "a", "{"])
    glued = "".join(generator.choice(pieces)() for _ in range(generator.randint(1, 3)))
    return escape + glued if generator.random() < 0.2 else glued


# Without the word `w`, printf would print the same for no words as for one empty word.
def main() -> None:
    generator = random.Random(1)
    lines = [
        _PREFIX + "printf '%s\\0' w " + " ".join(_word(generator) for _ in range(3))
        for _ in range(300)
    ]
    script = "".join(f"{line}; printf 'END\\0'\n" for line in lines)
    bash = ["bash", "--norc", "--noprofile"]
    output = subprocess.run(
        bash, input=script.encode(), capture_output=True, check=True
    ).stdout.decode()
    printed = output.split("END\0")[:-1]
    assert len(printed) == len(lines), f"bash printed {len(printed)} lines"
    version = subprocess.run(
        [*bash, "-c", "echo $BASH_VERSION"], capture_output=True, text=True, check=True
    ).stdout.strip()
    cases = [
        {"line": line, "words": words.split("\0")[1:-1]}
        for line, words in zip(lines, printed, strict=True)
    ]
    recorded = {"bash": version, "cases": cases}
    path = Path(__file__).parent / "bash-words.json"
    path.write_text(json.dumps(recorded, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
