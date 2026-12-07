# Reduce a Spike --log-commits stream to two count tables.
# Input lines look like:   core   0: 0 0x000100ea (0x058a) x11 0x00000000
#   $3 = privilege level (0 = user), $4 = pc, $5 = (encoding); a 16-bit encoding prints as 4 hex digits.
# Output (to OUT.pc.tsv and OUT.edge.tsv, OUT passed with -v out=...):
#   pc.tsv:   pc  len  count            one row per executed instruction address
#   edge.tsv: from  to  count           one row per non-fall-through transition (taken branches, jumps, returns)
# Commits with privilege level <= maxpriv are counted (default 0: user mode only, so pk boot and
# syscall handling are dropped). Pass -v maxpriv=3 for bare-metal images that run in M mode.
function hex(s,   i, c, v) { v = 0; s = tolower(s); sub(/^0x/, "", s)
  for (i = 1; i <= length(s); i++) { c = index("0123456789abcdef", substr(s, i, 1)) - 1; v = v * 16 + c }
  return v }
$1 == "core" && $3 <= maxpriv + 0 {   # only Spike commit lines; a program's own stderr shares this stream
  pc = $4; enc = $5; len = (length(enc) <= 8) ? 2 : 4   # "(0x058a)" is 8 chars
  cnt[pc]++; plen[pc] = len
  if (!(pc in hv)) hv[pc] = hex(pc)        # memoized: addresses repeat, hex parsing is the hot path
  if (prev != "" && hv[pc] != prevnext) edge[prev "\t" pc]++
  prev = pc; prevnext = hv[pc] + len
}
END {
  for (p in cnt) printf "%s\t%d\t%d\n", p, plen[p], cnt[p] | ("sort > " out ".pc.tsv")
  for (e in edge) printf "%s\t%d\n", e, edge[e] | ("sort > " out ".edge.tsv")
}
