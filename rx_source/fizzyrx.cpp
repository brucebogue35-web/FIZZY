// Thin C wrapper around RandomX (rx/0) for FIZZY: one shared cache/dataset, one VM per thread.
#include <stdint.h>
#include <string.h>
#include "randomx.h"

#ifdef _WIN32
#define EXPORT extern "C" __declspec(dllexport)
#else
#define EXPORT extern "C" __attribute__((visibility("default")))
#endif

static randomx_cache *g_cache = nullptr;
static randomx_dataset *g_ds = nullptr;
static randomx_flags g_flags = RANDOMX_FLAG_DEFAULT;
static int g_fast = 0;

EXPORT int rx_flags() { return (int)g_flags; }
EXPORT int rx_fast() { return g_fast; }

/* fast=1 allocates the 2 GiB dataset too (fill it with rx_dataset_init). Returns 0 on success. */
EXPORT int rx_init(const uint8_t *key, int keylen, int fast) {
    if (g_cache) return 0;
    randomx_flags base = randomx_get_flags();
    g_cache = randomx_alloc_cache((randomx_flags)(base | RANDOMX_FLAG_LARGE_PAGES));
    if (g_cache) base = (randomx_flags)(base | RANDOMX_FLAG_LARGE_PAGES);
    else g_cache = randomx_alloc_cache(base);
    if (!g_cache) return 1;
    g_flags = base;
    randomx_init_cache(g_cache, key, (size_t)keylen);
    if (fast) {
        g_ds = randomx_alloc_dataset(g_flags);
        if (!g_ds && (g_flags & RANDOMX_FLAG_LARGE_PAGES)) {
            g_flags = (randomx_flags)(g_flags & ~RANDOMX_FLAG_LARGE_PAGES);
            g_ds = randomx_alloc_dataset(g_flags);
        }
        if (!g_ds) return 2;
        g_fast = 1;
    }
    return 0;
}

EXPORT uint64_t rx_dataset_items() { return randomx_dataset_item_count(); }

EXPORT void rx_dataset_init(uint64_t start, uint64_t count) {
    if (g_ds && g_cache) randomx_init_dataset(g_ds, g_cache, (unsigned long)start, (unsigned long)count);
}

EXPORT void *rx_vm_new(int fast) {
    if (!g_cache) return nullptr;
    randomx_flags f = g_flags;
    if (fast && g_ds) {
        f = (randomx_flags)(f | RANDOMX_FLAG_FULL_MEM);
        randomx_vm *v = randomx_create_vm(f, nullptr, g_ds);
        if (!v && (f & RANDOMX_FLAG_LARGE_PAGES)) v = randomx_create_vm((randomx_flags)(f & ~RANDOMX_FLAG_LARGE_PAGES), nullptr, g_ds);
        return v;
    }
    randomx_vm *v = randomx_create_vm(f, g_cache, nullptr);
    if (!v && (f & RANDOMX_FLAG_LARGE_PAGES)) v = randomx_create_vm((randomx_flags)(f & ~RANDOMX_FLAG_LARGE_PAGES), g_cache, nullptr);
    return v;
}

EXPORT void rx_vm_free(void *vm) { if (vm) randomx_destroy_vm((randomx_vm *)vm); }

EXPORT void rx_hash(void *vm, const uint8_t *in, int len, uint8_t *out) {
    randomx_calculate_hash((randomx_vm *)vm, in, (size_t)len, out);
}

/* Try nonces start..start+count-1 (nonce at header bytes 76..79, little-endian); target is 32 bytes big-endian. */
EXPORT int rx_scan(void *vmp, const uint8_t *hdr, uint32_t start, uint32_t count,
                   const uint8_t *target, uint32_t *found_nonce, uint8_t *hash_out) {
    randomx_vm *vm = (randomx_vm *)vmp;
    if (!vm || !count) return 0;
    uint8_t h[80], out[32];
    memcpy(h, hdr, 80);
    uint32_t nonce = start;
    memcpy(h + 76, &nonce, 4);
    randomx_calculate_hash_first(vm, h, 80);
    for (uint32_t i = 0; i < count; i++) {
        uint32_t cur = start + i;
        if (i + 1 < count) {
            uint32_t nx = cur + 1;
            memcpy(h + 76, &nx, 4);
            randomx_calculate_hash_next(vm, h, 80, out);
        } else {
            randomx_calculate_hash_last(vm, out);
        }
        if (memcmp(out, target, 32) <= 0) {
            *found_nonce = cur;
            memcpy(hash_out, out, 32);
            return 1;
        }
    }
    return 0;
}
