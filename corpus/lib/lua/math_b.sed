# math_b: helper definitions (lines 1-87) plus the second part of math.lua (lines 584-901: very small numbers, float modulo,
# ldexp/frexp, floor/ceil, max/min, NaN, random API).
# Trimmed: 2^i % 3 up to 2^1023 runs soft-float fmod on huge exponents; stop at i < 64.
# Dropped 902-1152: statistical tests of math.random bit balance and tostring/tonumber round
# trips over random floats and every power of two (~700M instructions on soft-float rv32).
88,583d
s/^  while 2^i < math.huge do$/  while i < 64 do/
902,1152d
