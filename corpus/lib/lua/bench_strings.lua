-- Synthetic workload: string building, formatting, gsub/gmatch/find, string.rep/byte/char.
-- Results are checked against constants computed on a host Lua 5.5 build.
local function hash(s)   -- FNV-1a over bytes, 32-bit
  local h = 2166136261
  for i = 1, #s do h = ((h ~ s:byte(i)) * 16777619) & 0xffffffff end
  return h
end

-- buffer building with table.concat and string.format
local parts = {}
for i = 1, 120 do parts[#parts + 1] = string.format("%d:%x:%s;", i, i * 31, ("ab"):rep(i % 5)) end
local doc = table.concat(parts)
local hd = hash(doc)
assert(#doc == 1444 and hd == 3023062686, "doc " .. #doc .. " " .. hd)

-- gsub with pattern captures and a function replacement
local up, n1 = doc:gsub("(%d+):(%x+)", function(a, b) return b .. "=" .. a end)
local hu = hash(up)
assert(n1 == 120 and hu == 4037154390, "gsub " .. n1 .. " " .. hu)

-- gmatch word counting into a table
local text = ("the quick brown fox jumps over the lazy dog "):rep(30)
local freq = {}
for w in text:gmatch("%a+") do freq[w] = (freq[w] or 0) + 1 end
assert(freq.the == 60 and freq.fox == 30, "freq")

-- find with plain and pattern search, sub, upper/lower, reverse
local cnt, pos = 0, 1
while true do
  local s, e = string.find(text, "o%a", pos)
  if not s then break end
  cnt = cnt + 1; pos = e + 1
end
assert(cnt == 120, "find " .. cnt)
local r = text:sub(1, 200):upper():reverse():lower()
local hr = hash(r)
assert(hr == 3691421944, "rev " .. hr)

-- naive string concatenation in a loop (creates garbage, exercises GC and interning)
local s = ""
for i = 1, 400 do s = s .. string.char(65 + i % 26) end
local hs = hash(s)
assert(#s == 400 and hs == 757322183, "cat " .. hs)

-- number <-> string conversions
local acc = 0
for i = 1, 150 do acc = acc + tonumber(tostring(i * 3)) + #tostring(i / 8) end
assert(acc == 34684, "conv " .. acc)

-- string.rep with separator, byte/char round trip
local b = { string.byte(("xyz"):rep(30, "-"), 1, -1) }
assert(#b == 119 and string.char(table.unpack(b)) == ("xyz"):rep(30, "-"), "bytes")
print("ok")
