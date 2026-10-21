// SPDX-License-Identifier: GPL-3.0-or-later
// Bounded LZO1X stream encoder. Verify every block by round-trip before printing.
#include <lzo/lzo1x.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define INPUT_LIMIT 8192
int main(void) {
    unsigned char input[INPUT_LIMIT + 1];
    unsigned char output[INPUT_LIMIT + INPUT_LIMIT / 16 + 64 + 3];
    unsigned char decoded[INPUT_LIMIT];
    size_t length = fread(input, 1, sizeof(input), stdin);
    if (!length || length > INPUT_LIMIT || ferror(stdin) || lzo_init() != LZO_E_OK) return 1;
    void *workspace = malloc(LZO1X_1_MEM_COMPRESS);
    if (!workspace) return 2;
    lzo_uint encoded_length = sizeof(output), decoded_length = sizeof(decoded);
    int status = lzo1x_1_compress(input, length, output, &encoded_length, workspace);
    free(workspace);
    if (status != LZO_E_OK) return 3;
    status = lzo1x_decompress_safe(output, encoded_length, decoded, &decoded_length, NULL);
    if (status != LZO_E_OK || decoded_length != length || memcmp(decoded, input, length)) return 4;
    return fwrite(output, 1, encoded_length, stdout) == encoded_length ? 0 : 5;
}
