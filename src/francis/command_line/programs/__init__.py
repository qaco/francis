# What the guards know of the programs a command line may run.
from francis.command_line.programs.arguments import arguments as arguments
from francis.command_line.programs.arguments import configuration as configuration
from francis.command_line.programs.arguments import given_options as given_options
from francis.command_line.programs.arguments import given_settings as given_settings
from francis.command_line.programs.arguments import innermost as innermost
from francis.command_line.programs.arguments import nested_texts as nested_texts
from francis.command_line.programs.arguments import normalized_path as normalized_path
from francis.command_line.programs.arguments import (
    only_runs_given_text as only_runs_given_text,
)
from francis.command_line.programs.arguments import operand_indices as operand_indices
from francis.command_line.programs.arguments import option as option
from francis.command_line.programs.arguments import option_value as option_value
from francis.command_line.programs.arguments import replaced_strings as replaced_strings
from francis.command_line.programs.arguments import spelled_option as spelled_option
from francis.command_line.programs.arguments import (
    working_directories as working_directories,
)
from francis.command_line.programs.model import Program as Program
from francis.command_line.programs.model import Writes as Writes
from francis.command_line.programs.table import PROGRAMS as PROGRAMS
