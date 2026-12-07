/* MiBench port: argv-driven stdin/stdout redirection for programs that only use fds 0/1
 * (adpcm rawcaudio/rawdaudio, gsm toast/untoast -c). build_one cannot redirect the program's
 * stdin, so the original main is compiled as mb_main (-Dmain=mb_main) and this main reopens
 * fd 0 from argv[1] before calling it.  pk hands out the lowest free fd, so close(0)+open()
 * lands on fd 0.  Remaining argv entries are passed through to mb_main (argv[1] removed).
 */
#undef main
#include <fcntl.h>
#include <unistd.h>
#include <stdio.h>
int mb_main(int argc, char **argv);
int main(int argc, char **argv)
{
  if (argc < 2) { fprintf(stderr, "usage: %s <stdin-file> [args...]\n", argv[0]); return 2; }
  close(0);
  if (open(argv[1], O_RDONLY) != 0) { fprintf(stderr, "cannot open %s on fd 0\n", argv[1]); return 2; }
  argv[1] = argv[0];
  return mb_main(argc - 1, argv + 1);
}
