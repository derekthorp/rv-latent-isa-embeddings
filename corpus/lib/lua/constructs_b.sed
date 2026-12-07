# constructs_b: header of constructs.lua (lines 1-13, defines checkload) plus lines 300-406
# (nil/false folding, short-circuit codegen over generated boolean expressions, syntax errors).
# Trimmed: level-3 short-circuit combinations load() tens of thousands of chunks; use level 2.
14,299d
s/^local level = _soft and 3 or 4$/local level = _soft and 2 or 4/
