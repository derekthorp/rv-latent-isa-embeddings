"""Cross-check decode.render() against `objdump -d -M no-aliases` for every instruction in the given ELFs.
Usage: verify_decoder.py elf [elf ...]   (prints per-ELF mismatch counts and up to 10 examples)"""
import re, subprocess, sys
from decode import decode, render
LINE = re.compile(r"^\s*([0-9a-f]+):\t([0-9a-f ]+)\t(.*)$")
tot = mism = 0; shown = 0
for elf in sys.argv[1:]:
    out = subprocess.run(["riscv64-unknown-elf-objdump","-d","-M","no-aliases",elf],capture_output=True,text=True).stdout
    n = m = 0
    for line in out.splitlines():
        g = LINE.match(line)
        if not g: continue
        pc = int(g.group(1),16); hexs = g.group(2).strip()
        text = g.group(3).split("#")[0]; text = re.sub(r"\s*<[^>]*>", "", text).strip()
        text = re.sub(r"\s+", " ", text)
        if hexs.startswith(".") or not hexs: continue
        word = int(hexs, 16)
        i = decode(word, pc); n += 1
        mine = render(i) if i else "<undecoded>"
        if mine != text:
            m += 1
            if shown < 12: print(f"  MISMATCH {elf.split('/')[-1]} {pc:x}: objdump={text!r} mine={mine!r} raw={hexs}"); shown += 1
    tot += n; mism += m
    print(f"{elf}: {n} insns, {m} mismatches")
print(f"TOTAL {tot} insns, {mism} mismatches")
