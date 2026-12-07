/* Host for the Lua corpus programs: run one embedded Lua chunk, return 0 only if it
   completed without error. The chunk text comes from a generated <prog>_chunk.c that
   defines lua_chunk[] / lua_chunk_len / lua_chunk_name. No files are read at runtime. */
#include <stdio.h>
#include <stddef.h>
#include "lua.h"
#include "lauxlib.h"
#include "lualib.h"

extern const char lua_chunk[];
extern const size_t lua_chunk_len;
extern const char lua_chunk_name[];

static int msgh(lua_State *L) {
  const char *m = lua_tostring(L, 1);
  luaL_traceback(L, L, m ? m : "(non-string error)", 1);
  return 1;
}

int main(void) {
  lua_State *L = luaL_newstate();
  if (L == NULL) { puts("cannot create state"); return 2; }
  luaL_openlibs(L);
  /* testes/ conventions: skip non-portable and very long tests, no "not performed" chatter */
  lua_pushboolean(L, 1); lua_setglobal(L, "_port");
  lua_pushboolean(L, 1); lua_setglobal(L, "_soft");
  lua_pushboolean(L, 1); lua_setglobal(L, "_nomsg");
  lua_pushcfunction(L, msgh);
  int status = luaL_loadbuffer(L, lua_chunk, lua_chunk_len, lua_chunk_name);
  if (status == LUA_OK) status = lua_pcall(L, 0, 0, 1);
  if (status != LUA_OK) {
    printf("FAIL %s: %s\n", lua_chunk_name, lua_tostring(L, -1));
    lua_close(L);
    return 1;
  }
  lua_close(L);
  printf("PASS %s\n", lua_chunk_name);
  return 0;
}
