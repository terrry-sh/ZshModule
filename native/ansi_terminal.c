/* The subset of termcap used by Zsh core and stock ZLE on xterm-style terminals. */
#include "rzsh_ansi_terminal.h"
#include <stdio.h>
#include <string.h>

static const struct {
    const char *id;
    const char *sequence;
} capabilities[] = {
    {"cl", "\033[H\033[2J"}, {"le", "\b"},      {"LE", "\033[%dD"},
    {"nd", "\033[C"},       {"RI", "\033[%dC"}, {"up", "\033[A"},
    {"UP", "\033[%dA"},     {"do", "\033[B"},   {"DO", "\033[%dB"},
    {"dc", "\033[P"},       {"DC", "\033[%dP"}, {"ic", "\033[@"},
    {"IC", "\033[%d@"},     {"cd", "\033[J"},   {"ce", "\033[K"},
    {"al", "\033[L"},       {"dl", "\033[M"},   {"ta", "\t"},
    {"md", "\033[1m"},      {"so", "\033[7m"},  {"us", "\033[4m"},
    {"me", "\033[0m"},      {"se", "\033[27m"}, {"ue", "\033[24m"},
    {"ku", "\033[A"},       {"kd", "\033[B"},   {"kl", "\033[D"},
    {"kr", "\033[C"},       {"sc", "\033" "7"}, {"rc", "\033" "8"},
    {"AF", "\033[38;5;%dm"}, {"AB", "\033[48;5;%dm"},
};

static int ansi_enabled;

int tgetent(char *buffer, const char *term)
{
    (void)buffer;
    ansi_enabled = strcmp(term, "dumb") != 0 && strcmp(term, "emacs") != 0;
    return 1;
}

int tgetflag(const char *id)
{
    /* Like xterm, wrap is deferred until the next printable character. */
    return ansi_enabled && (strcmp(id, "am") == 0 || strcmp(id, "xn") == 0);
}

int tgetnum(const char *id)
{
    /* Zsh gets the window size from the tty and supplies its own fallback. */
    return ansi_enabled && strcmp(id, "Co") == 0 ? 256 : -1;
}

char *tgetstr(const char *id, char **area)
{
    if (!ansi_enabled)
        return NULL;
    for (size_t i = 0; i < sizeof(capabilities) / sizeof(capabilities[0]); i++) {
        if (strcmp(id, capabilities[i].id) == 0) {
            char *start = *area;
            size_t length = strlen(capabilities[i].sequence) + 1;
            memcpy(start, capabilities[i].sequence, length);
            *area += length;
            return start;
        }
    }
    return NULL;
}

char *tgoto(const char *cap, int column, int row)
{
    static char result[32];
    const char *parameter = strstr(cap, "%d");

    /* Zsh passes the same argument in both positions for these capabilities. */
    (void)column;
    if (parameter)
        snprintf(result, sizeof(result), "%.*s%d%s",
                 (int)(parameter - cap), cap, row, parameter + 2);
    else
        snprintf(result, sizeof(result), "%s", cap);
    return result;
}

int tputs(const char *text, int affected_lines, int (*out)(int))
{
    /* The built-in strings contain no padding directives. */
    (void)affected_lines;
    if (!text)
        return -1;
    for (; *text; text++)
        out((unsigned char)*text);
    return 0;
}
