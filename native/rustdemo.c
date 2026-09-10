/* Zsh-specific registration stays here; functionality lives in Rust. */
#include "rustdemo.mdh"
#include <stdint.h>
#include <inttypes.h>
#include <errno.h>
#include "rustdemo.pro"

extern int32_t zsh_rust_add(int64_t left, int64_t right, int64_t *output);

/**/
static int
parse_integer(const char *text, int64_t *value)
{
    char *end;
    const char *p = text;
    intmax_t parsed;

    if (*p == '-' || *p == '+')
        p++;
    if (!*p)
        return 1;
    for (; *p; p++)
        if (*p < '0' || *p > '9')
            return 1;
    errno = 0;
    parsed = strtoimax(text, &end, 10);
    if (errno == ERANGE || *end || parsed < INT64_MIN || parsed > INT64_MAX)
        return 1;
    *value = (int64_t)parsed;
    return 0;
}

/**/
static int
bin_rust_add(char *name, char **args, UNUSED(Options ops), UNUSED(int func))
{
    int64_t left, right, result;
    int32_t status;

    if (parse_integer(args[0], &left) || parse_integer(args[1], &right)) {
        zwarnnam(name, "expected two signed 64-bit decimal integers");
        return 1;
    }
    status = zsh_rust_add(left, right, &result);
    if (status) {
        zwarnnam(name, status == 1 ? "integer overflow" : "Rust implementation panicked");
        return 1;
    }
    return printf("%" PRId64 "\n", result) < 0 ? 1 : 0;
}

static struct builtin bintab[] = {
    BUILTIN("rust-add", 0, bin_rust_add, 2, 2, 0, NULL, NULL),
};
static struct features module_features = {
    bintab, sizeof(bintab) / sizeof(*bintab),
    NULL, 0, NULL, 0, NULL, 0, 0
};

/**/
int
setup_(UNUSED(Module m))
{
    return 0;
}

/**/
int
features_(Module m, char ***features)
{
    *features = featuresarray(m, &module_features);
    return 0;
}

/**/
int
enables_(Module m, int **enables)
{
    return handlefeatures(m, &module_features, enables);
}

/**/
int
boot_(UNUSED(Module m))
{
    return 0;
}

/**/
int
cleanup_(Module m)
{
    return setfeatureenables(m, &module_features, NULL);
}

/**/
int
finish_(UNUSED(Module m))
{
    return 0;
}
