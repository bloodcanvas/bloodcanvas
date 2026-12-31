// A window without a window: starts the server as the app does, then answers each line with what the app would say.
#include "Server.m"

int main(int count, char **args) {
    if (count != 4) return 2;
    @autoreleasepool { printf("%u\n",BCStart(@(args[1]),@(args[2]),(uint16_t)atoi(args[3]))); }
    fflush(stdout);
    char line[16];
    while (fgets(line,sizeof line,stdin)) {
        uint64_t size = bc_server_says();
        uint8_t *text = calloc(size+1,1);
        if (size && !bc_server_take(text,size)) return 3;
        printf("%s\n",text);
        fflush(stdout);
        free(text);
    }
    return 0;
}
