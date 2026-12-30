#include "crownos_install.h"
#include <stdio.h>

int main(int argc, char **argv) {
    if (argc != 7) return 1;
    char result[65536];
    int status = crownos_catalog_select(argv[1], argv[2], argv[3], argv[4], argv[5], argv[6],
                                        result, sizeof(result));
    if (status != 0) return status;
    puts(result);
    return 0;
}
