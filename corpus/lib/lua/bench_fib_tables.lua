-- Synthetic workload: recursion, closures, integer arithmetic, table-heavy loops.
-- Every result is compared with a constant computed on a host Lua 5.5 build;
-- any mismatch raises an error, so the host main returns non-zero.
local function fib(n) if n < 2 then return n end return fib(n - 1) + fib(n - 2) end
assert(fib(16) == 987, "fib")

-- Ackermann-style deep recursion (bounded)
local function ack(m, n)
  if m == 0 then return n + 1 end
  if n == 0 then return ack(m - 1, 1) end
  return ack(m - 1, ack(m, n - 1))
end
assert(ack(2, 3) == 9 and ack(3, 3) == 61, "ack")

-- sieve of Eratosthenes in an array part
local function sieve(n)
  local comp, count = {}, 0
  for i = 2, n do
    if not comp[i] then
      count = count + 1
      for j = i * i, n, i do comp[j] = true end
    end
  end
  return count
end
assert(sieve(2000) == 303, "sieve")

-- hash-part tables: string keys, insertion, update, deletion, pairs traversal
local h = {}
for i = 1, 600 do h["k" .. (i * 7919 % 601)] = i end
for i = 1, 600, 3 do h["k" .. i] = nil end
local sum, n = 0, 0
for k, v in pairs(h) do sum = (sum + v * #k) % 1000003; n = n + 1 end
assert(n == 400 and sum == 457711, "hash " .. n .. " " .. sum)

-- objects with metatables and method calls
local Vec = {}
Vec.__index = Vec
function Vec.new(x, y) return setmetatable({x = x, y = y}, Vec) end
function Vec.__add(a, b) return Vec.new(a.x + b.x, a.y + b.y) end
function Vec:dot(o) return self.x * o.x + self.y * o.y end
local acc = Vec.new(0, 0)
for i = 1, 200 do acc = acc + Vec.new(i % 17, i % 13) end
assert(acc.x == 1587 and acc.y == 1185 and acc:dot(Vec.new(1, 2)) == 1587 + 2 * 1185, "vec")

-- linear congruential checksum over a 2D table (integer ops, 64-bit wrap)
local grid, seed = {}, 12345
for i = 1, 30 do
  local row = {}
  for j = 1, 30 do seed = (seed * 6364136223846793005 + 1442695040888963407); row[j] = (seed >> 33) % 1000 end
  grid[i] = row
end
local cs = 0
for i = 1, 30 do for j = 1, 30 do cs = (cs * 31 + grid[i][j] * (i ~ j)) & 0xffffffff end end
assert(cs == 91701106, "grid " .. cs)

-- closures / upvalues
local function counter() local c = 0; return function(k) c = c + k; return c end end
local cnt = counter()
for i = 1, 1000 do cnt(i & 7) end
assert(cnt(0) == 3500, "counter")

-- table.insert/remove/concat/sort on small arrays
local q = {}
for i = 1, 150 do table.insert(q, (i * 37) % 101) end
for i = 1, 30 do table.remove(q, 1) end
table.sort(q)
assert(#q == 120 and q[1] == 0 and q[120] == 100, "q")
local s = table.concat(q, ",", 1, 10)
assert(s == "0,1,2,2,3,4,5,6,7,8", "concat " .. s)
print("ok")
