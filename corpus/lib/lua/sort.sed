# sort.lua (line numbers are for the pinned commit). Untrimmed ~170M instructions; trimmed ~7M:
# - 91-92, 95-96: unpack({}, i, 2^31-1) on a 32-bit int target asks lua_checkstack for ~2^31
#   slots; the failed allocation triggers an emergency full GC each time (~6M instructions).
# - 5000-element sorts of soft-float doubles; use 100 elements.
# - 289-292: drop the 5- and 6-element permutation sorts (120 and 720 sorts each).
91,92d
95,96d
s/^if _soft then limit = 5000 end$/if _soft then limit = 100 end/
289,292d
