# constructs_a: first part of constructs.lua (lines 1-299: priorities, operators with constant
# operands, >256-constant tables, table constructors, conditionals). Line numbers are for the
# pinned commit. constructs.lua untrimmed is ~260M instructions on rv32, so it is split in two
# programs and trimmed:
# - the operator/constant test load()s 18 ops x 49 operand pairs x 3 chunks; keep 1 operand (3).
# - the >256-constant chunk (257 float literals, soft-float strtod) is loaded 4 times; keep 1.
s/^  local operand = {3, 100, 5.0, -10, -5.0, 10000, -10000}$/  local operand = {3}/
/^  check("return (1 | (2 or 3))", 1 | 2)$/d
/^  check("return (1 + (2 or 3))", 1 + 2)$/d
/^  check("return (1 << (2 or 3))", 1 << 2)$/d
300,405d
