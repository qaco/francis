# Stands for text bash learns only when it runs the command, such as the value of
# a variable neither the line nor the environment sets, or a command substitution's
# output. A word may mix it with known text.
UNKNOWN = "\0"


def shown(text: str) -> str:
    return text.replace(UNKNOWN, "<unknown>")


def unsupported_message(reason: str, text: str) -> str:
    return f"{reason}: {shown(text.strip())[:200]}"
