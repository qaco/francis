# Stands for text bash learns only when it runs the command, such as the value of
# a variable neither the line nor the environment sets, or a command substitution's
# output. A word may mix it with known text.
UNKNOWN = "\0"


def shown(text: str) -> str:
    return text.replace(UNKNOWN, "<unknown>")


# The message about a construct francis does not read, built where francis meets
# it, wherever it is then carried (a reading's unsupported, a NotImplementedError,
# an unfollowed alias): whoever receives the message passes it on unchanged.
def unsupported_message(reason: str, text: str) -> str:
    return f"{reason}: {shown(text.strip())[:200]}"
