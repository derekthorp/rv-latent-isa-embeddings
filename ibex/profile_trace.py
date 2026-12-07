#!/usr/bin/env python3
"""Reduce an Ibex instruction trace to a per-PC cycle profile (week 7, per-site measurement).

Reads the tracer's log (ibex_tracer.sv: time, cycle, pc, instruction word, mnemonic, operands, register
and memory contents, tab-separated) from a file or a FIFO and keeps nothing but one row per
(pc, instruction word, mnemonic): retirements and cycles. A retirement is charged the cycles since the
previous retirement, so a stall (load, multiply, a taken branch's refill, a fetch wait) lands on the
instruction that waited to retire. With fusion a PC can retire both as the fused pair and as its first
half; the instruction word and mnemonic keep the two apart.

Only the timed region is counted, the one the hardware counters cover (ibex/sw/embench/boardsupport.c):
from the retirement of `csrw mcountinhibit, zero` in start_trigger to the retirement of the next write
to mcountinhibit in stop_trigger. The header line records the window's cycle and retirement totals, which
ibex/run-embench.sh checks against mcycle and minstret.

usage: profile_trace.py TRACE OUT.tsv      (TRACE may be a named pipe)
"""
import sys
from collections import defaultdict


def main():
    src, out = sys.argv[1], sys.argv[2]
    n = defaultdict(int); cyc = defaultdict(int)
    state = 0            # 0 before the window, 1 inside, 2 after
    prev = start = stop = 0; rets = 0
    with open(src, "r", errors="replace") as f:
        f.readline()     # column header
        for line in f:
            p = line.split("\t", 6)
            if len(p) < 5:
                continue
            if state == 1:
                c = int(p[1]); key = (p[2], p[3], p[4])
                n[key] += 1; cyc[key] += c - prev; prev = c; rets += 1
                if p[4] == "csrrw" and p[5].startswith("x0,mcountinhibit,"):
                    stop = c; state = 2
            elif state == 0 and p[4] == "csrrw" and p[5] == "x0,mcountinhibit,x0":
                start = prev = int(p[1]); state = 1
            # state 2: keep draining so the simulator never blocks on a full pipe
    with open(out, "w") as f:
        f.write(f"# window_cycles={stop - start}\twindow_retired={rets}\tcomplete={int(state == 2)}\n")
        f.write("pc\tinsn\tmnemonic\tretired\tcycles\n")
        for k in sorted(n):
            f.write(f"{k[0]}\t{k[1]}\t{k[2]}\t{n[k]}\t{cyc[k]}\n")


if __name__ == "__main__":
    main()
