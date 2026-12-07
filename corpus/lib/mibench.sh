#!/usr/bin/env bash
# MiBench (embecosm/mibench mirror, third_party/mibench): 16 programs, 22 binaries, "small" inputs.
# Each binary runs on Spike/pk with RUN_ARGS and is checked by CHECK_CMD against the suite's own
# reference output where one exists, else against a SHA-256 recorded from a Spike run that was
# verified independently on the host (how is noted per program below). Native host builds used for
# verification were compiled with clang -ffp-contract=off (with FMA contraction the float programs differ
# in the last digit). Note that pk sends the program's stderr to the same stream as stdout, so
# $STDOUT_PATH holds both.
#
# Port-wide deviations from the upstream Makefiles:
#   -std=gnu89      GCC 16 defaults to C23, which rejects the K&R code (implicit int, old-style defs).
#   reduced inputs  Spike --log-commits + counts.awk runs at roughly 65K user insns/s on this host, so
#                   every binary is cut to about 2-17M user instructions at -Os (typeset, about 85M,
#                   is the exception). Truncated inputs are written by this script to
#                   corpus/build/mibench/inputs/; loop-count cuts are patches in corpus/lib/mibench/patches/.
#   outputs         Programs that write files write to corpus/build/mibench/out/<opt>/ (never third_party/).
#   wrappers        corpus/lib/mibench/: include/ (socket/inet stubs for patricia), stdio_redirect.c
#                   (opens argv[1] as fd 0 for programs that read stdin), gsm_posix_stubs.c
#                   (utime/fchmod/fchown), fixed_time.c (deterministic time() for lout).
#
# Per binary: argv (paths abbreviated: $SRC=third_party/mibench, $IN=corpus/build/mibench/inputs,
# $OUT=corpus/build/mibench/out/<opt>) and check.
#   basicmath        (no args)  patch: 100 cubics (was 18000), 251 isqrt (was 1001), angle steps 5deg / pi/36
#                    check: stdout sha256; Spike output identical to a native host build of the patched source
#   bitcount         15000 (was 75000)
#                    check: stdout sha256; the 7 "Bits:" totals match a Python model of newlib rand() + popcount
#   qsort            $IN/qsort_1500.dat (first 1500 lines of input_small.dat)
#                    check: stdout sha256; sorted lines equal `LC_ALL=C sort` of the input
#   susan_smooth     $SRC/automotive/susan/input_small.pgm $OUT/susan_smooth.out -s -d 2   (-d 2 added: 12M vs 29M insns)
#   susan_edges      $SRC/automotive/susan/input_small.pgm $OUT/susan_edges.out -e
#   susan_corners    $SRC/automotive/susan/input_small.pgm $OUT/susan_corners.out -c
#                    check: sha256 of the output PGM; identical to a native host build
#   dijkstra         $SRC/network/dijkstra/input.dat   patch: 4 path queries (was 20)
#                    check: stdout sha256; identical to a native host build
#   patricia         $IN/patricia_800.udp (first 800 lines of small.udp)   patch: exit(0) instead of exit(1)
#                    check: stdout sha256; identical to a native host build
#   stringsearch     (no args; search_small)
#                    check: stdout sha256; identical to a native host build
#   sha              $IN/text_64k.asc (first 64 KiB of input_small.asc); built with -DLITTLE_ENDIAN (needed,
#                    newlib does not define it and the digest is then wrong)
#                    check: stdout equals the SHA-0 digest computed by an independent Python SHA-0
#   rijndael_enc     $IN/text_64k.asc $OUT/rijndael_enc.out e <256-bit key>
#                    check: sha256 of ciphertext; `openssl enc -d -aes-256-cbc -nopad` with the file's IV
#                    recovers the input
#   rijndael_dec     $OUT/rijndael_enc.out $OUT/rijndael_dec.out d <key>
#                    check: decrypted file equals $IN/text_64k.asc
#   blowfish_enc     e $IN/text_64k.asc $OUT/blowfish_enc.out 1234567890abcdeffedcba0987654321
#                    patch: zero ivec/num (read uninitialized upstream), ukey[32] (was a stack overflow), exit(0)
#                    check: sha256 of ciphertext; `openssl enc -d -bf-cfb` (key = first 8 bytes, repeated)
#                    recovers input + 0xff (bf.c encrypts the EOF marker returned by getc)
#   blowfish_dec     d $OUT/blowfish_enc.out $OUT/blowfish_dec.out <key>
#                    check: first 65536 bytes equal the input, plus sha256 of the whole file
#   crc32            $IN/crc_256k.pcm (first 256 KiB of adpcm/data/small.pcm; upstream runme uses large.pcm)
#                    check: printed CRC and length equal Python zlib.crc32 of the file
#   fft              4 256 (was 4 4096)          check: stdout sha256; identical to a native host build
#   fft_inv          4 256 -i (was 4 8192 -i)    check: stdout sha256; identical to a native host build
#                    (host build links a newlib-compatible rand(), since the inputs come from rand())
#   adpcm_enc        $IN/adpcm_340000.pcm (first 340000 bytes of small.pcm), fed as stdin by stdio_redirect.c
#                    check: first 85000 bytes of stdout equal the first 85000 bytes of the suite's
#                    data/small.adpcm, and sha256 of all of stdout (the rest is the "Final valprev" stderr line)
#   adpcm_dec        $IN/adpcm_85000.adpcm (first 85000 bytes of small.adpcm) as stdin
#                    check: stdout sha256; identical to a native host build
#   gsm_toast        -fps -c $SRC/telecomm/gsm/data/small.au
#                    check: stdout equals the suite's data/correct_small.au.gsm
#   gsm_untoast      -d -fps -c $SRC/telecomm/gsm/data/small.au.run.gsm   (-d because argv[0] is gsm_untoast.elf)
#                    check: stdout equals the suite's data/correct_small.au.run
#   cjpeg            -dct int -progressive -opt $SRC/consumer/jpeg/jpeg-6a/testimg.ppm   (stdout instead of -outfile;
#                    IJG self-test image, smaller than input_small.ppm: 16M vs 28M insns)
#                    check: stdout equals the IJG reference jpeg-6a/testimgp.jpg
#   djpeg            -dct int -ppm $SRC/consumer/jpeg/jpeg-6a/testorig.jpg
#                    check: stdout equals the IJG reference jpeg-6a/testimg.ppm
#   typeset          -I include -D data -F font -C maps -H hyph small.lout   (lout 3.24; runs in
#                    corpus/build/mibench/typeset/ with symlinks to the lout library dirs and a copy of small.lout,
#                    because lout writes lout.li/small.lout.ld next to its input and cwd, and segfaulted when given long
#                    absolute library paths; both cache files are deleted before each run). About 84M insns at -Os,
#                    most of it the fixed cost of loading the doc/tbl packages (an empty document costs 41M).
#                    check: stdout sha256; identical to a native host build (time() fixed to 2000-01-01)
#
# Skipped: consumer/lame, mad, tiff* (large builds, not in scope), office/ghostscript, ispell, rsynth, sphinx,
# security/pgp (large and/or need POSIX terminal/process APIs), telecomm/adpcm timing (uses time() only).
#
# MIBENCH_PROGS="sha crc32 ..." restricts a run to the named binaries (default: all).
source "$(dirname "$0")/../common.sh"
LIB=mibench
SRC="$CORPUS_ROOT/third_party/$LIB"
HERE="$CORPUS_ROOT/corpus/lib/$LIB"
WORK="$CORPUS_ROOT/corpus/build/$LIB"
IN="$WORK/inputs"
COMMIT=$(git -C "$SRC" rev-parse HEAD)
STD=-std=gnu89
AES_KEY=1234567890abcdeffedcba09876543211234567890abcdeffedcba0987654321
BF_KEY=1234567890abcdeffedcba0987654321
builds_reset_lib "$LIB"

# ---- inputs and patched sources (cheap, regenerated every run) ----
mkdir -p "$IN" "$WORK/src"
head -n 1500 "$SRC/automotive/qsort/input_small.dat" > "$IN/qsort_1500.dat"
head -n 800 "$SRC/network/patricia/small.udp" > "$IN/patricia_800.udp"
head -c 65536 "$SRC/security/sha/input_small.asc" > "$IN/text_64k.asc"
head -c 262144 "$SRC/telecomm/adpcm/data/small.pcm" > "$IN/crc_256k.pcm"
head -c 340000 "$SRC/telecomm/adpcm/data/small.pcm" > "$IN/adpcm_340000.pcm"
head -c 85000 "$SRC/telecomm/adpcm/data/small.adpcm" > "$IN/adpcm_85000.adpcm"
patched() {  # patched NAME UPSTREAM_FILE -> path of the patched copy
  local out="$WORK/src/$1/$(basename "$2")"; mkdir -p "$(dirname "$out")"
  patch -s -o "$out" "$2" "$HERE/patches/$1.patch" >&2 || { echo "patch $1 failed" >&2; return 1; }
  echo "$out"
}
P_BASICMATH=$(patched basicmath "$SRC/automotive/basicmath/basicmath_small.c")
P_DIJKSTRA=$(patched dijkstra "$SRC/network/dijkstra/dijkstra_small.c")
P_PATRICIA=$(patched patricia "$SRC/network/patricia/patricia_test.c")
P_BF=$(patched blowfish "$SRC/security/blowfish/bf.c")

# ---- check builders (CHECK_CMD runs in a fresh bash with only $STDOUT_PATH set) ----
chk_sha() { printf '[ "$(shasum -a 256 < "%s" | cut -d" " -f1)" = %s ]' "$1" "$2"; }   # chk_sha FILE HASH
chk_cmp() { printf 'cmp "%s" "%s"' "$1" "$2"; }                                       # chk_cmp FILE REF

# run PROG "ARGV" "CHECK" CC_ARGS...   (@OUT@ in ARGV/CHECK becomes corpus/build/mibench/out/<opt>)
run() {
  local prog="$1" args="$2" check="$3" opt out; shift 3
  if [ -n "${MIBENCH_PROGS:-}" ] && [[ " $MIBENCH_PROGS " != *" $prog "* ]]; then return 0; fi
  for opt in $OPTS; do
    out="$WORK/out/$opt"; mkdir -p "$out"
    already_built "$LIB" "$prog" "$opt" || rm -f "$out/$prog.out"
    RUN_ARGS="${args//@OUT@/$out}" CHECK_CMD="${check//@OUT@/$out}" build_one "$LIB" "$prog" "$opt" "$COMMIT" "$@"
  done
}
# need_output PROG FILE "ARGV": rerun PROG's ELF (untraced) if a later binary needs its output file and it is gone.
need_output() {
  local prog="$1" file="$2" args="$3" opt out
  for opt in $OPTS; do
    out="$WORK/out/$opt"; local f="${file//@OUT@/$out}" elf="$WORK/$opt/$prog.elf"
    if [ ! -s "$f" ] && [ -f "$elf" ]; then
      timeout "$SPIKE_TIMEOUT" spike --isa=rv32imac "$PK32" "$elf" ${args//@OUT@/$out} > /dev/null
    fi
  done
}

# ---- automotive ----
B="$SRC/automotive"
run basicmath "" "$(chk_sha '$STDOUT_PATH' 3718515a7ff449e24c92341ed5cb61a5ce2562be1c7c66488a254332bd8bc038)" \
  $STD -I"$B/basicmath" "$P_BASICMATH" "$B/basicmath/rad2deg.c" "$B/basicmath/cubic.c" "$B/basicmath/isqrt.c"
run bitcount "15000" "$(chk_sha '$STDOUT_PATH' b73c4402d8afc3cb07975597782752588173716237c62f58c2762d5c4f3e9d13)" \
  $STD "$B"/bitcount/{bitcnt_1,bitcnt_2,bitcnt_3,bitcnt_4,bitcnts,bitfiles,bitstrng,bstr_i}.c
run qsort "$IN/qsort_1500.dat" "$(chk_sha '$STDOUT_PATH' caad817015b0bf25a04ed8c8843597146fc3faad541582ce0db3d86246261b7c)" \
  $STD "$B/qsort/qsort_small.c"
run susan_smooth "$B/susan/input_small.pgm @OUT@/susan_smooth.out -s -d 2" \
  "$(chk_sha @OUT@/susan_smooth.out c13cb393028e662aeba953927d292c47eff7d119bc1ce6b8a90aef43d3cfdd4b)" $STD "$B/susan/susan.c"
run susan_edges "$B/susan/input_small.pgm @OUT@/susan_edges.out -e" \
  "$(chk_sha @OUT@/susan_edges.out 9192c724d47c3432a11a1bbc01b86b8699d141868e3f81567051c1d02b5474a0)" $STD "$B/susan/susan.c"
run susan_corners "$B/susan/input_small.pgm @OUT@/susan_corners.out -c" \
  "$(chk_sha @OUT@/susan_corners.out ca4cfc6d5b11548a90e107d2b44577550aed5f66b4a92960b72dbea057e6c95d)" $STD "$B/susan/susan.c"

# ---- network ----
N="$SRC/network"
run dijkstra "$N/dijkstra/input.dat" "$(chk_sha '$STDOUT_PATH' 41ded33cb379fc3145be410e38909491252a89d3529610c14f439f8d359816b5)" \
  $STD "$P_DIJKSTRA"
run patricia "$IN/patricia_800.udp" "$(chk_sha '$STDOUT_PATH' a3caaa09cfcb9602fa79eb9e446999b92e8bfbf59171f824eb8a52e2b2b3501b)" \
  $STD -I"$HERE/include" -I"$N/patricia" "$N/patricia/patricia.c" "$P_PATRICIA"

# ---- office ----
O="$SRC/office/stringsearch"
run stringsearch "" "$(chk_sha '$STDOUT_PATH' 17b43f05792f9286d963bd61079aea6c9b653b6df520b4e5b2e85b6f2d038bf8)" \
  $STD "$O/bmhasrch.c" "$O/bmhisrch.c" "$O/bmhsrch.c" "$O/pbmsrch_small.c"

# ---- security ----
S="$SRC/security"
run sha "$IN/text_64k.asc" '[ "$(cat "$STDOUT_PATH")" = "1d2877c1 9539e969 8ba0d061 cb6942ea ea3ad824" ]' \
  $STD -DLITTLE_ENDIAN "$S/sha/sha.c" "$S/sha/sha_driver.c"
run rijndael_enc "$IN/text_64k.asc @OUT@/rijndael_enc.out e $AES_KEY" \
  "$(chk_sha @OUT@/rijndael_enc.out 7e195c21b3feda7ff768b0d39aeef0fd249105dcfd925d4fe921aeab3bf641c6)" \
  $STD "$S/rijndael/aes.c" "$S/rijndael/aesxam.c"
need_output rijndael_enc @OUT@/rijndael_enc.out "$IN/text_64k.asc @OUT@/rijndael_enc.out e $AES_KEY"
run rijndael_dec "@OUT@/rijndael_enc.out @OUT@/rijndael_dec.out d $AES_KEY" "$(chk_cmp @OUT@/rijndael_dec.out "$IN/text_64k.asc")" \
  $STD "$S/rijndael/aes.c" "$S/rijndael/aesxam.c"
BFSRC=("$P_BF" "$S"/blowfish/{bf_skey,bf_ecb,bf_enc,bf_cbc,bf_cfb64,bf_ofb64}.c)
run blowfish_enc "e $IN/text_64k.asc @OUT@/blowfish_enc.out $BF_KEY" \
  "$(chk_sha @OUT@/blowfish_enc.out e0059785f2685111234189105abbc7f39c7f235f871e2961d3f61f961c69ef9f)" \
  $STD -I"$S/blowfish" "${BFSRC[@]}"
need_output blowfish_enc @OUT@/blowfish_enc.out "e $IN/text_64k.asc @OUT@/blowfish_enc.out $BF_KEY"
run blowfish_dec "d @OUT@/blowfish_enc.out @OUT@/blowfish_dec.out $BF_KEY" \
  "head -c 65536 @OUT@/blowfish_dec.out | cmp - $IN/text_64k.asc && $(chk_sha @OUT@/blowfish_dec.out 7f0e140eca35593a661484f95e44fbb611f8a1e805437cf5248559267d3178f6)" \
  $STD -I"$S/blowfish" "${BFSRC[@]}"

# ---- telecomm ----
T="$SRC/telecomm"
run crc32 "$IN/crc_256k.pcm" '[ "$(awk '"'"'{print $1, $2}'"'"' "$STDOUT_PATH")" = "281D0EBA 262144" ]' \
  $STD "$T/CRC32/crc_32.c"
run fft "4 256" "$(chk_sha '$STDOUT_PATH' 4b22d3ff2f02187a7376a92a800496b8c44575da55321a994789601c27483704)" \
  $STD "$T/FFT/main.c" "$T/FFT/fftmisc.c" "$T/FFT/fourierf.c"
run fft_inv "4 256 -i" "$(chk_sha '$STDOUT_PATH' 89ccad738e871505f80a425b29e010c8839185b8c8427c73c8085690b71a4da2)" \
  $STD "$T/FFT/main.c" "$T/FFT/fftmisc.c" "$T/FFT/fourierf.c"
head -c 85000 "$T/adpcm/data/small.adpcm" > "$IN/adpcm_ref_enc_85000.adpcm"   # reference: suite's own encoder output
run adpcm_enc "$IN/adpcm_340000.pcm" \
  "head -c 85000 \"\$STDOUT_PATH\" | cmp - $IN/adpcm_ref_enc_85000.adpcm && $(chk_sha '$STDOUT_PATH' 7ea3209184aa2aca1190f8f1f43af3e132c4cdf6ce94398f76baeacefbcac5da)" \
  $STD -Dmain=mb_main "$T/adpcm/src/rawcaudio.c" "$T/adpcm/src/adpcm.c" "$HERE/stdio_redirect.c"
run adpcm_dec "$IN/adpcm_85000.adpcm" "$(chk_sha '$STDOUT_PATH' 4bb188acb8522c4c5e4a822141646c3e6125ee58259dec3c3bad6455d3f62d2e)" \
  $STD -Dmain=mb_main "$T/adpcm/src/rawdaudio.c" "$T/adpcm/src/adpcm.c" "$HERE/stdio_redirect.c"
G="$T/gsm"
GSMSRC=("$G"/src/{add,code,debug,decode,long_term,lpc,preprocess,rpe,gsm_destroy,gsm_decode,gsm_encode,gsm_explode,gsm_implode,gsm_create,gsm_print,gsm_option,short_term,table,toast,toast_lin,toast_ulaw,toast_alaw,toast_audio}.c "$HERE/gsm_posix_stubs.c")
GSMFLAGS=($STD -DSASR -DSTUPID_COMPILER -DNeedFunctionPrototypes=1 -I"$G/inc")
run gsm_toast "-fps -c $G/data/small.au" "$(chk_cmp '$STDOUT_PATH' "$G/data/correct_small.au.gsm")" "${GSMFLAGS[@]}" "${GSMSRC[@]}"
run gsm_untoast "-d -fps -c $G/data/small.au.run.gsm" "$(chk_cmp '$STDOUT_PATH' "$G/data/correct_small.au.run")" "${GSMFLAGS[@]}" "${GSMSRC[@]}"

# ---- consumer ----
J="$SRC/consumer/jpeg/jpeg-6a"
JLIB=("$J"/{jcapimin,jcapistd,jctrans,jcparam,jdatadst,jcinit,jcmaster,jcmarker,jcmainct,jcprepct,jccoefct,jccolor,jcsample,jchuff,jcphuff,jcdctmgr,jfdctfst,jfdctflt,jfdctint,jdapimin,jdapistd,jdtrans,jdatasrc,jdmaster,jdinput,jdmarker,jdhuff,jdphuff,jdmainct,jdcoefct,jdpostct,jddctmgr,jidctfst,jidctflt,jidctint,jidctred,jdsample,jdcolor,jquant1,jquant2,jdmerge,jcomapi,jutils,jerror,jmemmgr,jmemnobs}.c)
run cjpeg "-dct int -progressive -opt $J/testimg.ppm" "$(chk_cmp '$STDOUT_PATH' "$J/testimgp.jpg")" \
  $STD -I"$J" "$J"/{cjpeg,rdppm,rdgif,rdtarga,rdrle,rdbmp,rdswitch,cdjpeg}.c "${JLIB[@]}"
run djpeg "-dct int -ppm $J/testorig.jpg" "$(chk_cmp '$STDOUT_PATH' "$J/testimg.ppm")" \
  $STD -I"$J" "$J"/{djpeg,wrppm,wrgif,wrtarga,wrrle,wrbmp,rdcolmap,cdjpeg}.c "${JLIB[@]}"
LOUT="$SRC/consumer/typeset/lout-3.24"
TS="$WORK/typeset"; mkdir -p "$TS"
for d in include data font maps hyph; do ln -sfn "$LOUT/$d" "$TS/$d"; done
cp "$SRC/consumer/typeset/small.lout" "$TS/small.lout"
LOUTFLAGS=($STD -DOS_UNIX=1 -DOS_DOS=0 -DOS_MAC=0 -DDB_FIX=0 -DUSE_STAT=1 -DSAFE_DFT=0 -DCOLLATE=1
  '-DLIB_DIR="lib"' '-DFONT_DIR="font"' '-DMAPS_DIR="maps"' '-DINCL_DIR="include"' '-DDATA_DIR="data"'
  '-DHYPH_DIR="hyph"' '-DLOCALE_DIR="locale"' -DCHAR_IN=1 -DCHAR_OUT=0 -DLOCALE_ON=0 -DASSERT_ON=1 -DDEBUG_ON=0
  -DPDF_COMPRESSION=0)
for opt in $OPTS; do   # one opt at a time: lout's cross-reference caches must be cleared before every run
  ( cd "$TS" && rm -f lout.li small.lout.ld && OPTS=$opt &&
    run typeset "-I include -D data -F font -C maps -H hyph small.lout" \
      "$(chk_sha '$STDOUT_PATH' e4fd1e0e0cb7bdc3c8d7ed53f9ae5d8589464640a94fc2a7f5f58c7009fe98a6)" \
      "${LOUTFLAGS[@]}" "$LOUT"/z{01..51}.c "$HERE/fixed_time.c" )
done
