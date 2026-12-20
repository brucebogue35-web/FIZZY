/* FIZZYHASH v1 - CPU-oriented memory-hard PoW hash.
 * 2 MiB scratchpad per hash, 65536 dependent random read/modify/write rounds
 * with data-dependent branches and 64-bit multiplies. Assumes little-endian CPU.
 * Build: see build.sh / build.bat */
#include <stdint.h>
#include <string.h>
#include <stdlib.h>

#ifdef _WIN32
#define EXPORT __declspec(dllexport)
#else
#define EXPORT __attribute__((visibility("default")))
#endif

#define PAD_WORDS (1u << 18)
#define MASK (PAD_WORDS - 1)
#define ROUNDS 65536u

static const uint32_t K[64] = {
0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};

static inline uint32_t ror(uint32_t x, int n) { return (x >> n) | (x << (32 - n)); }

static void sha_block(uint32_t h[8], const uint8_t *p) {
    uint32_t w[64];
    for (int i = 0; i < 16; i++)
        w[i] = ((uint32_t)p[4*i] << 24) | ((uint32_t)p[4*i+1] << 16) | ((uint32_t)p[4*i+2] << 8) | p[4*i+3];
    for (int i = 16; i < 64; i++) {
        uint32_t s0 = ror(w[i-15],7) ^ ror(w[i-15],18) ^ (w[i-15] >> 3);
        uint32_t s1 = ror(w[i-2],17) ^ ror(w[i-2],19) ^ (w[i-2] >> 10);
        w[i] = w[i-16] + s0 + w[i-7] + s1;
    }
    uint32_t a=h[0],b=h[1],c=h[2],d=h[3],e=h[4],f=h[5],g=h[6],hh=h[7];
    for (int i = 0; i < 64; i++) {
        uint32_t S1 = ror(e,6) ^ ror(e,11) ^ ror(e,25);
        uint32_t ch = (e & f) ^ (~e & g);
        uint32_t t1 = hh + S1 + ch + K[i] + w[i];
        uint32_t S0 = ror(a,2) ^ ror(a,13) ^ ror(a,22);
        uint32_t mj = (a & b) ^ (a & c) ^ (b & c);
        uint32_t t2 = S0 + mj;
        hh = g; g = f; f = e; e = d + t1; d = c; c = b; b = a; a = t1 + t2;
    }
    h[0]+=a; h[1]+=b; h[2]+=c; h[3]+=d; h[4]+=e; h[5]+=f; h[6]+=g; h[7]+=hh;
}

static void sha256(const uint8_t *m, size_t n, uint8_t out[32]) {
    uint32_t h[8] = {0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19};
    size_t i = 0;
    for (; i + 64 <= n; i += 64) sha_block(h, m + i);
    uint8_t t[128];
    memset(t, 0, sizeof t);
    size_t r = n - i;
    memcpy(t, m + i, r);
    t[r] = 0x80;
    size_t tl = (r < 56) ? 64 : 128;
    uint64_t bits = (uint64_t)n * 8;
    for (int k = 0; k < 8; k++) t[tl - 1 - k] = (uint8_t)(bits >> (8 * k));
    sha_block(h, t);
    if (tl == 128) sha_block(h, t + 64);
    for (int k = 0; k < 8; k++) {
        out[4*k] = h[k] >> 24; out[4*k+1] = h[k] >> 16; out[4*k+2] = h[k] >> 8; out[4*k+3] = h[k];
    }
}

static inline uint64_t rotl(uint64_t x, int n) { return (x << n) | (x >> (64 - n)); }
static inline uint64_t ld64(const uint8_t *p) { uint64_t v; memcpy(&v, p, 8); return v; }

static void core(const uint8_t hdr[80], uint64_t *pad, uint8_t out[32]) {
    uint8_t seed[32];
    sha256(hdr, 80, seed);
    uint64_t a0 = ld64(seed), a1 = ld64(seed+8), a2 = ld64(seed+16), a3 = ld64(seed+24);
    uint64_t sm = a0 ^ rotl(a1,21) ^ rotl(a2,42) ^ rotl(a3,5);
    for (uint32_t i = 0; i < PAD_WORDS; i++) {
        sm += 0x9E3779B97F4A7C15ULL;
        uint64_t z = sm;
        z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
        z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
        pad[i] = z ^ (z >> 31);
    }
    for (uint64_t r = 0; r < ROUNDS; r++) {
        uint64_t idx = a0 & MASK;
        uint64_t v = pad[idx];
        switch (v & 3) {
            case 0: a1 = (a1 ^ v) * 0x9E3779B97F4A7C15ULL; break;
            case 1: a1 = rotl(a1 + v, 13); break;
            case 2: a1 = a1 ^ (v >> 7) ^ rotl(a2, 29); break;
            default: a1 = a1 * (v | 1); break;
        }
        a2 = a2 + (a1 ^ rotl(v, 23));
        a3 = rotl(a3 ^ a2, 31) + r;
        a0 = (rotl(a0, 7) ^ a3) + a1;
        pad[idx] = v ^ a1 ^ a3;
    }
    uint64_t f[4] = {0, 0, 0, 0};
    for (uint32_t i = 0; i < PAD_WORDS; i++) f[i & 3] ^= pad[i];
    uint64_t st[8] = {a0, a1, a2, a3, f[0], f[1], f[2], f[3]};
    sha256((const uint8_t *)st, 64, out);
}



/* v11 fast path, bit-identical to core(). The scratchpad's starting words are a pure function of their index,
 * so they are computed when first touched instead of writing 2 MiB per hash, and the final fold is
 * (XOR of all starting words) ^ (XOR of every change made). */
static inline uint64_t mix(uint64_t z) {
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}
static void fold_init(uint64_t sm, uint64_t f[4]) {
    uint64_t acc[32] = {0};
    for (uint32_t i = 0; i < PAD_WORDS; i += 32)
        for (int k = 0; k < 32; k++)
            acc[k] ^= mix(sm + (uint64_t)(i + k + 1) * 0x9E3779B97F4A7C15ULL);
    for (int k = 0; k < 32; k++) f[k & 3] ^= acc[k];
}
static void core_fast(const uint8_t hdr[80], uint64_t *pad, uint8_t out[32]) {
    uint8_t seed[32];
    uint64_t seen[PAD_WORDS / 64];
    memset(seen, 0, sizeof seen);
    sha256(hdr, 80, seed);
    uint64_t a0 = ld64(seed), a1 = ld64(seed+8), a2 = ld64(seed+16), a3 = ld64(seed+24);
    uint64_t sm = a0 ^ rotl(a1,21) ^ rotl(a2,42) ^ rotl(a3,5);
    uint64_t f[4] = {0, 0, 0, 0};
    fold_init(sm, f);
    for (uint64_t r = 0; r < ROUNDS; r++) {
        uint64_t idx = a0 & MASK;
        uint64_t bit = 1ULL << (idx & 63), v;
        if (seen[idx >> 6] & bit) v = pad[idx];
        else { v = mix(sm + (idx + 1) * 0x9E3779B97F4A7C15ULL); seen[idx >> 6] |= bit; }
        switch (v & 3) {
            case 0: a1 = (a1 ^ v) * 0x9E3779B97F4A7C15ULL; break;
            case 1: a1 = rotl(a1 + v, 13); break;
            case 2: a1 = a1 ^ (v >> 7) ^ rotl(a2, 29); break;
            default: a1 = a1 * (v | 1); break;
        }
        a2 = a2 + (a1 ^ rotl(v, 23));
        a3 = rotl(a3 ^ a2, 31) + r;
        a0 = (rotl(a0, 7) ^ a3) + a1;
        uint64_t d = a1 ^ a3;
        pad[idx] = v ^ d;
        f[idx & 3] ^= d;
    }
    uint64_t st[8] = {a0, a1, a2, a3, f[0], f[1], f[2], f[3]};
    sha256((const uint8_t *)st, 64, out);
}

EXPORT void fizzy_hash(const uint8_t *hdr, uint8_t *out) {
    uint64_t *pad = (uint64_t *)malloc(PAD_WORDS * 8);
    if (!pad) return;
    core_fast(hdr, pad, out);
    free(pad);
}

EXPORT int fizzy_scan(const uint8_t *hdr, uint32_t start, uint32_t count,
                      const uint8_t *target, uint32_t *found_nonce, uint8_t *hash_out) {
    uint64_t *pad = (uint64_t *)malloc(PAD_WORDS * 8);
    if (!pad) return 0;
    uint8_t h[80], out[32];
    memcpy(h, hdr, 80);
    for (uint32_t i = 0; i < count; i++) {
        uint32_t nonce = start + i;
        memcpy(h + 76, &nonce, 4);
        core_fast(h, pad, out);
        if (memcmp(out, target, 32) <= 0) {
            *found_nonce = nonce;
            memcpy(hash_out, out, 32);
            free(pad);
            return 1;
        }
    }
    free(pad);
    return 0;
}
