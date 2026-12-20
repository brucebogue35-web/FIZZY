#!/bin/sh
# usage: build_rx.sh <zig-target> <outfile> ; run from a dir containing fizzyrx.cpp and RandomX/src
set -e
T=$1; OUT=$2; R=${3:-/tmp/rx}
CC="python3 -m ziglang cc -target $T"
CXX="python3 -m ziglang c++ -target $T"
rm -rf obj && mkdir obj
F="-O3 -DNDEBUG -I$R/src -fPIC -maes"
for f in argon2_ref argon2_core blake2_generator virtual_memory reciprocal; do :; done
$CC $F -c $R/src/argon2_ref.c -o obj/argon2_ref.o
$CC $F -mssse3 -c $R/src/argon2_ssse3.c -o obj/argon2_ssse3.o
$CC $F -mavx2 -c $R/src/argon2_avx2.c -o obj/argon2_avx2.o
$CC $F -c $R/src/argon2_core.c -o obj/argon2_core.o
$CC $F -c $R/src/blake2/blake2b.c -o obj/blake2b.o
$CC $F -c $R/src/reciprocal.c -o obj/reciprocal.o
$CC $F -c $R/src/virtual_memory.c -o obj/virtual_memory.o
for f in aes_hash allocator assembly_generator_x86 blake2_generator bytecode_machine cpu dataset instruction instructions_portable jit_compiler_x86 randomx soft_aes superscalar virtual_machine vm_compiled vm_compiled_light vm_interpreted vm_interpreted_light; do
  $CXX $F -std=c++17 -c $R/src/$f.cpp -o obj/$f.o
done
$CC $F -c $R/src/jit_compiler_x86_static.S -o obj/jit_static.o
$CXX $F -std=c++17 -I$R/src -c fizzyrx.cpp -o obj/fizzyrx.o
$CXX -shared -o $OUT obj/*.o
