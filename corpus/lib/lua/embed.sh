#!/usr/bin/env bash
# embed.sh NAME IN.lua... > OUT.c : concatenate Lua sources into one C string constant.
name="$1"; shift
printf '#include <stddef.h>\nconst char lua_chunk_name[] = "=%s";\nconst char lua_chunk[] = {\n' "$name"
cat "$@" | od -An -v -tx1 | sed -e 's/  */ /g' -e 's/^ //' -e '/^$/d' -e 's/\([0-9a-f][0-9a-f]\)/0x\1,/g'
printf '0x00};\nconst size_t lua_chunk_len = sizeof(lua_chunk) - 1;\n'
