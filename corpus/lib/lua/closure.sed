# closure.lua: the "repeat until GC" loop at line 39 allocates small strings until an incremental
# cycle clears a weak table (~12M instructions); force a full collection every 100 iterations.
s/^  local a = A\.\.A\.\.A\.\.A  -- create garbage$/  local a = A..A..A..A; if A % 100 == 99 then collectgarbage() end/
