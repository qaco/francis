# Reading a shell command line as bash reads it, and what its words name.
from francis.command_line.shell.command import Reading as Reading
from francis.command_line.shell.command import SimpleCommand as SimpleCommand
from francis.command_line.shell.command import Suffix as Suffix
from francis.command_line.shell.command import program_name as program_name
from francis.command_line.shell.paths import any_unknown as any_unknown
from francis.command_line.shell.paths import expanded_paths as expanded_paths
from francis.command_line.shell.paths import globbed_paths as globbed_paths
from francis.command_line.shell.paths import is_directory as is_directory
from francis.command_line.shell.paths import named_paths as named_paths
from francis.command_line.shell.reader import SET_BY_CD as SET_BY_CD
from francis.command_line.shell.reader import lead_positions as lead_positions
from francis.command_line.shell.reader import read as read
from francis.command_line.shell.reader import run_positions as run_positions
from francis.command_line.shell.words import expanded_words as expanded_words
from francis.command_line.shell.words import word_node as word_node
